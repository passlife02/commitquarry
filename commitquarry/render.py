"""Terminal and Markdown renderers for CommitQuarry (no HTML, no server)."""

from __future__ import annotations

import json
import unicodedata
from typing import Iterable, Sequence

RESET = "\x1b[0m"
DIM = "\x1b[2m"
BOLD = "\x1b[1m"
CYAN = "\x1b[36m"
YELLOW = "\x1b[33m"
MAGENTA = "\x1b[35m"
GREEN = "\x1b[32m"
RED = "\x1b[31m"


def _width(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)


def _pad(text: str, width: int, right: bool = False) -> str:
    fill = " " * max(0, width - _width(text))
    return fill + text if right else text + fill


def _table(headers: Sequence[str], rows: Sequence[Sequence[str]], aligns: Sequence[str] | None = None) -> list[str]:
    aligns = aligns or ["left"] * len(headers)
    widths = [_width(h) for h in headers]
    for row in rows:
        for i, value in enumerate(row):
            widths[i] = max(widths[i], _width(str(value)))
    def line(values: Sequence[str]) -> str:
        return "  ".join(_pad(str(v), widths[i], aligns[i] == "right") for i, v in enumerate(values)).rstrip()
    out = [line(headers), "  ".join("─" * width for width in widths)]
    out.extend(line(row) for row in rows)
    return out


def _bar(value: int, maximum: int, width: int = 20) -> str:
    if maximum <= 0:
        return "·" * width
    filled = round(value / maximum * width)
    return "█" * filled + "·" * (width - filled)


def _date(value: str | None) -> str:
    return value[:10] if value else "—"


def render_terminal(report: dict, *, color: bool = False, only: Iterable[str] | None = None) -> str:
    only = set(only) if only else None
    def want(section: str) -> bool:
        return only is None or section in only

    def tint(text: str, code: str) -> str:
        return f"{code}{text}{RESET}" if color else text

    s = report["summary"]
    repo = report["repository"]["name"]
    lines = [tint(f"COMMIT QUARRY // {repo}", BOLD)]
    lines.append("─" * min(88, max(56, _width(f"COMMIT QUARRY // {repo}"))))
    lines.append(f"提交 {s['commits']}  作者 {s['authors']}  文件 {s['files']}  新增 +{s['insertions']}  删除 -{s['deletions']}  净变化 {s['net']:+d}")
    lines.append(f"时间 {_date(s['first_commit'])} → {_date(s['last_commit'])}  活跃 {s['active_days']} 天  二进制变更 {s['binary_changes']}")
    f = report["filters"]
    applied = []
    for key in ("since", "until", "author"):
        if f.get(key):
            applied.append(f"{key}={f[key]}")
    for key in ("include", "exclude"):
        if f.get(key):
            applied.append(f"{key}={','.join(f[key])}")
    if f.get("include_merges"):
        applied.append("include_merges=True")
    if not f.get("all_refs", True):
        applied.append("all_refs=False")
    if applied:
        lines.append(tint("过滤 " + "  ".join(applied), DIM))
    lines.append("")

    if want("authors"):
        lines.append(tint("作者 · 按 churn 排序", CYAN))
        rows = [[str(i), a["name"], str(a["commits"]), f"+{a['insertions']}/-{a['deletions']}", str(a["files"]), _date(a["last"])] for i, a in enumerate(report["authors"], 1)]
        lines.extend(_table(["#", "AUTHOR", "COMMITS", "CHURN", "FILES", "LAST"], rows, ["right", "left", "right", "right", "right", "left"]))
        lines.append("")

    if want("rhythm"):
        r = report["rhythm"]
        lines.append(tint("提交节律", CYAN))
        values = [x["count"] for x in r["weekdays"]]
        maximum = max(values, default=0)
        rows = [[x["day"], str(x["count"]), _bar(x["count"], maximum)] for x in r["weekdays"]]
        lines.extend(_table(["DAY", "COMMITS", ""], rows, ["left", "right", "left"]))
        peak_day = r["peak_day"] or "—"
        peak_hour = f"{r['peak_hour']:02d}:00" if r["peak_hour"] is not None else "—"
        lines.append(f"高峰：{peak_day} · {peak_hour}")
        lines.append("")

    if want("hotspots"):
        lines.append(tint("热点文件 · 改动密度 × 频率 × 作者数", YELLOW))
        if report["hotspots"]:
            rows = [[str(h["rank"]), f"{h['score']:.2f}", str(h["revisions"]), str(h["authors"]), f"+{h['insertions']}/-{h['deletions']}", h["path"], h["primary_author"]] for h in report["hotspots"]]
            lines.extend(_table(["#", "SCORE", "REV", "AUTH", "CHURN", "PATH", "PRIMARY"], rows, ["right", "right", "right", "right", "right", "left", "left"]))
        else:
            lines.append("（没有可统计的提交）")
        lines.append(tint("分数为相对启发式，用于定位阅读顺序，不代表缺陷概率。", DIM))
        lines.append("")

    if want("coupling"):
        lines.append(tint("逻辑耦合 · 同一提交一起改动的文件", GREEN))
        if report["coupling"]:
            rows = [[f"{c['degree']:.1f}%", str(c["shared"]), f"{c['a']} ↔ {c['b']}", f"{c['average_churn']:.1f}"] for c in report["coupling"]]
            lines.extend(_table(["DEGREE", "SHARED", "PAIR", "ØCHURN"], rows, ["right", "right", "left", "right"]))
            lines.append(tint("degree = shared ÷ min(rev_a, rev_b)；忽略超过 max_files 的批量提交。", DIM))
        else:
            lines.append("（未发现达到阈值的文件对；可放宽 --min-coupling / --min-revisions）")
        lines.append("")

    if only is None:
        lines.append(tint("只读分析 · 不修改仓库 · 无网络请求 · JSON/Markdown：--format", DIM))
    return "\n".join(lines).rstrip()


