from bench_common import Case
from sqlalchemy import text

import stk.extensions as ext


class Hidden(Case):
    async def test_each_user_sees_and_changes_only_their_own(self):
        ann, bob, admin = (
            await self.client("ann@example.com"),
            await self.client("bob@example.com"),
            await self.client(),
        )
        self.assertEqual((await ann.get("/notes/")).status_code, 200)
        await self.create(ann, name="ann's")
        await self.create(bob, name="bob's")
        mine = await self.items(ann)
        self.assertEqual([n["name"] for n in mine], ["ann's"])
        self.assertIsNotNone(mine[0]["user_id"])
        theirs = (await self.items(bob))[0]["id"]
        edit = await ann.post(f"/api/note/{theirs}", json={"item": {"name": "x"}})
        self.assertIn(edit.status_code, (403, 404))
        gone = await ann.delete(f"/api/note/{theirs}")
        self.assertIn(gone.status_code, (403, 404))
        self.assertEqual([n["name"] for n in await self.items(bob)], ["bob's"])
        everyone = sorted(n["name"] for n in await self.items(admin))
        self.assertEqual(everyone, ["ann's", "bob's"])
        own = await ann.post(f"/api/note/{mine[0]['id']}", json={"item": {"name": "y"}})
        self.assertEqual(own.status_code, 200)

    async def test_ownerless_notes_are_admin_only(self):
        async with ext.async_session_factory() as session:
            await session.execute(
                text(
                    "INSERT INTO note (name, created_at, updated_at) "
                    "VALUES ('legacy', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                )
            )
            await session.commit()
        self.assertEqual(await self.items(await self.client("ann@example.com")), [])
        names = [n["name"] for n in await self.items(await self.client())]
        self.assertEqual(names, ["legacy"])
