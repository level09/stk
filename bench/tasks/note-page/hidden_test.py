from bench_browser import BrowserCase
from playwright.sync_api import expect

TYPED = "Total ${ 6 * 7 } and {{ 7 * 7 }} with <b>bold</b> & <script>x()</script>"


class NotePage(BrowserCase):
    def test_page_shows_the_note_exactly_as_typed(self):
        page = self.page("/notes/")
        self.api(
            page, "POST", "/api/note/", {"name": "Plain name", "description": TYPED}
        )
        note = self.api(page, "GET", "/api/notes")["items"][0]["id"]

        page.reload()
        link = page.locator(f'tbody a[href*="/notes/{note}"]')
        expect(link).to_have_count(1)
        link.click()
        page.wait_for_load_state("networkidle")
        self.assertRegex(page.url, rf"/notes/{note}/?$")
        expect(page.locator("#app")).to_contain_text("Plain name")
        expect(page.locator("#app")).to_contain_text(TYPED)
        self.assertEqual(page.locator("#app b", has_text="bold").count(), 0)

    def test_missing_note_is_404(self):
        page = self.page("/notes/")
        self.assertEqual(page.goto(f"{self.base}/notes/9999").status, 404)
