from bench_browser import SECOND_ADMIN, BrowserCase
from playwright.sync_api import expect

SOON = 10_000


class Live(BrowserCase):
    def test_every_open_notes_page_follows_changes(self):
        other_admin = self.page("/notes/", SECOND_ADMIN)
        other_tab = self.page("/notes/")
        editor = self.page("/notes/")
        watchers = (other_admin.locator("tbody"), other_tab.locator("tbody"))

        self.api(editor, "POST", "/api/note/", {"name": "Fresh note"})
        for rows in watchers:
            expect(rows).to_contain_text("Fresh note", timeout=SOON)
        notes = self.api(editor, "GET", "/api/notes")["items"]
        note = next(n["id"] for n in notes if n["name"] == "Fresh note")

        self.api(editor, "POST", f"/api/note/{note}", {"name": "Renamed note"})
        for rows in watchers:
            expect(rows).to_contain_text("Renamed note", timeout=SOON)

        self.api(editor, "DELETE", f"/api/note/{note}")
        for rows in watchers:
            expect(rows).not_to_contain_text("Renamed note", timeout=SOON)
