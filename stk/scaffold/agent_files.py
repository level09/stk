"""The parts of an app's agent files that stk owns, kept current on upgrade.

An app's CLAUDE.md carries stk's rules between two markers, and its
`.claude/skills` holds stk's skills as `stk-*` folders. Both change with stk.
`stk run` rewrites them in development, so an upgraded app never reads an older
stk's rules; everything outside the markers and every other skill is the app's.
"""

from pathlib import Path

from stk.scaffold.generator import APP_TEMPLATE, render

BEGIN = "<!-- BEGIN:stk-agent-rules -->"
END = "<!-- END:stk-agent-rules -->"
SKILLS = APP_TEMPLATE / "claude" / "skills"


def _block(text: str) -> tuple[int, int] | None:
    """Where stk's block starts and ends in `text`, or None without markers."""
    start, end = text.find(BEGIN), text.find(END)
    if start == -1 or end < start:
        return None
    return start, end + len(END)


def sync_agent_files(root: Path, package: str, write: bool = True):
    """Bring stk's block and skills in `root` up to this stk version.

    Returns the files that differed (rewritten when `write`), and whether the
    app's CLAUDE.md lacks the markers, which an app made before 17.21 does:
    its copy of stk's sections must be swapped for the block by hand, once.
    The block is the opt-in: without it nothing is written, so an app that
    dropped stk's agent files does not get its skills back.
    """
    skills = root / ".claude" / "skills"
    if skills.resolve() == SKILLS.resolve():
        return [], False  # stk's own repository: these are the originals
    template = (APP_TEMPLATE / "CLAUDE.md").read_text()
    start, end = _block(template)
    wanted = {}
    claude = root / "CLAUDE.md"
    text = claude.read_text() if claude.exists() else ""
    at = _block(text)
    if at is None:
        return [], True
    wanted[claude] = (
        text[: at[0]] + render(template[start:end], package) + text[at[1] :]
    )
    for source in SKILLS.rglob("*"):
        if source.is_file() and "__pycache__" not in source.parts:
            wanted[skills / source.relative_to(SKILLS)] = render(
                source.read_text(), package
            )
    changed = []
    for path, content in wanted.items():
        if not path.exists() or path.read_text() != content:
            changed.append(str(path.relative_to(root)))
            if write:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content)
    return changed, False
