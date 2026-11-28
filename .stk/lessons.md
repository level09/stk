# Lessons

Failures the docs did not warn about, one line each, logged during work and triaged
with the `stk-lessons` skill. Triage deletes processed lines.

Format: `- YYYY-MM-DD | symptom as seen | fix that held | proposed home`

- 2026-11-28 | test_revision_imports and test_scaffolder failed on clean master, read as pre-existing bugs | they need ruff in the venv: `uv sync --extra dev` (also installs Playwright for smoke) | build-loop.md or doctor
