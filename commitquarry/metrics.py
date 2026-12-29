"""Deterministic history metrics for CommitQuarry.

The score formulas are intentionally small and visible.  They are heuristics
for deciding where to look next, not defect probabilities or performance
benchmarks.  Every metric can be traced back to the commits in the log.
"""

from __future__ import annotations

import fnmatch
import math
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from itertools import combinations
from typing import Iterable, Sequence

from .gitlog import Commit, FileChange, HistoryFilters

WEEKDAYS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
SCHEMA_VERSION = 1


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _author_key(commit: Commit) -> str:
    return (commit.email or commit.author).strip().casefold()


def _author_display(commits: Sequence[Commit]) -> dict[str, str]:
    names: dict[str, str] = {}
    for commit in commits:
        names.setdefault(_author_key(commit), commit.author)
    return names


def summarize(commits: Sequence[Commit]) -> dict:
    files: set[str] = set()
    authors: set[str] = set()
    added = deleted = binary_changes = 0
    for commit in commits:
        authors.add(_author_key(commit))
        for change in commit.files:
            files.add(change.path)
            added += change.added
            deleted += change.deleted
            binary_changes += int(change.binary)
    dates = sorted(c.date for c in commits)
    return {
        "commits": len(commits),
        "authors": len(authors),
        "files": len(files),
        "insertions": added,
        "deletions": deleted,
        "churn": added + deleted,
        "net": added - deleted,
        "binary_changes": binary_changes,
        "active_days": len({d.date() for d in dates}),
        "first_commit": dates[0].isoformat() if dates else None,
        "last_commit": dates[-1].isoformat() if dates else None,
    }


def author_stats(commits: Sequence[Commit], top: int | None = None) -> list[dict]:
    rows: dict[str, dict] = {}
    for c in commits:
        key = _author_key(c)
        row = rows.setdefault(key, {
            "name": c.author, "email": c.email, "commits": 0, "insertions": 0,
            "deletions": 0, "churn": 0, "files": set(), "_last": c.date,
        })
        row["name"] = c.author
        row["email"] = c.email
        row["commits"] += 1
        row["insertions"] += sum(x.added for x in c.files)
        row["deletions"] += sum(x.deleted for x in c.files)
        row["churn"] = row["insertions"] + row["deletions"]
        row["files"].update(x.path for x in c.files)
        row["_last"] = max(row["_last"], c.date)
    result = []
    for row in sorted(rows.values(), key=lambda r: (-r["churn"], -r["commits"], r["name"])):
        row = dict(row)
        row["files"] = len(row["files"])
        row["last"] = row.pop("_last").isoformat()
        result.append(row)
    return result[:top] if top else result


def rhythm(commits: Sequence[Commit]) -> dict:
    weekdays = [0] * 7
    hours = [0] * 24
    for c in commits:
        weekdays[c.date.weekday()] += 1
        hours[c.date.hour] += 1
    peak_day = max(range(7), key=lambda i: (weekdays[i], -i)) if commits else None
    peak_hour = max(range(24), key=lambda i: (hours[i], -i)) if commits else None
    return {
        "weekdays": [{"day": WEEKDAYS[i], "count": weekdays[i]} for i in range(7)],
        "hours": [{"hour": i, "count": hours[i]} for i in range(24)],
        "peak_day": WEEKDAYS[peak_day] if peak_day is not None else None,
        "peak_hour": peak_hour,
    }


def _hotspot_score(churn: int, revisions: int, authors: int) -> float:
    """Relative "look here first" score; not a bug probability."""
    return math.log1p(churn) * (1.0 + 0.35 * math.log1p(revisions)) * (1.0 + 0.25 * math.log1p(authors))


def file_stats(commits: Sequence[Commit]) -> list[dict]:
    files: dict[str, dict] = {}
    for c in commits:
        seen_in_commit: set[str] = set()
        for change in c.files:
            if change.path in seen_in_commit:
                continue
            seen_in_commit.add(change.path)
            row = files.setdefault(change.path, {
                "path": change.path, "revisions": 0, "insertions": 0, "deletions": 0,
                "churn": 0, "binary_changes": 0, "_authors": Counter(), "_last": c.date,
            })
            row["revisions"] += 1
            row["insertions"] += change.added
            row["deletions"] += change.deleted
            row["churn"] = row["insertions"] + row["deletions"]
            row["binary_changes"] += int(change.binary)
            row["_authors"][(c.author, c.email)] += 1
            row["_last"] = max(row["_last"], c.date)
    result: list[dict] = []
    for row in files.values():
        owners = row.pop("_authors")
        last = row.pop("_last")
        authors = len(owners)
        # The most-frequent author; name/email make ties deterministic.
        primary: tuple[str, str] = max(owners.items(), key=lambda kv: (kv[1], kv[0]))[0]
        row["authors"] = authors
        row["primary_author"] = primary[0]
        row["primary_email"] = primary[1]
        row["last"] = last.isoformat()
        row["score"] = round(_hotspot_score(row["churn"], row["revisions"], authors), 2)
        result.append(row)
    result.sort(key=lambda r: (-r["score"], -r["revisions"], r["path"]))
    for i, row in enumerate(result, 1):
        row["rank"] = i
    return result


