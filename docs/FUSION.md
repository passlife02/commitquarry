# 交叉融合笔记

CommitQuarry 的问题来自两个已有工具的交叉处：**我想在终端里快速知道“先读哪里、谁会这段历史、哪些文件总是一起改”**。它不要求上传仓库，也不打开浏览器。

| 维度 | 公开参考 | 学到的机制 | CommitQuarry 的独立实现 | 验证 |
|---|---|---|---|---|
| 终端统计切片 | [git-quick-stats](https://github.com/git-quick-stats/git-quick-stats) | 仓库历史可以按作者、星期、小时、时间范围、路径直接分维；终端交互/非交互都可用 | `gitlog.py` + `metrics.py` + `render.py`：`authors`、`rhythm`、`--since/--until/--author/--include/--exclude`、`--format terminal\|markdown\|json` | 合成仓库 6 提交；作者过滤、since、路径过滤测试 |
| 评审人候选 | [git-quick-stats](https://github.com/git-quick-stats/git-quick-stats) | “谁经常改这个路径”可用于建议 review | `suggest_reviewers(commits, targets)`；按目标路径/glob 的历史匹配提交数排序，给出 share 与最后活跃时间 | `docs/*.md` 只命中 Bob；`src/a.py` 命中 Alice+Bob 共 5 次 |
| 演化分析 | [Code Maat](https://github.com/adamtornhill/code-maat) | 不只读代码快照，而是读 VCS 历史：churn、ownership、logical coupling、热点从历史里来 | `file_stats`、`author_stats`、`couplings`、`build_report`；用 `git log --all --numstat --no-renames` 作为输入，不依赖代码文本 | `tests/test_commitquarry.py` 手算 churn/修订数/耦合；`src/a.py` 5 次修订、第一热点；`a↔b` shared=4、degree=100% |
| 逻辑耦合 | [Code Maat](https://github.com/adamtornhill/code-maat) | 两个文件总在同一提交出现，是值得调查的隐式依赖信号 | `degree = shared ÷ min(rev_a, rev_b) × 100%`；`--min-revisions`、`--min-coupling`、`--max-files` 三个噪声旋钮 | 收紧 `min_revisions=6` 后无耦合；文件数超 `max_files` 的提交跳过 |
| 审慎读结果 | [Code Maat](https://github.com/adamtornhill/code-maat) / [git-sim](https://github.com/initialcommit-com/git-sim) | Code Maat 强调 churn/ownership 是启发式；git-sim 体现“先看影响再动手”的只读前置思路 | 所有分数标为“相对启发式，不代表缺陷概率”；CLI 全程只读且不联网；JSON 带 `schema: 1`、`generated_at` 与 filters，便于追查口径 | 测试断言没有 HTML/script/ANSI；空仓库和非法仓库给明确结果 |
| 明确不跟 | git-sim / 常见 web dashboard | 浏览器交互图、托管 viewer、页面/账号/采集 | **没有页面、没有服务器、没有 HTML 产物**；只输出 stdout 或用户指定的 Markdown/JSON 文件 | 测试断言渲染无 `<html>`/`<script>`；项目依赖为 0 |

## 新增的融合点（来源没有直接做、或口径不同）

1. **把“读历史热点”和“who to ask”放在一条命令里**：`reviewers --for` 由同一份 `Commit` 列表驱动，不需要先导出 CSV 再让另一个工具读。
2. **把 churn/ownership 压成可解释的相对分数**：`score` 公式写在 README 和 Markdown 报告里；用户可以只按 revisions 或 churn 重排（JSON 输出含全部原字段）。
3. **单文件、零依赖、跨平台终端**：Windows 默认会乱码的管道编码问题也处理（CLI 强制 UTF-8，`BrokenPipe` 安静退出），不需要 rich、pandas 或 Git 绑定库。
4. **可自动化的三格式输出**：同一份内部 `dict` 直接渲染终端 / Markdown / JSON，`--output` 落盘；适合本地看一眼，也适合塞进 CI 工件。

## 没有做的事

- 没有复制任一参考仓库的代码。Code Maat 用 Clojure、git-quick-stats 是 shell；CommitQuarry 是 Python 标准库实现，所有函数与测试均为本项目新写。
- 没有实现 git-quick-stats 的交互菜单、Docker 包装、reviewer 邮件建议等全部功能；也没有实现 Code Maat 的全部分析（例如 main-dev、communication、fragmentation）。
- 没有使用真正缺陷数据来验证“热点分能预测 bug”。它只是把 churn、频率和作者数变成可排序的阅读线索；禁止把分数当成缺陷概率。
- 没有修改被分析仓库：`git log` 是唯一写不进对象库的命令；本项目不执行 `git commit/reset/checkout` 等操作。

## 参考

- git-quick-stats — <https://github.com/git-quick-stats/git-quick-stats>（MIT）
- Code Maat — <https://github.com/adamtornhill/code-maat>（GPL-3.0；仅阅读公开 README 了解分析口径）
- git-sim — <https://github.com/initialcommit-com/git-sim>（只读前置与“不隐藏影响”思路；本项目不是 git-sim 的替代品）
