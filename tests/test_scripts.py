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


class Links(unittest.TestCase):
    """Every external link in the page counts toward the limit of 3, wherever it appears."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        (self.dir / "people").mkdir()
        self.addCleanup(shutil.rmtree, self.dir)

    def errors(self, text: str, owner_of=None) -> list[str]:
        path = self.dir / "people" / f"{LOGIN}.md"
        path.write_text(text, encoding="utf-8")
        return entry.validate(path, LOGIN, owner_of)

    def link_errors(self, text: str, owner_of=None) -> list[str]:
        return [e for e in self.errors(text, owner_of) if "external links" in e]

    def test_body_links_count_with_front_matter_links(self):
        # 2 in front matter + 2 in the body = 4
        page = PAGE + "- [Blog](https://blog.example.org)\n- [Talk](https://talks.example.net/1)\n"
        errs = self.link_errors(page)
        self.assertEqual(len(errs), 1)
        self.assertIn("has 4 external links", errs[0])

    def test_three_links_are_fine(self):
        self.assertEqual(self.errors(PAGE + "- [Blog](https://blog.example.org)\n"), [])

    def test_bare_urls_and_www_count(self):
        page = PAGE + "See https://one.example.org and www.two.example.org\n"
        self.assertIn("has 4 external links", " ".join(self.link_errors(page)))

    def test_html_href_counts(self):
        page = PAGE + '<a href="https://one.example.org">x</a> <a href="https://two.example.org">y</a>\n'
        self.assertIn("has 4 external links", " ".join(self.link_errors(page)))

    def test_links_without_front_matter_field(self):
        page = PAGE.replace("links: https://example.com, https://www.linkedin.com/in/octo-dev\n", "")
        body = "".join(f"- [{i}](https://site{i}.example.org)\n" for i in range(4))
        self.assertIn("has 4 external links", " ".join(self.link_errors(page + body)))

    def test_same_link_twice_counts_once(self):
        page = PAGE + "Reach me at [my site](https://example.com/) or https://www.linkedin.com/in/octo-dev.\n"
        self.assertEqual(self.errors(page), [])

    def test_own_org_pull_requests_and_issues_are_free(self):
        body = "".join(f"- [PR {n}](https://github.com/{ORG}/repo/pull/{n})\n" for n in range(20, 30))
        body += f"- [Issue](https://github.com/{ORG}/repo/issues/7#issuecomment-1)\n"
        body += f"- [Files](https://github.com/{ORG}/repo/pull/31/files)\n"
        self.assertEqual(self.errors(PAGE + body), [])
        self.assertEqual(self.errors(PAGE + body, owner_of=lambda repo, n: LOGIN.upper()), [])

    def test_someone_elses_org_pull_requests_count(self):
        body = "".join(f"- [PR {n}](https://github.com/{ORG}/repo/pull/{n})\n" for n in range(20, 22))
        owner = lambda repo, n: LOGIN if n == 12 else "someone-else"  # noqa: E731
        self.assertIn("has 4 external links", " ".join(self.link_errors(PAGE + body, owner)))

    def test_missing_org_pull_request_counts(self):
        body = "".join(f"- [PR {n}](https://github.com/{ORG}/repo/pull/{n})\n" for n in range(20, 22))
        owner = lambda repo, n: LOGIN if n == 12 else None  # noqa: E731
        self.assertIn("has 4 external links", " ".join(self.link_errors(PAGE + body, owner)))

    def test_other_orgs_count(self):
        body = "".join(f"- [PR {n}](https://github.com/some-other-org/repo/pull/{n})\n" for n in range(2))
        self.assertIn("has 4 external links", " ".join(self.link_errors(PAGE + body)))

    def test_own_profile_is_free_but_own_repositories_count(self):
        free = PAGE + f"- [GitHub](https://github.com/{LOGIN.upper()})\n- https://github.com/{LOGIN}/\n"
        self.assertEqual(self.errors(free), [])
        repos = PAGE + f"- https://github.com/{LOGIN}/a\n- https://github.com/{LOGIN}/b\n"
        self.assertIn("has 4 external links", " ".join(self.link_errors(repos)))
        other = PAGE + "- https://github.com/someone\n- https://github.com/other\n"
        self.assertIn("has 4 external links", " ".join(self.link_errors(other)))


class Html(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        (self.dir / "people").mkdir()
        self.addCleanup(shutil.rmtree, self.dir)

    def errors(self, text: str) -> list[str]:
        path = self.dir / "people" / f"{LOGIN}.md"
        path.write_text(text, encoding="utf-8")
        return [e for e in entry.validate(path, LOGIN) if "raw HTML" in e]

    def test_raw_html_is_rejected(self):
        for html in ('<a href="https://example.com">site</a>', '<img src="https://example.com/x.png">',
                     "<details><summary>More</summary>text</details>", "line<br/>break", "<!-- hidden -->",
                     "<DIV>shout</DIV>"):
            with self.subTest(html=html):
                self.assertEqual(len(self.errors(PAGE + html + "\n")), 1)

    def test_markdown_is_fine(self):
        for text in ("<https://example.com>", "`Vec<T>` in code", "```rust\nlet v: Vec<u8> = vec![];\n```",
                     "a < b and c > d", "x<5 and y>3"):
            with self.subTest(text=text):
                self.assertEqual(self.errors(PAGE + text + "\n"), [])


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

    def main(self, author, *files, owner=LOGIN) -> int:
        with mock.patch.object(check_pr, "eligibility", return_value=[]), \
             mock.patch.object(check_pr, "issue_author", return_value=owner), \
             mock.patch("builtins.print"):
            return check_pr.main(["check_pr.py", str(self.dir), author, *files])

    def test_pull_requests_linked_must_be_the_authors_to_be_free(self):
        page = self.dir / "people" / f"{LOGIN}.md"
        page.write_text(PAGE + f"- https://github.com/{ORG}/r/pull/1\n- https://github.com/{ORG}/r/pull/2\n",
                        encoding="utf-8")
        self.assertEqual(self.main(LOGIN, f"people/{LOGIN}.md"), 0)
        self.assertEqual(self.main(LOGIN, f"people/{LOGIN}.md", owner="someone-else"), 1)

    def test_issue_author(self):
        with mock.patch.object(check_pr, "get", return_value={"user": {"login": "octo-dev"}}) as get:
            self.assertEqual(check_pr.issue_author("repo", 5), "octo-dev")
        self.assertTrue(get.call_args[0][0].endswith(f"/repos/{ORG}/repo/issues/5"))
        missing = urllib.error.HTTPError("u", 404, "Not Found", {}, io.BytesIO())
        with mock.patch.object(check_pr, "get", side_effect=missing):
            self.assertIsNone(check_pr.issue_author("repo", 5))
        limited = urllib.error.HTTPError("u", 403, "rate limited", {}, io.BytesIO())
        with mock.patch.object(check_pr, "get", side_effect=limited), self.assertRaises(urllib.error.HTTPError):
            check_pr.issue_author("repo", 5)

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
