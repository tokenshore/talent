"""Tests for scripts/ (standard library unittest; Pillow for the avatar test)."""
from __future__ import annotations

import io
import shutil
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import build_index  # noqa: E402
import check_pr  # noqa: E402
import entry  # noqa: E402
from hub import EXTRA_RULES, MAINTAINERS, ORG  # noqa: E402

LOGIN = "octo-dev"
PAGE = f"""---
github: {LOGIN}
name: Octo Dev
headline: Rust and Python engineer
availability: available-now
open_to: contract, consulting
work_mode: remote, hybrid
location: Lisbon, Portugal
timezone: UTC+0
areas: Rust, Python, testing
links: https://example.com, https://www.linkedin.com/in/octo-dev
---

## What I can do for you

I make slow services fast and keep them tested.

## Proof of work

- [A fix I shipped](https://github.com/{ORG}/some-repo/pull/12)

## How to reach me

Through the links above.
"""

USER = {"type": "User", "name": "Octo Dev", "bio": "Engineer", "location": "Lisbon",
        "company": "", "blog": "", "avatar_url": "https://avatars.example/u/1?v=4"}


class Pages(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        (self.dir / "people").mkdir()
        self.addCleanup(shutil.rmtree, self.dir)

    def write(self, text: str, login: str = LOGIN) -> Path:
        path = self.dir / "people" / f"{login}.md"
        path.write_text(text, encoding="utf-8")
        return path

    def errors(self, text: str, author: str | None = LOGIN) -> list[str]:
        return entry.validate(self.write(text), author)

    def test_template_page_is_valid(self):
        self.assertEqual(self.errors(PAGE), [])

    def test_template_file_is_rejected_until_filled_in(self):
        errs = entry.validate(self.write((ROOT / "TEMPLATE.md").read_text(encoding="utf-8"),
                                         "your-github-username"), None)
        self.assertTrue(any("replace the template values" in e for e in errs))

    def test_needs_a_pull_request_in_this_org(self):
        other = PAGE.replace(f"github.com/{ORG}/", "github.com/some-other-org/")
        self.assertTrue(any("pull request" in e for e in self.errors(other)))

    def test_org_link_is_case_insensitive(self):
        self.assertEqual(self.errors(PAGE.replace(ORG, ORG.upper())), [])

    def test_issue_link_is_not_proof_of_a_merged_pr(self):
        issue = PAGE.replace("/pull/12", "/issues/12")
        self.assertTrue(any("pull request" in e for e in self.errors(issue)))

    def test_someone_elses_page(self):
        self.assertTrue(any("your own page" in e for e in self.errors(PAGE, "intruder")))

    def test_github_field_matches_file_name(self):
        self.assertTrue(any("must match the file name" in e
                            for e in self.errors(PAGE.replace(f"github: {LOGIN}", "github: other"))))

    def test_contact_details_and_tracking(self):
        for extra, why in (("mail me: a.person@example.com", "email"),
                           ("call +44 20 7946 0000", "phone"),
                           ("https://example.com/?utm_source=x", "tracking"),
                           ("https://bit.ly/abc", "shortened")):
            with self.subTest(why=why):
                self.assertNotEqual(self.errors(PAGE + extra + "\n"), [])

    def test_field_values(self):
        for old, new in (("availability: available-now", "availability: maybe"),
                         ("open_to: contract, consulting", "open_to: anything"),
                         ("work_mode: remote, hybrid", "work_mode: moon"),
                         ("links: https://example.com", "links: http://example.com"),
                         ("location: Lisbon, Portugal", "shoe_size: 9")):
            with self.subTest(field=new):
                self.assertNotEqual(self.errors(PAGE.replace(old, new)), [])

    def test_word_limit(self):
        self.assertTrue(any("limit is 300" in e for e in self.errors(PAGE + "word " * 300)))

    def test_missing_front_matter(self):
        self.assertTrue(self.errors("no front matter\n"))

    def test_extra_rules(self):
        for _pattern, message, example in EXTRA_RULES:
            with self.subTest(message=message):
                self.assertIn(message, " ".join(self.errors(PAGE + example + "\n")))


def fake_api(*, search_users=None, merged=1, user=None, socials=()):
    """A stand-in for check_pr.get that answers the calls eligibility() makes."""
    def get(url, raw=False):
        if "/search/users" in url:
            if isinstance(search_users, Exception):
                raise search_users
            return {"total_count": 1} if search_users is None else search_users
        if "/search/issues" in url:
            assert "is%3Apublic" in url and ORG.lower() in url.lower(), url
            return {"total_count": merged}
        if url.endswith("/social_accounts"):
            return list(socials)
        if "/users/" in url:
            return dict(USER if user is None else user)
        raise AssertionError(f"unexpected call {url}")
    return get


class Eligibility(unittest.TestCase):
    def run_check(self, **kw) -> list[str]:
        with mock.patch.object(check_pr, "get", fake_api(**kw)), \
             mock.patch.object(check_pr, "has_uploaded_avatar", return_value=True):
            return check_pr.eligibility(LOGIN)

    def test_eligible(self):
        self.assertEqual(self.run_check(), [])

    def test_flagged_account_422(self):
        err = urllib.error.HTTPError("u", 422, "Unprocessable", {}, io.BytesIO())
        self.assertIn("unavailable (422)", self.run_check(search_users=err)[0])

    def test_rate_limit_is_not_blamed_on_the_account(self):
        err = urllib.error.HTTPError("u", 403, "rate limited", {}, io.BytesIO())
        with self.assertRaises(urllib.error.HTTPError):
            self.run_check(search_users=err)

    def test_flagged_account_hidden_from_search(self):
        self.assertIn("does not list", self.run_check(search_users={"total_count": 0})[0])

    def test_no_merged_pr_in_org(self):
        self.assertTrue(any("no merged pull request" in p for p in self.run_check(merged=0)))

    def test_incomplete_profile(self):
        bare = {"type": "User", "name": "", "bio": "", "avatar_url": "https://a/u"}
        self.assertEqual(len(self.run_check(user=bare)), 3)

    def test_social_account_counts_as_contact(self):
        bare = dict(USER, location="")
        self.assertEqual(self.run_check(user=bare, socials=[{"provider": "x"}]), [])

    def test_organisation_accounts_are_refused(self):
        self.assertIn("not a personal account", self.run_check(user=dict(USER, type="Organization"))[0])


class Avatar(unittest.TestCase):
    def avatar(self, colours: int) -> bool:
        from PIL import Image

        img = Image.new("RGB", (128, 128), (240, 240, 240))
        for i in range(1, colours):
            img.putpixel((i, i), (i * 7 % 256, 40, 90))
        buf = io.BytesIO()
        img.save(buf, "PNG")
        with mock.patch.object(check_pr, "get", return_value=buf.getvalue()):
            return check_pr.has_uploaded_avatar("https://avatars.example/u/1?v=4")

    def test_identicon_is_not_uploaded(self):
        self.assertFalse(self.avatar(2))

    def test_photo_is_uploaded(self):
        self.assertTrue(self.avatar(50))


class PullRequest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        (self.dir / "people").mkdir()
        (self.dir / "people" / f"{LOGIN}.md").write_text(PAGE, encoding="utf-8")
        self.addCleanup(shutil.rmtree, self.dir)

    def main(self, author, *files) -> int:
        with mock.patch.object(check_pr, "eligibility", return_value=[]), \
             mock.patch("builtins.print"):
            return check_pr.main(["check_pr.py", str(self.dir), author, *files])

    def test_own_page(self):
        self.assertEqual(self.main(LOGIN, f"people/{LOGIN}.md"), 0)

    def test_other_files_are_refused(self):
        self.assertEqual(self.main(LOGIN, f"people/{LOGIN}.md", "README.md"), 1)
        self.assertEqual(self.main(LOGIN, "scripts/check_pr.py"), 1)

    def test_removing_own_page(self):
        (self.dir / "people" / f"{LOGIN}.md").unlink()
        self.assertEqual(self.main(LOGIN, f"people/{LOGIN}.md"), 0)

    def test_maintainer_changes(self):
        self.assertTrue(MAINTAINERS)
        self.assertEqual(self.main(sorted(MAINTAINERS)[0], "README.md"), 0)


class Index(unittest.TestCase):
    def test_build(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        shutil.copy(ROOT / "README.md", tmp / "README.md")
        (tmp / "people").mkdir()
        (tmp / "people" / "README.md").write_text("<!-- -->\n", encoding="utf-8")
        (tmp / "people" / f"{LOGIN}.md").write_text(PAGE, encoding="utf-8")
        with mock.patch.object(build_index, "ROOT", tmp), \
             mock.patch.object(build_index, "merged_prs", return_value="[3](u)"), \
             mock.patch("builtins.print"):
            self.assertEqual(build_index.main(), 0)
        readme = (tmp / "README.md").read_text(encoding="utf-8")
        self.assertIn(f"[Octo Dev](people/{LOGIN}.md)", readme)
        self.assertIn("**Available now**", readme)
        self.assertEqual(readme.count(build_index.START), 1)

    def test_committed_readme_matches_people(self):
        """README.md has an empty directory while people/ holds no pages."""
        pages = [p for p in (ROOT / "people").glob("*.md") if p.name != "README.md"]
        if not pages:
            self.assertIn("_No entries yet.", (ROOT / "README.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