def couplings(commits: Sequence[Commit], *, min_revisions: int = 3, min_coupling: float = 30.0,
              max_files: int = 30, top: int | None = None) -> list[dict]:
    """Find file pairs that changed in the same commits.

    A commit touching more than ``max_files`` files is ignored: broad mechanical
    edits (formatting, dependency bumps, generated files) otherwise create many
    false pairs.  ``degree`` is shared / min(revisions_a, revisions_b).
    """
    revisions: Counter[str] = Counter()
    shared: Counter[tuple[str, str]] = Counter()
    shared_churn: Counter[tuple[str, str]] = Counter()
    for c in commits:
        paths = sorted({x.path for x in c.files})
        for p in paths:
            revisions[p] += 1
        if len(paths) < 2 or len(paths) > max_files:
            continue
        by_path = {x.path: x.churn for x in c.files}
        for a, b in combinations(paths, 2):
            shared[(a, b)] += 1
            shared_churn[(a, b)] += by_path.get(a, 0) + by_path.get(b, 0)
    result: list[dict] = []
    for (a, b), count in shared.items():
        ra, rb = revisions[a], revisions[b]
        if min(ra, rb) < min_revisions:
            continue
        degree = count / min(ra, rb) * 100.0
        if degree < min_coupling:
            continue
        result.append({
            "a": a, "b": b, "shared": count, "revisions_a": ra, "revisions_b": rb,
            "degree": round(degree, 1), "average_churn": round(shared_churn[(a, b)] / count, 1),
        })
    result.sort(key=lambda r: (-r["degree"], -r["shared"], r["a"], r["b"]))
    return result[:top] if top else result


def suggest_reviewers(commits: Sequence[Commit], targets: Sequence[str], top: int = 5) -> list[dict]:
    """Rank authors by commits touching files matching any target pattern."""
    matched_commits = 0
    matched_files: set[str] = set()
    rows: dict[str, dict] = {}
    for c in commits:
        hits = []
        for change in c.files:
            if not targets or any(_matches(change.path, pattern) for pattern in targets):
                hits.append(change.path)
        if not hits:
            continue
        matched_commits += 1
        matched_files.update(hits)
        key = _author_key(c)
        row = rows.setdefault(key, {
            "name": c.author, "email": c.email, "commits": 0, "files": set(), "_last": c.date,
        })
        row["name"] = c.author
        row["email"] = c.email
        row["commits"] += 1
        row["files"].update(hits)
        row["_last"] = max(row["_last"], c.date)
    result = []
    for row in rows.values():
        row = dict(row)
        row["files"] = len(row["files"])
        row["last"] = row.pop("_last").isoformat()
        row["share"] = round(row["commits"] / matched_commits * 100.0, 1) if matched_commits else 0.0
        result.append(row)
    result.sort(key=lambda r: (-r["commits"], r["name"]))
    return result[:top]


def _matches(path: str, pattern: str) -> bool:
    path = path.replace("\\", "/")
    pattern = pattern.replace("\\", "/")
    if fnmatch.fnmatch(path, pattern):
        return True
    if pattern.endswith("/"):
        return path.startswith(pattern)
    if "/" not in pattern and path.rsplit("/", 1)[-1] == pattern:
        return True
    return False


def build_report(root: str, commits: Sequence[Commit], filters: HistoryFilters | None = None,
                 *, top: int = 10, min_coupling: float = 30.0, min_revisions: int = 3,
                 max_files: int = 30) -> dict:
    filters = filters or HistoryFilters()
    files = file_stats(commits)
    hot = []
    for row in files[:top]:
        hot.append({k: row[k] for k in (
            "rank", "path", "revisions", "authors", "insertions", "deletions",
            "churn", "score", "primary_author", "last",
        )})
    return {
        "schema": SCHEMA_VERSION,
        "tool": {"name": "CommitQuarry", "version": "1.0.0"},
        "repository": {"name": root.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1] or root, "root": root},
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "filters": {
            "since": filters.since, "until": filters.until, "author": filters.author,
            "include": list(filters.includes), "exclude": list(filters.excludes),
            "include_merges": filters.include_merges, "all_refs": filters.all_refs,
        },
        "summary": summarize(commits),
        "authors": author_stats(commits, top),
        "rhythm": rhythm(commits),
        "hotspots": hot,
        "coupling": couplings(commits, min_revisions=min_revisions, min_coupling=min_coupling,
                               max_files=max_files, top=top),
    }
