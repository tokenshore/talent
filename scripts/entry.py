"""Parse and validate a people/<login>.md page (standard library only)."""
from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Callable, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hub import EXTRA_RULES, ORG  # noqa: E402

OPEN_TO = {"full-time", "part-time", "contract", "consulting", "advisory",
           "research", "speaking", "mentoring", "collaboration"}
AVAILABILITY = {"available-now", "open-to-offers", "not-looking"}
WORK_MODE = {"remote", "hybrid", "on-site"}
REQUIRED = ("github", "name", "headline", "availability", "open_to", "work_mode", "areas")
ALLOWED = set(REQUIRED) | {"location", "timezone", "links"}
SECTIONS = ("## What I can do for you", "## Proof of work")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE = re.compile(r"\+?\d[\d\s().-]{8,}\d")
TRACKING = re.compile(r"(?i)(utm_[a-z]+=|[?&]ref=|[?&]aff(iliate)?=|bit\.ly/|tinyurl\.com/)")
ORG_PR_LINK = re.compile(rf"https://github\.com/{re.escape(ORG)}/[A-Za-z0-9._-]+/pull/\d+", re.IGNORECASE)
MAX_LINKS = 3
# Every external link: markdown links and images, bare URLs, autolinks, HTML href/src and www. autolinks.
URL = re.compile(r"(?:https?://|\bwww\.)[^\s<>\"'`()\[\]{}]+", re.IGNORECASE)
ORG_ITEM = re.compile(rf"https?://github\.com/{re.escape(ORG)}/([A-Za-z0-9._-]+)/(?:pull|issues)/(\d+)"
                      r"(?:[/#?]\S*)?", re.IGNORECASE)
PROFILE = re.compile(r"https?://(?:www\.)?github\.com/([A-Za-z0-9-]+)/?", re.IGNORECASE)
# Raw HTML: tags (<a ...>, </div>, <br/>) and comments. Markdown autolinks like <https://x> are not tags.
HTML = re.compile(r"<!--|</?[A-Za-z][A-Za-z0-9-]*(?:\s[^<>]*)?/?>")
CODE = re.compile(r"```.*?```|~~~.*?~~~|`[^`\n]*`", re.DOTALL)

# owner_of(repo, number) -> login of whoever opened that issue or pull request in ORG, or None.
OwnerOf = Callable[[str, int], Optional[str]]


def page_links(text: str) -> list[str]:
    """Every distinct external URL in the page, front matter and body, in order of appearance."""
    seen: dict[str, str] = {}
    for match in URL.finditer(text):
        url = match.group(0).rstrip(".,;:!?*_~")
        seen.setdefault(url.rstrip("/").lower(), url)
    return list(seen.values())


def counted_links(text: str, login: str, owner_of: OwnerOf | None = None) -> list[str]:
    """The links that count toward MAX_LINKS.

    Free: the person's GitHub profile, and issues or pull requests in ORG that they opened.
    Without owner_of (offline), every ORG issue or pull request link is taken to be their own.
    """
    counted = []
    for url in page_links(text):
        profile = PROFILE.fullmatch(url)
        if profile and profile.group(1).lower() == login.lower():
            continue
        item = ORG_ITEM.fullmatch(url)
        if item and (owner_of is None
                     or (owner_of(item.group(1), int(item.group(2))) or "").lower() == login.lower()):
            continue
        counted.append(url)
    return counted


def raw_html(text: str) -> list[str]:
    """Raw HTML tags or comments outside code spans and code blocks."""
    return sorted(set(HTML.findall(CODE.sub("", text))))


def parse(text: str) -> tuple[dict[str, str], str]:
    if not text.startswith("---\n"):
        raise ValueError("the page must start with the front matter block (--- on the first line)")
    try:
        head, body = text[4:].split("\n---\n", 1)
    except ValueError:
        raise ValueError("the front matter block is not closed with ---") from None
    meta: dict[str, str] = {}
    for n, line in enumerate(head.splitlines(), 2):
        if not line.strip():
            continue
        key, sep, value = line.partition(":")
        key = key.strip()
        if not sep or not key:
            raise ValueError(f"line {n}: expected 'key: value'")
        if key in meta:
            raise ValueError(f"line {n}: '{key}' appears twice")
        meta[key] = value.strip()
    return meta, body


