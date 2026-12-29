"""Git history reader for CommitQuarry.

The reader shells out to the git executable and parses ``git log --numstat``.
It deliberately does not use a Git library, so the runtime has no third-party
dependencies and works the same on Windows, macOS and Linux.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterable, Sequence

_RECORD = "\x1e"
_UNIT = "\x1f"


class GitError(RuntimeError):
    """Raised when git is unavailable or the path is not a readable repository."""


@dataclass(frozen=True)
class FileChange:
    path: str
    added: int
    deleted: int
    binary: bool = False

    @property
    def churn(self) -> int:
        return self.added + self.deleted


@dataclass(frozen=True)
class Commit:
    sha: str
    author: str
    email: str
    date: datetime
    subject: str
    files: tuple[FileChange, ...]


@dataclass(frozen=True)
class HistoryFilters:
    since: str | None = None
    until: str | None = None
    author: str | None = None
    includes: tuple[str, ...] = ()
    excludes: tuple[str, ...] = ()
    include_merges: bool = False
    all_refs: bool = True


def _run(command: Sequence[str], *, cwd: str | Path | None = None, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            list(command),
            cwd=str(cwd) if cwd else None,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
    except FileNotFoundError as exc:  # git executable is missing
        raise GitError("找不到 git 可执行文件，请先安装 Git 并把它加入 PATH") from exc


def _decode(raw: bytes) -> str:
    return raw.decode("utf-8", errors="replace")


def find_repo(path: str | Path) -> Path:
    """Return the top-level working-tree directory for *path*."""
    result = _run(["git", "-C", str(path), "rev-parse", "--show-toplevel"])
    if result.returncode != 0:
        message = _decode(result.stderr).strip() or "不是 Git 仓库"
        raise GitError(f"{message}（路径：{path}）")
    return Path(_decode(result.stdout).strip())


def _parse_iso(value: str) -> datetime:
    iso = value.strip()
    if iso.endswith("Z"):
        iso = iso[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(iso)
    except ValueError as exc:
        raise GitError(f"git 返回了无法解析的提交时间：{value!r}") from exc


def parse_log(output: str) -> list[Commit]:
    """Parse the output of our pretty ``git log --numstat`` invocation."""
    commits: list[Commit] = []
    for record in output.split(_RECORD):
        record = record.lstrip("\r\n")
        if not record.strip():
            continue
        lines = record.splitlines()
        header = lines[0].split(_UNIT)
        if len(header) != 5:
            raise GitError("无法解析 git log 记录头：" + repr(lines[0][:120]))
        sha, author, email, iso, subject = header
        files: list[FileChange] = []
        for line in lines[1:]:
            if not line.strip():
                continue
            parts = line.split("\t", 2)
            if len(parts) != 3:
                # ``--numstat`` can emit unusual path lines only for renames;
                # we disable renames, but skipping unknown lines keeps the
                # reader forward-compatible with newer git output.
                continue
            added_s, deleted_s, path = parts
            binary = added_s == "-" or deleted_s == "-"
            try:
                added = 0 if binary else int(added_s)
                deleted = 0 if binary else int(deleted_s)
            except ValueError:
                continue
            if path:
                files.append(FileChange(path=path, added=added, deleted=deleted, binary=binary))
        commits.append(Commit(sha=sha, author=author, email=email, date=_parse_iso(iso), subject=subject, files=tuple(files)))
    return commits


def load_history(repo: str | Path = ".", filters: HistoryFilters | None = None) -> tuple[Path, list[Commit]]:
    """Read commits from *repo* using git.

    Returns ``(repo_root, commits)``.  The default follows all refs and skips
    merge commits, matching the history-mining convention used by Code Maat:
    merge commits usually repeat the files of their parents and would distort
    churn and logical-coupling counts.
    """
    filters = filters or HistoryFilters()
    root = find_repo(repo)
    env = os.environ.copy()
    env.setdefault("LC_ALL", "C.UTF-8")
    # %aI is strict ISO-8601; record/unit separators survive commit messages
    # much more reliably than newline-based pretty formats.
    pretty = "%x1e%H%x1f%an%x1f%ae%x1f%aI%x1f%s"
    command = [
        "git", "-C", str(root), "-c", "core.quotepath=false", "log",
        "--numstat", "--no-renames", "--date=iso-strict",
        f"--pretty=format:{pretty}",
    ]
    if filters.all_refs:
        command.append("--all")
    if not filters.include_merges:
        command.append("--no-merges")
    if filters.since:
        command.append(f"--since={filters.since}")
    if filters.until:
        command.append(f"--until={filters.until}")
    pathspecs: list[str] = list(filters.includes)
    if filters.excludes:
        if not pathspecs:
            pathspecs.append(".")
        pathspecs.extend(f":(exclude){p}" for p in filters.excludes)
    if pathspecs:
        command.append("--")
        command.extend(pathspecs)
    result = _run(command, env=env)
    if result.returncode != 0:
        stderr = _decode(result.stderr).strip()
        # An empty repository has no HEAD yet; that is a valid zero-commit
        # answer rather than a failure.
        lowered = stderr.lower()
        if "does not have any commits yet" in lowered or "your current branch" in lowered and "no commits yet" in lowered:
            return root, []
        raise GitError(f"git log 失败：{stderr or '未知错误'}")
    commits = parse_log(_decode(result.stdout))
    if filters.author:
        needle = filters.author.casefold()
        commits = [c for c in commits if needle in c.author.casefold() or needle in c.email.casefold()]
    # git log prints newest-first; expose a chronological list so library
    # callers (and the "first commit" wording in reports) are unambiguous.
    commits.sort(key=lambda c: c.date)
    return root, commits
