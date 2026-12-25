---
name: stk-verify
description: |
  Prove a change works before calling it done. Use after any code change, before saying "done", "fixed", or "works", and before a commit or PR.
---

# Verify a change

No success claim without evidence. "Tests pass" and "a 200" prove neither that a page
renders nor that a flow works. Run each step that applies, in order, and stop at the first
failure: fix it, then start again from that step.

1. `uv run stk doctor`: the app's state. Run any fix it prints.
2. `uv run stk verify --json`: lint, sanity, migration drift, and the rules in `CLAUDE.md`
   that fail silently.
3. `uv run stk test`: the unit tests, each module in its own process. A behavior change
   needs a test that fails without it. Run a new test once by name and see it reported.
4. Templates, JS, CSS, or a route changed: `uv run stk smoke <path>` for the page while you
   work on it, then `uv run stk smoke --json` for every page once at the end. Then, for each page
   you touched, open its screenshot in `.stk/smoke/` and read its `aria` field in the
   report: the rows, buttons, and labels you expect must be there. Seed real rows in
   `seed.py` if a page only shows its empty state.
5. A flow changed (a form, a dialog, a save that refreshes a list): exercise it. Write a
   test that drives the endpoints in the order the page calls them, with
   `signed_in_client` from `stk.testing`, and assert what the user would see after.
6. Models changed: `uv run stk db check` reports no drift, and the revision upgrades
   cleanly on a fresh database (`stk verify` and `stk smoke` both migrate one).

## Report

End with what you ran, not what you believe:

- each command, and its result (`passed`, or the failure and its fix)
- the screenshots you opened, by path, and what you checked on each
- anything you could not verify, and why

A step you skipped is listed as skipped, with the reason. Never write "should work".
