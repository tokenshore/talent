"""Rebuild the directory table in README.md from people/*.md (maintainer runs this after a merge)."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from entry import parse  # noqa: E402
from hub import ORG  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
START, END = "<!-- directory:start -->", "<!-- directory:end -->"


def cell(s: str) -> str:
    return s.replace("|", "\\|").strip()


LABEL = {"available-now": "**Available now**", "open-to-offers": "Open to offers", "not-looking": "Not looking"}


def merged_prs(login: str) -> str:
    """Merged pull requests in the org's public repositories, via the gh CLI (the maintainer runs this)."""
    try:
        out = subprocess.run(["gh", "api", "-X", "GET", "search/issues", "-f",
                              f"q=org:{ORG} is:public is:pr is:merged author:{login}", "--jq", ".total_count"],
                             capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "?"
    url = (f"https://github.com/search?q=org%3A{ORG}+is%3Apublic+is%3Apr+is%3Amerged+author%3A{login}"
           "&type=pullrequests")
    return f"[{out}]({url})"


def main() -> int:
    rows = []
    for path in sorted((ROOT / "people").glob("*.md")):
        if path.name == "README.md":
            continue
        meta, _ = parse(path.read_text(encoding="utf-8"))
        login = meta["github"]
        avatar = (f'<img src="https://github.com/{login}.png?size=96" width="40" height="40" '
                  f'alt="{login}">')
        rows.append((meta.get("availability") != "available-now", meta["name"].lower(),
                     f"| {avatar} | [{cell(meta['name'])}](people/{path.name}) · "
                     f"[@{login}](https://github.com/{login}) | {cell(meta['headline'])} | "
                     f"{LABEL.get(meta.get('availability', ''), '')} · {cell(meta['open_to'])} · "
                     f"{cell(meta['work_mode'])} | {cell(meta['areas'])} | {merged_prs(login)} |"))
    if rows:
        rows.sort()
        table = "\n".join(["| | Who | What they do | Availability | Areas | Merged PRs |",
                           "|---|---|---|---|---|---|", *(r[2] for r in rows)])
    else:
        table = "_No entries yet. Be the first: see [how to add yourself](JOINING.md)._"
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    head, rest = readme.split(START, 1)
    _, tail = rest.split(END, 1)
    (ROOT / "README.md").write_text(f"{head}{START}\n{table}\n{END}{tail}", encoding="utf-8")
    print(f"{len(rows)} entries")
    return 0


if __name__ == "__main__":
    sys.exit(main())
