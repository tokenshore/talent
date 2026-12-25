"""Tests for the directory table (scripts/build_index.py) and its workflow."""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import build_index  # noqa: E402
from hub import ORG  # noqa: E402

PAGE = """---
github: {login}
name: {name}
headline: {headline}
availability: {availability}
open_to: contract
work_mode: remote
location: Lisbon, Portugal
timezone: UTC+0
areas: Rust, testing
---

## What I can do for you

Tests.

## Proof of work

- [A fix](https://github.com/{org}/repo/pull/1)
"""


def ok(count: str = "4") -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess([], 0, stdout=f"{count}\n", stderr="")


def failed(*_args, **_kwargs):
    raise subprocess.CalledProcessError(1, "gh", stderr="HTTP 403: API rate limit exceeded")


class Table(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        shutil.copy(ROOT / "README.md", self.dir / "README.md")
        (self.dir / "people").mkdir()
        (self.dir / "people" / "README.md").write_text("<!-- -->\n", encoding="utf-8")
        patch = mock.patch.object(build_index, "ROOT", self.dir)
        patch.start()
        self.addCleanup(patch.stop)

    def add(self, login: str, name: str, availability: str = "open-to-offers",
            headline: str = "Rust engineer") -> None:
        (self.dir / "people" / f"{login}.md").write_text(
            PAGE.format(login=login, name=name, headline=headline, availability=availability, org=ORG),
            encoding="utf-8")

    def build(self) -> tuple[int, str]:
        with mock.patch("builtins.print"):
            code = build_index.main()
        return code, (self.dir / "README.md").read_text(encoding="utf-8")

    def directory(self, readme: str) -> list[str]:
        return readme.split(build_index.START)[1].split(build_index.END)[0].strip().splitlines()

    def test_rows_columns_and_order(self):
        self.add("zed", "Zed Open")
        self.add("amy", "Amy Busy", availability="not-looking")
        self.add("bob", "Bob Free", availability="available-now", headline="Builds <b>things</b> | fast")
        with mock.patch.object(build_index.subprocess, "run", return_value=ok("7")):
            code, readme = self.build()
        self.assertEqual(code, 0)
        lines = self.directory(readme)
        self.assertEqual(lines[:2], build_index.HEADER)
        columns = len(build_index.HEADER[0].split("|"))
        for line in lines[2:]:
            self.assertEqual(len(re.split(r"(?<!\\)\|", line)), columns, line)
        self.assertIn("[Bob Free](people/bob.md)", lines[2])  # available now comes first
        self.assertIn("**Available now**<br>contract · remote", lines[2])
        self.assertIn("&lt;b&gt;things&lt;/b&gt; \\| fast", lines[2])
        self.assertIn("<br>Lisbon, Portugal, UTC+0", lines[2])
        self.assertIn("[Amy Busy]", lines[3])
        self.assertIn("Not looking", lines[3])
        self.assertIn(f"[7](https://github.com/search?q=org%3A{ORG}+is%3Apublic+is%3Apr+is%3Amerged"
                      "+author%3Abob&type=pullrequests)", lines[2])

    def test_rebuild_is_stable(self):
        self.add("amy", "Amy")
        with mock.patch.object(build_index.subprocess, "run", return_value=ok()):
            _, first = self.build()
            _, second = self.build()
        self.assertEqual(first, second)
        self.assertEqual(first.count(build_index.START), 1)

    def test_no_pages(self):
        with mock.patch.object(build_index.subprocess, "run", side_effect=AssertionError):
            code, readme = self.build()
        self.assertEqual(code, 0)
        self.assertEqual(self.directory(readme), [build_index.EMPTY])

    def test_search_retries_then_succeeds(self):
        self.add("amy", "Amy")
        attempts = [subprocess.CalledProcessError(1, "gh", stderr="rate limit"), ok("2")]
        with mock.patch.object(build_index.subprocess, "run", side_effect=attempts), \
             mock.patch.object(build_index.time, "sleep"):
            code, readme = self.build()
        self.assertEqual(code, 0)
        self.assertIn("[2](", readme)

    def test_search_failure_leaves_readme_unchanged(self):
        """A failed search must not publish a wrong count: the workflow then opens no pull request."""
        self.add("amy", "Amy")
        before = (self.dir / "README.md").read_text(encoding="utf-8")
        with mock.patch.object(build_index.subprocess, "run", side_effect=failed), \
             mock.patch.object(build_index.time, "sleep") as sleep, \
             mock.patch("sys.stderr"):
            code, after = self.build()
        self.assertEqual(code, 1)
        self.assertEqual(sleep.call_count, build_index.ATTEMPTS - 1)
        self.assertEqual(before, after)

    def test_missing_gh_cli(self):
        self.add("amy", "Amy")
        with mock.patch.object(build_index.subprocess, "run", side_effect=FileNotFoundError("gh")), \
             mock.patch("sys.stderr"):
            code, _ = self.build()
        self.assertEqual(code, 1)


class Workflow(unittest.TestCase):
    text = (ROOT / ".github" / "workflows" / "directory.yml").read_text(encoding="utf-8")

    def test_actions_are_pinned_to_commits(self):
        uses = re.findall(r"uses:\s*(\S+)", self.text)
        self.assertTrue(uses)
        for ref in uses:
            self.assertRegex(ref, r"^[\w.-]+/[\w.-]+@[0-9a-f]{40}$")

    def test_permissions_are_only_what_it_needs(self):
        block = re.search(r"^permissions:\n((?:  .*\n)+)", self.text, re.M).group(1)
        self.assertEqual(sorted(line.strip() for line in block.splitlines()),
                         ["contents: write", "pull-requests: write"])
        self.assertEqual(self.text.count("permissions:"), 1)

    def test_triggers(self):
        for trigger in ("push:", "schedule:", "workflow_dispatch:", '"people/**"'):
            self.assertIn(trigger, self.text)
        self.assertNotIn("pull_request_target", self.text)

    def test_never_pushes_to_main(self):
        self.assertIn('git push --quiet --force origin "$BRANCH"', self.text)
        self.assertEqual(len(re.findall(r"git push", self.text)), 1)
        self.assertIn("BRANCH: directory-refresh", self.text)


if __name__ == "__main__":
    unittest.main()
