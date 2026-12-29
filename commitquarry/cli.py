"""Command-line interface for CommitQuarry."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Sequence

from . import __version__
from .gitlog import GitError, HistoryFilters, load_history
from .metrics import build_report, suggest_reviewers
from .render import render_json, render_markdown, render_reviewers, render_terminal

COMMANDS = {"report", "hotspots", "coupling", "authors", "reviewers"}


def _positive(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("需要正整数") from exc
    if number < 1:
        raise argparse.ArgumentTypeError("需要正整数")
    return number


def _add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("path", nargs="?", default=".", help="Git 仓库路径（默认当前目录）")
    parser.add_argument("--since", metavar="DATE", help="只统计该日期之后的提交（传给 git --since）")
    parser.add_argument("--until", metavar="DATE", help="只统计该日期之前的提交（传给 git --until）")
    parser.add_argument("--author", metavar="TEXT", help="作者名或邮箱包含此文本（不区分大小写）")
    parser.add_argument("--include", action="append", default=[], metavar="PATHSPEC", help="只统计匹配的路径，可重复")
    parser.add_argument("--exclude", action="append", default=[], metavar="PATHSPEC", help="排除匹配的路径，可重复")
    parser.add_argument("--merges", action="store_true", help="包含 merge commit（默认跳过，避免重复 churn）")
    parser.add_argument("--single-branch", action="store_true", help="只读当前分支历史（默认 --all）")
    parser.add_argument("--top", type=_positive, default=10, help="每节最多显示的条数（默认 10）")
    parser.add_argument("--min-coupling", type=float, default=30.0, metavar="PERCENT", help="逻辑耦合最低 degree（默认 30）")
    parser.add_argument("--min-revisions", type=_positive, default=3, help="参与耦合统计的文件最少修订次数（默认 3）")
    parser.add_argument("--max-files", type=_positive, default=30, help="超过此文件数的提交不计入耦合（默认 30）")
    parser.add_argument("--format", choices=("terminal", "markdown", "json"), default="terminal")
    parser.add_argument("--output", "-o", metavar="FILE", help="写入文件而不是标准输出")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="commitquarry",
        description="CommitQuarry — 把 Git 历史当作矿场：热点文件、作者、节律与逻辑耦合。纯终端，零依赖，不联网。",
    )
    parser.add_argument("--version", action="version", version=f"CommitQuarry {__version__}")
    sub = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    report = sub.add_parser("report", help="完整报告（默认）")
    _add_common(report)
    hotspots = sub.add_parser("hotspots", help="只输出热点文件排行")
    _add_common(hotspots)
    coupling = sub.add_parser("coupling", help="只输出逻辑耦合文件对")
    _add_common(coupling)
    authors = sub.add_parser("authors", help="只输出作者贡献与提交节律")
    _add_common(authors)
    reviewers = sub.add_parser("reviewers", help="按历史接触频率推荐评审人")
    _add_common(reviewers)
    reviewers.add_argument("--for", dest="for_patterns", action="append", default=[], metavar="PATTERN", help="要评审的文件或 glob，可重复")
    return parser


def run(args: argparse.Namespace) -> int:
    filters = HistoryFilters(
        since=args.since,
        until=args.until,
        author=args.author,
        includes=tuple(args.include or ()),
        excludes=tuple(args.exclude or ()),
        include_merges=args.merges,
        all_refs=not args.single_branch,
    )
    root, commits = load_history(args.path, filters)
    report = build_report(
        str(root), commits, filters, top=args.top, min_coupling=args.min_coupling,
        min_revisions=args.min_revisions, max_files=args.max_files,
    )
    use_color = sys.stdout.isatty() and not os.environ.get("NO_COLOR")
    if args.command == "reviewers":
        targets = tuple(args.for_patterns or ())
        if not targets:
            raise GitError("reviewers 需要至少一个 --for PATTERN（例如 --for 'src/*.py'）")
        rows = suggest_reviewers(commits, targets, top=args.top)
        text = render_reviewers(report, targets, rows, fmt=args.format, color=use_color)
    else:
        only = {
            "report": None,
            "hotspots": {"hotspots"},
            "coupling": {"coupling"},
            "authors": {"authors", "rhythm"},
        }[args.command]
        if args.format == "json":
            text = render_json(report)
        elif args.format == "markdown":
            text = render_markdown(report, only=only)
        else:
            text = render_terminal(report, color=use_color, only=only)
    if not text.endswith("\n"):
        text += "\n"
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8", newline="\n")
    else:
        sys.stdout.write(text)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    # Windows pipes default to the legacy ANSI code page; emit UTF-8 so the
    # Chinese labels and box drawing survive redirection and CI logs.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    raw = list(sys.argv[1:] if argv is None else argv)
    if not raw:
        build_parser().print_help()
        return 0
    # ``commitquarry .`` is a friendly alias for ``commitquarry report .``.
    if raw[0] not in COMMANDS and raw[0] not in ("-h", "--help", "--version"):
        raw.insert(0, "report")
    args = build_parser().parse_args(raw)
    try:
        return run(args)
    except GitError as exc:
        print(f"commitquarry: {exc}", file=sys.stderr)
        return 2
    except BrokenPipeError:
        # A downstream pager (``less``, ``head``) closed the pipe.  Redirect
        # stdout to the null device so the interpreter's final flush is quiet
        # and the process still exits successfully on Windows and POSIX.
        try:
            devnull = os.open(os.devnull, os.O_WRONLY)
            os.dup2(devnull, sys.stdout.fileno())
        except OSError:
            pass
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