def _md(text: object) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def _md_table(headers: Sequence[str], rows: Sequence[Sequence[object]]) -> list[str]:
    out = ["| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"]
    for row in rows:
        out.append("| " + " | ".join(_md(v) for v in row) + " |")
    return out


def render_markdown(report: dict, *, only: Iterable[str] | None = None) -> str:
    only = set(only) if only else None
    def want(section: str) -> bool:
        return only is None or section in only
    s = report["summary"]
    lines = [f"# CommitQuarry · {report['repository']['name']}", ""]
    if only is None:
        lines.append(f"> 提交 {s['commits']} · 作者 {s['authors']} · 文件 {s['files']} · +{s['insertions']} / -{s['deletions']} · 净变化 {s['net']:+d}")
        lines.append("")
    if want("authors"):
        lines += ["## 作者", ""] + _md_table(["#", "作者", "提交", "新增", "删除", "文件", "最后活跃"], [[i, a["name"], a["commits"], a["insertions"], a["deletions"], a["files"], _date(a["last"])] for i, a in enumerate(report["authors"], 1)]) + [""]
    if want("rhythm"):
        r = report["rhythm"]
        lines += ["## 提交节律", ""] + _md_table(["星期", "提交"], [[x["day"], x["count"]] for x in r["weekdays"]]) + [""]
        peak = r["peak_hour"]
        lines.append(f"高峰：**{r['peak_day'] or '—'}** · **{f'{peak:02d}:00' if peak is not None else '—'}**")
        lines.append("")
    if want("hotspots"):
        lines += ["## 热点文件", "", "`score = ln(1+churn) × (1 + 0.35×ln(1+revisions)) × (1 + 0.25×ln(1+authors))`；用于决定先看哪里，不是缺陷概率。", ""]
        if report["hotspots"]:
            rows = [[h["rank"], f"{h['score']:.2f}", h["revisions"], h["authors"], f"+{h['insertions']}/-{h['deletions']}", f"`{_md(h['path'])}`", h["primary_author"]] for h in report["hotspots"]]
            lines += _md_table(["#", "score", "rev", "authors", "churn", "path", "primary owner"], rows) + [""]
        else:
            lines += ["没有可统计的提交。", ""]
    if want("coupling"):
        lines += ["## 逻辑耦合", "", "同一提交中一起改动的文件对；`degree = shared ÷ min(revisions_a, revisions_b)`。超过 `max_files` 的批量提交会被忽略。", ""]
        if report["coupling"]:
            rows = [[f"{c['degree']:.1f}%", c["shared"], f"`{_md(c['a'])}` ↔ `{_md(c['b'])}`", c["average_churn"]] for c in report["coupling"]]
            lines += _md_table(["degree", "shared", "pair", "average churn"], rows) + [""]
        else:
            lines += ["没有达到阈值的文件对。", ""]
    if only is None:
        f = report["filters"]
        applied = {k: v for k, v in f.items() if v not in (None, [], False) and not (k == "all_refs" and v is True)}
        if applied:
            lines += ["---", "", "过滤条件：" + " · ".join(f"{k}={v}" for k, v in applied.items()) + ""]
        lines += ["---", "", "只读分析 · 不修改仓库 · 无网络请求。"]
    return "\n".join(lines).rstrip() + "\n"


def render_json(report: dict) -> str:
    return json.dumps(report, ensure_ascii=False, indent=2) + "\n"


def render_reviewers(report: dict, targets: Sequence[str], rows: Sequence[dict], *, fmt: str = "terminal", color: bool = False) -> str:
    repo = report["repository"]["name"]
    if fmt == "json":
        return json.dumps({"repository": report["repository"], "for": list(targets), "reviewers": list(rows)}, ensure_ascii=False, indent=2) + "\n"
    if fmt == "markdown":
        lines = [f"# CommitQuarry · 评审人建议 · {repo}", "", "目标：" + "、".join(f"`{_md(t)}`" for t in targets), ""]
        if rows:
            lines += _md_table(["#", "贡献者", "匹配提交", "占比", "匹配文件", "最后相关提交"], [[i, r["name"], r["commits"], f"{r['share']:.1f}%", r["files"], _date(r["last"])] for i, r in enumerate(rows, 1)])
        else:
            lines.append("没有匹配到相关历史。")
        lines += ["", "按历史接触频率推荐，只是了解上下文的候选人，不是能力评分。", ""]
        return "\n".join(lines)
    title = f"REVIEWERS // {repo}"
    lines = [title, "─" * min(88, max(48, _width(title))), "目标：" + ", ".join(targets), ""]
    if rows:
        table_rows = [[str(i), r["name"], str(r["commits"]), f"{r['share']:.1f}%", str(r["files"]), _date(r["last"])] for i, r in enumerate(rows, 1)]
        lines += _table(["#", "REVIEWER", "MATCHES", "SHARE", "FILES", "LAST"], table_rows, ["right", "left", "right", "right", "right", "left"])
    else:
        lines.append("没有匹配到相关历史。")
    note = "按历史接触频率推荐，只是了解上下文的候选人，不是能力评分。"
    lines += [(DIM + note + RESET) if color else note]
    return "\n".join(lines).rstrip()