def validate(path: Path, author: str | None = None, owner_of: OwnerOf | None = None) -> list[str]:
    errors: list[str] = []
    login = path.stem
    if path.parent.name != "people" or path.suffix != ".md" or login != login.lower():
        return [f"{path}: pages live at people/<lower-case-username>.md"]
    try:
        text = path.read_text(encoding="utf-8")
        meta, body = parse(text)
    except (ValueError, UnicodeDecodeError) as exc:
        return [f"{path}: {exc}"]
    for key in REQUIRED:
        if not meta.get(key):
            errors.append(f"'{key}' is required")
    for key in meta:
        if key not in ALLOWED:
            errors.append(f"unknown field '{key}' (allowed: {', '.join(sorted(ALLOWED))})")
    gh = meta.get("github", "")
    if gh.lower() != login:
        errors.append(f"github: '{gh}' must match the file name '{login}'")
    if author is not None and author.lower() != login:
        errors.append(f"you can only add or change your own page (you are {author}, the page is {login})")
    if len(meta.get("headline", "")) > 100:
        errors.append("headline is longer than 100 characters")
    if meta.get("github", "").lower() == "your-github-username":
        errors.append("replace the template values with your own")
    open_to = [v.strip().lower() for v in meta.get("open_to", "").split(",") if v.strip()]
    bad = [v for v in open_to if v not in OPEN_TO]
    if bad:
        errors.append(f"open_to: unknown {bad} (allowed: {', '.join(sorted(OPEN_TO))})")
    if meta.get("availability", "").lower() not in AVAILABILITY:
        errors.append(f"availability: one of {', '.join(sorted(AVAILABILITY))}")
    modes = [v.strip().lower() for v in meta.get("work_mode", "").split(",") if v.strip()]
    if not modes or any(m not in WORK_MODE for m in modes):
        errors.append(f"work_mode: one or more of {', '.join(sorted(WORK_MODE))}")
    areas = [v.strip() for v in meta.get("areas", "").split(",") if v.strip()]
    if len(areas) > 8:
        errors.append("areas: list at most 8")
    links = [v.strip() for v in meta.get("links", "").split(",") if v.strip()]
    extra = counted_links(text, login, owner_of)
    if len(extra) > MAX_LINKS:
        errors.append(f"the page has {len(extra)} external links ({', '.join(extra)}); the limit is "
                      f"{MAX_LINKS} in the whole page, front matter and text together (links to your own "
                      f"{ORG} pull requests and issues and to your GitHub profile don't count)")
    tags = raw_html(text)
    if tags:
        errors.append(f"use Markdown only, not raw HTML (found {', '.join(tags[:5])})")
    for link in links:
        if not link.startswith("https://"):
            errors.append(f"links: '{link}' must start with https://")
    words = len(re.findall(r"\S+", body))
    if words > 300:
        errors.append(f"the page has {words} words; the limit is 300")
    for section in SECTIONS:
        if section not in body:
            errors.append(f"missing section '{section}'")
    if not ORG_PR_LINK.search(body):
        errors.append(f"link at least one merged {ORG} pull request of yours")
    whole = "\n".join(meta.values()) + "\n" + body
    if EMAIL.search(whole):
        errors.append("remove email addresses (link a contact page instead)")
    if PHONE.search(whole):
        errors.append("remove phone numbers")
    if TRACKING.search(whole):
        errors.append("remove referral, affiliate, tracking or shortened links")
    for pattern, message, _example in EXTRA_RULES:
        if re.search(pattern, whole, re.IGNORECASE):
            errors.append(message)
    return [f"{path}: {e}" for e in errors]
