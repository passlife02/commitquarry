# CommitQuarry · 提交采石场

**把 Git 历史当成矿场，而不是把代码库再做成一个网站。**

`CommitQuarry` 是一个纯终端、零运行时依赖、只读的 Python CLI：从已有 Git 仓库的提交历史里挖出**热点文件、作者贡献、提交节律、逻辑耦合与评审人候选**。它不启动服务器、不生成 HTML、不改仓库、不联网。

> 灵感来自 [git-quick-stats](https://github.com/git-quick-stats/git-quick-stats) 的终端统计、[Code Maat](https://github.com/adamtornhill/code-maat) 的演化分析（churn / ownership / logical coupling）；代码和公式均为独立实现，详见 [docs/FUSION.md](docs/FUSION.md)。

## 安装

需要 Python 3.10+ 与 `git`。运行时依赖为零（仅 Python 标准库）。

```bash
# 在仓库根目录
pip install -e .
# 或直接运行，无需安装
python -m commitquarry .
```

## 用法

```bash
# 完整终端报告（默认命令，路径可省略，省略即当前目录）
commitquarry
commitquarry report /path/to/repo

# 指定输出格式：terminal（默认）/ markdown / json
commitquarry report . --format markdown
commitquarry report . --format json --output quarry.json

# 只看一个截面
commitquarry hotspots . --top 15
commitquarry coupling . --min-coupling 40 --min-revisions 4
commitquarry authors .

# 按历史接触频率推荐评审人（支持多个 --for glob）
commitquarry reviewers . --for "src/**/*.py" --for "docs/*.md"

# 过滤：时间、作者、路径（Git pathspec）
commitquarry report . --since 2026-01-01 --until 2026-12-31
commitquarry report . --author "Alice" --include "src/*" --exclude "generated/*"
commitquarry report . --top 5 --max-files 20
```

命令选项一览：

| 选项 | 含义 |
|---|---|
| `--since`, `--until` | 交给 `git log --since/--until`，支持 Git 的日期写法 |
| `--author TEXT` | 作者名或邮箱包含 TEXT（不区分大小写） |
| `--include PATHSPEC` | 只统计匹配路径，可重复；遵循 Git pathspec |
| `--exclude PATHSPEC` | 排除匹配路径，可重复 |
| `--merges` | 不跳过 merge commit（默认跳过；合并 diff 可能为空） |
| `--single-branch` | 只读当前分支（默认 `--all`，跟随所有 refs） |
| `--top N` | 每节最多条数，默认 10 |
| `--min-coupling PERCENT` | 逻辑耦合下限，默认 30 |
| `--min-revisions N` | 参与耦合统计的文件最少修订数，默认 3 |
| `--max-files N` | 超过 N 个文件的提交不计入耦合，默认 30 |
| `--format terminal\|markdown\|json` | 输出格式；`json` 含完整字段与 schema 版本 |
| `--output FILE`, `-o FILE` | 写入 UTF-8 文件 |
| `--version` | 版本号 |

`--include` / `--exclude` 使用 Git 自己的路径筛选语法，不是 shell glob；例如 `--include '*.py' --exclude 'vendor/*'`。

## 输出长什么样

```text
COMMIT QUARRY // cacheloom
────────────────────────────────────────────────────────
提交 1  作者 1  文件 28  新增 +2468  删除 -0  净变化 +2468
...
作者 · 按 churn 排序
#  AUTHOR       COMMITS     CHURN  FILES  LAST
...
热点文件 · 改动密度 × 频率 × 作者数
#  SCORE  REV  AUTH    CHURN  PATH                 PRIMARY
1   9.13    1     1  +524/-0  assets/lab.js        13282189190
...

逻辑耦合 · 同一提交一起改动的文件
DEGREE  SHARED  PAIR            ØCHURN
100.0%      4  src/a.py ↔ src/b.py   18.5
```

终端采用等宽排版，CJK 字符宽度用 `unicodedata.east_asian_width` 计算；通过管道重定向时自动关闭颜色/不输出 ANSI。`--format markdown` 生成可粘到 Issue / PR / 文档的 Markdown 表格，`--format json` 是稳定的、可继续编程处理的结构。

## 指标口径（都可以手算）

- **churn** = `insertions + deletions`（`git log --numstat` 的行变更，不含二进制内容）。
- **作者**：以邮箱小写（缺邮箱时用姓名）聚合；提交数、增删行、涉及文件数、最后活跃时间。
- **提交节律**：按提交自带的本地日期时间统计星期几 / 小时；`--all` 已去重可达提交。
- **热点分数**：`ln(1+churn) × (1 + 0.35·ln(1+revisions)) × (1 + 0.25·ln(1+authors))`。它是相对排序启发式，**不是缺陷概率**，也不含运行时性能结论。
- **逻辑耦合**：同一次提交里一起改动的文件对。`degree = shared ÷ min(revisions_a, revisions_b) × 100%`；忽略变更文件数超过 `--max-files` 的提交，避免格式化/批量生成制造伪耦合。
- **评审人候选**：在匹配 `--for` 的文件上，历史提交次数最多的作者，`share = 该作者匹配提交 ÷ 全部匹配提交`。是“了解这段历史的人”，不是能力排名。
- **不采集**：不读文件内容，不调用网络，不写 Git 对象，不生成 HTML/站点。merge commit 默认跳过（与 Code Maat 的常规口径一致）。

## 与相似工具的关系

| 参考 | 我们吸收了什么 | 我们的落点 |
|---|---|---|
| [git-quick-stats](https://github.com/git-quick-stats/git-quick-stats) | 终端里的多维分布、按时间/作者/路径切片、评审人候选 | `authors` / 星期节律 / `reviewers --for` / 过滤参数 |
| [Code Maat](https://github.com/adamtornhill/code-maat) | 从 VCS 轨迹而不是代码快照分析：churn、ownership、logical coupling | `hotspots` / `coupling` / 主作者与热点分数 |
| [git-sim](https://github.com/initialcommit-com/git-sim) | “先看影响再决定行动”的只读前置检查；它优秀的交互展示是 website-first | 我们反过来坚持**纯终端 + 可重定向 + 可 JSON 化**，不提供 web UI |

详细映射、明确不复刻的部分见 [docs/FUSION.md](docs/FUSION.md)。

## 限制

- 只分析 Git 能给出的历史。浅克隆、改写历史、挤压合并（squash）会改变可观察到的耦合与 churn。
- 重命名通过 `--no-renames` 显示为删除+新增，跨重命名耦合不会合并。
- merge commit 的 `--numstat` 常常为空；`--merges` 仅适合统计可见变更，不等价于逐父 diff。
- 未做作者身份合并（同一个人的多个邮箱会被视为不同作者），也不猜测姓名。
- 大仓库读取一次完整 `git log --all --numstat`，内存与耗时随提交数增长；可先用 `--since` 或 `--include` 缩小。
- 启发式排序用于决定先读哪里；它不能证明某文件有 bug，也不能替代测试、性能剖析或人工审查。

## 作为 Python 库使用

```python
from commitquarry import HistoryFilters, load_history, build_report, suggest_reviewers

root, commits = load_history(".", HistoryFilters(since="2026-01-01"))
report = build_report(str(root), commits, top=10)
reviewers = suggest_reviewers(commits, ["src/*.py"], top=5)
```

公开 API：`load_history(repo=".", filters: HistoryFilters | None = None) -> (Path, list[Commit])`、`build_report(root, commits, filters=None, *, top=10, min_coupling=30.0, min_revisions=3, max_files=30) -> dict`、`suggest_reviewers(commits, targets, top=5)`。

## 开发与验证

```bash
python -m unittest discover -s tests -v   # 11 tests, synthetic git repos + CLI/render checks
python -m commitquarry report . --top 5  # 在本仓库自测
```

测试使用临时 Git 仓库构造了 6 个带固定时间、作者与增删行的提交，覆盖：`numstat` 解析、二进制、作者过滤、since 过滤、路径/排除、零提交空仓库、热点、100% 耦合、阈值收紧、评审人、终端/Markdown/JSON 渲染、CLI 别名与 `--output`。CI 在 Ubuntu 上跑 Python 3.10–3.13。

许可证：[MIT](LICENSE)。参考项目来源与许可见 [NOTICE.md](NOTICE.md)。
