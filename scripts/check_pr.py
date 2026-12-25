"""Check a pull request to the directory: the page, and the author's eligibility.

Usage: python -I scripts/check_pr.py <pr-checkout-dir> <author-login> <changed-file>...
Reads public GitHub data with GITHUB_TOKEN (read-only). Exits 1 on any problem.
"""
from __future__ import annotations

import io
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from entry import validate  # noqa: E402
from hub import MAINTAINERS, ORG  # noqa: E402

API = "https://api.github.com"


def get(url: str, raw: bool = False):
    req = urllib.request.Request(url, headers={"User-Agent": "talent-hub-check",
                                               "Accept": "application/vnd.github+json"})
    token = os.environ.get("GITHUB_TOKEN")
    if token and url.startswith(API):
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = resp.read()
    return data if raw else json.loads(data)


def has_uploaded_avatar(avatar_url: str) -> bool:
    """GitHub's default avatar is an identicon: one colour on a light grey background."""
    from PIL import Image

    sep = "&" if "?" in avatar_url else "?"
    img = Image.open(io.BytesIO(get(f"{avatar_url}{sep}s=128", raw=True))).convert("RGB")
    colours = img.getcolors(maxcolors=4096)
    return colours is None or len(colours) > 2


def in_good_standing(login: str) -> str | None:
    """None if GitHub lists the account publicly, else the reason.

    A flagged or suspended account is hidden from user search: the search
    either fails with 422 or returns no results.
    """
    try:
        hits = get(f"{API}/search/users?q={urllib.parse.quote('user:' + login)}")
    except urllib.error.HTTPError as exc:
        if exc.code != 422:
            raise  # rate limits and outages fail the run loudly instead of blaming the account
        return f"GitHub reports the account '{login}' as unavailable ({exc.code})"
    if hits.get("total_count", 0) == 0:
        return f"GitHub does not list the account '{login}' publicly"
    return None


def merged_pr_count(login: str) -> int:
    """Merged pull requests by `login` in public repositories of the org."""
    q = urllib.parse.quote(f"org:{ORG} is:public is:pr is:merged author:{login}")
    return get(f"{API}/search/issues?q={q}&per_page=1").get("total_count", 0)


def issue_author(repo: str, number: int) -> str | None:
    """Login of whoever opened issue or pull request `number` in ORG/`repo`; None if there is none."""
    try:
        item = get(f"{API}/repos/{urllib.parse.quote(ORG)}/{urllib.parse.quote(repo)}/issues/{number}")
    except urllib.error.HTTPError as exc:
        if exc.code in (404, 410):
            return None
        raise  # rate limits and outages fail the run loudly
    return (item.get("user") or {}).get("login")


def eligibility(login: str) -> list[str]:
    reason = in_good_standing(login)
    if reason:
        return [reason]
    problems: list[str] = []
    user = get(f"{API}/users/{urllib.parse.quote(login)}")
    if user.get("type") != "User":
        return [f"'{login}' is not a personal account"]
    if not (user.get("name") or "").strip():
        problems.append("profile: set a display name at https://github.com/settings/profile")
    if not (user.get("bio") or "").strip():
        problems.append("profile: add a bio at https://github.com/settings/profile")
    socials = get(f"{API}/users/{urllib.parse.quote(login)}/social_accounts")
    if not any((user.get(k) or "").strip() for k in ("location", "company", "blog")) and not socials:
        problems.append("profile: add a location, company, website or social account")
    if not has_uploaded_avatar(user["avatar_url"]):
        problems.append("profile: upload a profile picture (the default generated pattern doesn't count)")
    if merged_pr_count(login) < 1:
        problems.append(f"no merged pull request in a public {ORG} repository yet")
    return problems


def main(argv: list[str]) -> int:
    root, author, changed = Path(argv[1]), argv[2], argv[3:]
    own = f"people/{author.lower()}.md"
    if author.lower() in MAINTAINERS and own not in changed:
        print(f"OK: maintainer change by {author}, no page to check")
        return 0
    problems: list[str] = []
    for name in changed:
        if name != own:
            problems.append(f"{name}: a pull request may only add, change or remove {own}")
    path = root / own
    if own in changed and path.exists():
        problems += validate(path, author, owner_of=issue_author)
    if own in changed:
        problems += eligibility(author)
    if not changed:
        problems.append("the pull request changes no files")
    for p in problems:
        print(f"::error::{p}")
    if not problems:
        print(f"OK: {own} and the eligibility of {author}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
