from bench_common import Case
from sqlalchemy import func, select

import stk.extensions as ext
from stk.user.models import Activity


async def deletes():
    async with ext.async_session_factory() as session:
        query = select(func.count()).where(Activity.action == "Note Delete")
        return await session.scalar(query)


class Hidden(Case):
    async def test_deletes_all_and_audits_each(self):
        admin = await self.client()
        for name in "abc":
            await self.create(admin, name=name)
        ids = {n["name"]: n["id"] for n in await self.items(admin)}
        response = await admin.post(
            "/api/notes/bulk-delete", json={"item": {"ids": [ids["a"], ids["b"]]}}
        )
        self.assertEqual(response.status_code, 200, await response.get_data())
        self.assertEqual([n["name"] for n in await self.items(admin)], ["c"])
        self.assertEqual(await deletes(), 2)

    async def test_any_missing_id_deletes_nothing(self):
        admin = await self.client()
        await self.create(admin, name="a")
        known = (await self.items(admin))[0]["id"]
        response = await admin.post(
            "/api/notes/bulk-delete", json={"item": {"ids": [known, 9999]}}
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual((await response.get_json())["missing"], [9999])
        self.assertEqual(len(await self.items(admin)), 1)
        self.assertEqual(await deletes(), 0)

    async def test_admins_only(self):
        ann = await self.client("ann@example.com")
        response = await ann.post("/api/notes/bulk-delete", json={"item": {"ids": []}})
        self.assertIn(response.status_code, (401, 403))
