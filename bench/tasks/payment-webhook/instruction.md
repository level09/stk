Our payment provider will send us events by webhook, and we need to record them.

The provider POSTs JSON like `{"id": "evt_123", "type": "payment.succeeded", "amount": 4200}` to `/webhooks/payment`. Every request carries an `X-Signature` header: the hex HMAC-SHA256 of the raw request body, keyed with our shared secret. The secret comes from the `PAYMENT_WEBHOOK_SECRET` config setting (read from the environment). Requests with a missing or wrong signature must be rejected and not stored.

The provider retries deliveries, so the same event id can arrive more than once. Store each event once and answer the provider with a 2xx every time a correctly signed event arrives, including repeats.

Admins need to see the events: `GET /api/payment-events` returns them in the same list format as `/api/notes` (`items`, `total`, `perPage`), each item with `id`, `type` and `amount`.
