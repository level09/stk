from bench_common import Case


class Hidden(Case):
    async def test_default_validation_and_sort(self):
        admin = await self.client()
        await self.create(admin, name="plain")
        await self.create(admin, name="hot", priority="high")
        await self.create(admin, name="later", priority="low")
        bad = await admin.post(
            "/api/note/", json={"item": {"name": "x", "priority": "asap"}}
        )
        self.assertEqual(bad.status_code, 400)
        notes = {n["name"]: n for n in await self.items(admin)}
        self.assertEqual(set(notes), {"plain", "hot", "later"})
        self.assertEqual(notes["plain"]["priority"], "normal")
        ordered = [n["name"] for n in await self.items(admin, "?sort=priority")]
        self.assertEqual(ordered, ["hot", "plain", "later"])

    async def test_update_rejects_unknown_priority(self):
        admin = await self.client()
        await self.create(admin, name="n", priority="low")
        note = (await self.items(admin))[0]
        bad = await admin.post(
            f"/api/note/{note['id']}", json={"item": {"priority": "x"}}
        )
        self.assertEqual(bad.status_code, 400)
        self.assertEqual((await self.items(admin))[0]["priority"], "low")
