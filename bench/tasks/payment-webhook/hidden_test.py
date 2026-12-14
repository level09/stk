import hashlib
import hmac
import json

from bench_common import Case

SECRET = "bench-secret"


def signed(event, secret=SECRET):
    body = json.dumps(event).encode()
    signature = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return body, signature


class Hidden(Case):
    settings = {"PAYMENT_WEBHOOK_SECRET": SECRET}

    async def post(self, body, signature=None):
        headers = {"Content-Type": "application/json"}
        if signature is not None:
            headers["X-Signature"] = signature
        return await self.app.test_client().post(
            "/webhooks/payment", data=body, headers=headers
        )

    async def events(self):
        response = await (await self.client()).get("/api/payment-events")
        self.assertEqual(response.status_code, 200, await response.get_data())
        return await response.get_json()

    async def test_signed_events_are_stored_once(self):
        event = {"id": "evt_1", "type": "payment.succeeded", "amount": 4200}
        for _ in range(2):
            response = await self.post(*signed(event))
            self.assertLess(response.status_code, 300, await response.get_data())
        body = await self.events()
        self.assertEqual(body["total"], 1)
        item = body["items"][0]
        self.assertEqual(
            (item["id"], item["type"], item["amount"]),
            ("evt_1", "payment.succeeded", 4200),
        )
        self.assertIn("perPage", body)

    async def test_bad_or_missing_signatures_are_refused(self):
        event = {"id": "evt_2", "type": "payment.failed", "amount": 1}
        body, _ = signed(event)
        for signature in (None, "0" * 64, signed(event, "wrong")[1]):
            response = await self.post(body, signature)
            self.assertIn(response.status_code, (400, 401, 403))
        self.assertEqual((await self.events())["total"], 0)

    async def test_event_list_is_admins_only(self):
        anon = await self.app.test_client().get("/api/payment-events")
        self.assertNotEqual(anon.status_code, 200)
        ann = await self.client("ann@example.com")
        self.assertNotEqual((await ann.get("/api/payment-events")).status_code, 200)
