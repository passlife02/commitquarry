"""Zero-dependency tests: synthetic Git repositories + in-process CLI checks."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from commitquarry import GitError, HistoryFilters, build_report, couplings, file_stats, load_history, suggest_reviewers
from commitquarry.cli import main
from commitquarry.render import render_json, render_markdown, render_terminal


def git(cwd: Path, *args: str, env: dict | None = None) -> str:
    full_env = os.environ.copy()
    if env:
        full_env.update(env)
    result = subprocess.run(["git", "-C", str(cwd), *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=full_env, check=False)
    if result.returncode != 0:
        raise AssertionError(result.stderr.decode("utf-8", errors="replace"))
    return result.stdout.decode("utf-8", errors="replace")


def commit(cwd: Path, files: dict[str, str | None], *, author: str, email: str, date: str, subject: str) -> None:
    for name, content in files.items():
        path = cwd / name
        if content is None:
            if path.exists():
                path.unlink()
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    git(cwd, "add", "-A")
    env = {"GIT_AUTHOR_NAME": author, "GIT_AUTHOR_EMAIL": email,
           "GIT_COMMITTER_NAME": author, "GIT_COMMITTER_EMAIL": email,
           "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
    git(cwd, "commit", "-m", subject, env=env)


class FixtureRepository(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory(prefix="commitquarry-test-")
        repo = Path(cls.tmp.name) / "sample"
        repo.mkdir()
        git(repo, "init", "-b", "main")
        git(repo, "config", "user.name", "Fixture")
        git(repo, "config", "user.email", "fixture@example.invalid")
        cls.repo = repo
        commit(repo, {"src/a.py": "a\n" * 20, "src/b.py": "b\n" * 6, "README.md": "hello\n" * 3},
               author="Alice", email="alice@example.com", date="2024-01-01T09:00:00+00:00", subject="initial scaffold")
        commit(repo, {"src/a.py": "a\n" * 24, "src/b.py": "b\n" * 8, "README.md": "hello\n" * 4},
               author="Alice", email="alice@example.com", date="2024-01-02T10:00:00+00:00", subject="second pass")
        commit(repo, {"src/a.py": "a\n" * 28, "src/b.py": "b\n" * 10},
               author="Bob", email="bob@example.com", date="2024-01-03T11:00:00+00:00", subject="bob tweak")
        commit(repo, {"src/a.py": "a\n" * 30, "docs/c.md": "note\n"},
               author="Bob", email="bob@example.com", date="2024-01-04T12:00:00+00:00", subject="docs draft")
        commit(repo, {"src/a.py": "a\n" * 32, "src/b.py": "b\n" * 12, "README.md": "hello\n" * 5},
               author="Alice", email="alice@example.com", date="2024-01-05T13:00:00+00:00", subject="third pass")
        commit(repo, {"data/blob.bin": "\x00\x01\x02"},
               author="Bob", email="bob@example.com", date="2024-01-06T14:00:00+00:00", subject="binary payload")
        cls.root, cls.commits = load_history(repo)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp.cleanup()

    def test_load_history_reads_metadata_and_numstat(self) -> None:
        self.assertEqual(self.root.name, "sample")
        self.assertEqual(len(self.commits), 6)
        first = self.commits[0]
        self.assertEqual(first.author, "Alice")
        self.assertEqual(first.email, "alice@example.com")
        self.assertEqual(first.subject, "initial scaffold")
        self.assertEqual(len(first.files), 3)
        self.assertEqual({f.path for f in first.files}, {"README.md", "src/a.py", "src/b.py"})
        self.assertGreater(first.files[0].added, 0)
        self.assertTrue(any(f.binary for c in self.commits for f in c.files))

    def test_summary_author_and_file_metrics(self) -> None:
        report = build_report(str(self.root), self.commits, top=10)
        s = report["summary"]
        self.assertEqual(s["commits"], 6)
        self.assertEqual(s["authors"], 2)
        self.assertEqual(s["files"], 5)
        self.assertEqual(s["binary_changes"], 1)
        self.assertGreater(s["churn"], 0)
        self.assertEqual([a["name"] for a in report["authors"]].count("Alice"), 1)
        self.assertEqual(sum(a["commits"] for a in report["authors"]), 6)
        files = {f["path"]: f for f in file_stats(self.commits)}
        self.assertEqual(files["src/a.py"]["revisions"], 5)
        self.assertEqual(files["src/b.py"]["revisions"], 4)
        self.assertEqual(files["README.md"]["revisions"], 3)
        self.assertEqual(files["src/a.py"]["authors"], 2)
        self.assertEqual(report["hotspots"][0]["path"], "src/a.py")

    def test_rhythm(self) -> None:
        r = build_report(str(self.root), self.commits)["rhythm"]
        self.assertEqual(r["weekdays"][0]["count"], 1)  # Monday 2024-01-01
        self.assertEqual(sum(x["count"] for x in r["weekdays"]), 6)
        self.assertEqual(r["peak_hour"], 9)  # all ties -> earliest hour
        self.assertEqual(r["peak_day"], "周一")

    def test_logical_coupling_excludes_singletons_and_respects_thresholds(self) -> None:
        result = couplings(self.commits, min_revisions=3, min_coupling=30.0)
        pairs = {(c["a"], c["b"]): c for c in result}
        self.assertIn(("src/a.py", "src/b.py"), pairs)
        self.assertEqual(pairs[("src/a.py", "src/b.py")]["shared"], 4)
        self.assertEqual(pairs[("src/a.py", "src/b.py")]["degree"], 100.0)
        self.assertIn(("README.md", "src/b.py"), pairs)
        self.assertNotIn("docs/c.md", {c["a"] for c in result} | {c["b"] for c in result})
        strict = couplings(self.commits, min_revisions=6, min_coupling=30.0)
        self.assertEqual(strict, [])
        high = couplings(self.commits, min_revisions=3, min_coupling=100.0)
        self.assertTrue(all(c["degree"] >= 100.0 for c in high))

    def test_author_filter_since_and_path_filters(self) -> None:
        _, bob = load_history(self.repo, HistoryFilters(author="BOB"))
        self.assertEqual(len(bob), 3)
        self.assertEqual({c.author for c in bob}, {"Bob"})
        _, alice_mail = load_history(self.repo, HistoryFilters(author="alice@example.com"))
        self.assertEqual(len(alice_mail), 3)
        _, recent = load_history(self.repo, HistoryFilters(since="2024-01-04"))
        self.assertGreaterEqual(len(recent), 2)
        self.assertTrue(all(c.date.date().isoformat() >= "2024-01-04" for c in recent))
        _, docs_only = load_history(self.repo, HistoryFilters(includes=("docs/*",)))
        self.assertTrue(docs_only)
        self.assertTrue(all(any(f.path.startswith("docs/") for f in c.files) for c in docs_only))
        _, no_docs = load_history(self.repo, HistoryFilters(excludes=("docs/*",)))
        self.assertFalse(any(f.path.startswith("docs/") for c in no_docs for f in c.files))

    def test_reviewer_suggestions(self) -> None:
        docs = suggest_reviewers(self.commits, ["docs/*.md"])
        self.assertEqual([r["name"] for r in docs], ["Bob"])
        self.assertEqual(docs[0]["share"], 100.0)
        src = suggest_reviewers(self.commits, ["src/a.py"])
        self.assertEqual({r["name"] for r in src}, {"Alice", "Bob"})
        self.assertEqual(sum(r["commits"] for r in src), 5)

    def test_renderers(self) -> None:
        report = build_report(str(self.root), self.commits, top=3, min_revisions=3)
        terminal = render_terminal(report, color=False)
        self.assertIn("COMMIT QUARRY // sample", terminal)
        self.assertIn("热点文件", terminal)
        self.assertIn("src/a.py", terminal)
        self.assertNotIn("\x1b[", terminal)
        markdown = render_markdown(report)
        self.assertIn("# CommitQuarry · sample", markdown)
        self.assertIn("| score |", markdown)
        encoded = render_json(report)
        decoded = json.loads(encoded)
        self.assertEqual(decoded["summary"]["commits"], 6)
        self.assertEqual(decoded["schema"], 1)
        self.assertNotIn("<html", markdown.lower())
        self.assertNotIn("<script", terminal.lower())

    def test_cli_default_alias_and_formats(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main([str(self.repo), "--format", "json", "--top", "2"]), 0)
        data = json.loads(out.getvalue())
        self.assertEqual(data["summary"]["commits"], 6)
        self.assertEqual(len(data["hotspots"]), 2)

        with tempfile.TemporaryDirectory(prefix="commitquarry-out-") as tmpdir:
            output = Path(tmpdir) / "report.md"
            self.assertEqual(main(["report", str(self.repo), "--format", "markdown", "--output", str(output)]), 0)
            text = output.read_text(encoding="utf-8")
            self.assertIn("# CommitQuarry · sample", text)
            self.assertIn("逻辑耦合", text)

    def test_cli_section_commands_and_reviewers(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(["hotspots", str(self.repo), "--top", "1"]), 0)
        self.assertIn("热点文件", out.getvalue())
        self.assertNotIn("提交节律", out.getvalue())

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(["reviewers", str(self.repo), "--for", "docs/*.md", "--format", "json"]), 0)
        data = json.loads(out.getvalue())
        self.assertEqual(data["reviewers"][0]["name"], "Bob")

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(main(["reviewers", str(self.repo)]), 2)
        self.assertIn("--for", err.getvalue())

    def test_invalid_repository_is_a_clean_error(self) -> None:
        with tempfile.TemporaryDirectory(prefix="commitquarry-not-git-") as tmpdir:
            # The test runner's home directory may itself be a Git worktree;
            # stop discovery at the temp parent so tmpdir is truly outside any
            # repository and the clean error path is the one being exercised.
            old = os.environ.get("GIT_CEILING_DIRECTORIES")
            os.environ["GIT_CEILING_DIRECTORIES"] = str(Path(tmpdir).parent)
            try:
                with self.assertRaises(GitError):
                    load_history(tmpdir)
            finally:
                if old is None:
                    os.environ.pop("GIT_CEILING_DIRECTORIES", None)
                else:
                    os.environ["GIT_CEILING_DIRECTORIES"] = old

    def test_empty_repository_is_a_valid_zero_commit_report(self) -> None:
        with tempfile.TemporaryDirectory(prefix="commitquarry-empty-") as tmpdir:
            git(Path(tmpdir), "init", "-b", "main")
            root, commits = load_history(tmpdir)
            self.assertEqual(commits, [])
            report = build_report(str(root), commits)
            self.assertEqual(report["summary"]["commits"], 0)
            self.assertEqual(report["hotspots"], [])
            self.assertIn("没有可统计的提交", render_terminal(report, color=False))


if __name__ == "__main__":
    unittest.main()
