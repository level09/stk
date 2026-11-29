from bench_browser import BrowserCase
from bench_common import Case
from playwright.sync_api import expect


class Api(Case):
    async def test_tags_round_trip_and_filter(self):
        admin = await self.client()
        await self.create(admin, name="a", tags=["urgent", "home"])
        await self.create(admin, name="b", tags=["urgent"])
        await self.create(admin, name="c")
        notes = {n["name"]: n for n in await self.items(admin)}
        self.assertEqual(notes["a"]["tags"], ["home", "urgent"])
        self.assertEqual(notes["c"]["tags"], [])
        body = await (await admin.get("/api/notes?tag=urgent")).get_json()
        self.assertEqual(sorted(n["name"] for n in body["items"]), ["a", "b"])
        self.assertEqual(body["total"], 2)


class Page(BrowserCase):
    def test_rows_show_chips_and_a_chip_filters(self):
        page = self.page("/notes/")
        for name, tags in (
            ("Alpha", ["urgent", "home"]),
            ("Beta", ["urgent"]),
            ("Gamma", ["home"]),
        ):
            self.api(page, "POST", "/api/note/", {"name": name, "tags": tags})
        page.reload()
        alpha = page.locator("tbody tr", has_text="Alpha")
        expect(alpha).to_contain_text("urgent")
        expect(alpha).to_contain_text("home")
        beta = page.locator("tbody tr", has_text="Beta")
        beta.get_by_text("urgent", exact=True).click()
        expect(page.locator("tbody tr", has_text="Gamma")).to_have_count(0)
        expect(page.locator("tbody tr", has_text="Alpha")).to_have_count(1)
