from bench_common import Case


class Hidden(Case):
    async def test_tags_round_trip_and_filter(self):
        admin = await self.client()
        await self.create(admin, name="a", tags=["urgent", "home"])
        await self.create(admin, name="b", tags=["urgent"])
        await self.create(admin, name="c")
        notes = {n["name"]: n for n in await self.items(admin)}
        self.assertEqual(notes["a"]["tags"], ["home", "urgent"])
        self.assertEqual(notes["b"]["tags"], ["urgent"])
        self.assertEqual(notes["c"]["tags"], [])
        response = await admin.get("/api/notes?tag=urgent")
        body = await response.get_json()
        self.assertEqual(sorted(n["name"] for n in body["items"]), ["a", "b"])
        self.assertEqual(body["total"], 2)

    async def test_update_replaces_tags_and_reuses_existing(self):
        admin = await self.client()
        await self.create(admin, name="a", tags=["x", "y"])
        await self.create(admin, name="b", tags=["y"])
        note = (await self.items(admin, "?tag=x"))[0]
        response = await admin.post(
            f"/api/note/{note['id']}", json={"item": {"tags": ["y", "z"]}}
        )
        self.assertEqual(response.status_code, 200, await response.get_data())
        notes = {n["name"]: n for n in await self.items(admin)}
        self.assertEqual(notes["a"]["tags"], ["y", "z"])
        self.assertEqual(notes["b"]["tags"], ["y"])
        self.assertEqual(await self.items(admin, "?tag=x"), [])
