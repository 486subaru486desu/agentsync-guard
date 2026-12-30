# agentsync-guard

[English](README.md) | **简体中文**

在 **Codex**、**Gemini CLI**、**Claude Code**、**Cursor**、**GitHub Copilot**、**Windsurf**、**Cline**、**OpenCode**、**Roo Code** 与 **Aider** 之间双向同步 AI 编程规则——并内置**开源前隐私安检**与**本地 MCP 配置体检**。

[![CI](https://github.com/486subaru486desu/agentsync-guard/actions/workflows/ci.yml/badge.svg)](https://github.com/486subaru486desu/agentsync-guard/actions/workflows/ci.yml)
[![privacy guard](assets/privacy-badge.svg)](https://github.com/486subaru486desu/agentsync-guard)
[![Release](https://img.shields.io/github/v/release/486subaru486desu/agentsync-guard)](https://github.com/486subaru486desu/agentsync-guard/releases)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

![agentsync-guard terminal demo](assets/demo.svg)

## 核心痛点

同时混用多款 AI 编程助手时，常见两个麻烦：
1. 规则文件分散（`AGENTS.md`、`GEMINI.md`、`CLAUDE.md`、`.cursorrules`、`.github/copilot-instructions.md`……），改一次要复制多份；
2. 仓库公开或同步时，容易不小心把 **API Key / Token**、**Git 历史里的私人邮箱**、**Windows/macOS 本机绝对路径**、**旧账号名 / 内部代号**，甚至 **MCP 配置里的硬编码密钥**一起推上公网。

`agentsync-guard` 用一个轻量跨平台 CLI 把这些问题一次性解决：

| 命令 | 作用 |
| :--- | :--- |
| `init` | 初始化 `agentsync.yaml` 和 `.agents/rules.md`（支持 `--preset`、`--all-presets`、`--template python\|ts\|fullstack`、`--from`） |
| `sync` / `pull` | 双向同步规则、检测手动修改冲突、`--dry-run` 预览 diff，并在同步/拉回前默认做隐私安检 |
| `status` | 只读检查各目标文件状态（`IN-SYNC` / `OUTDATED` / `MISSING` / `UNMANAGED` / `MODIFIED`） |
| `audit` | 扫描规则文件、暂存区（`--staged`）、`.gitignore`、已跟踪敏感文件与全量 Git 历史；支持 `--json`、`--sarif`、`--html`、`--baseline` |
| `clean-plan` | 生成可直接复制执行的安全清理步骤（备份、`git rm --cached`、`git filter-repo --mailmap`、`--fix-gitignore`） |
| `hook` | 安全安装 / 卸载 / 查看 Git `pre-commit` 隐私拦截钩子（默认毫秒级 `--staged` 模式，绝不擅自覆盖已有钩子） |
| `mcp-audit` | 校验项目内 MCP JSON 配置文件语法、可执行命令是否存在于 `PATH`、硬编码密钥与本机路径 |
| `doctor` | 一键总览 Git 邮箱、规则漂移、pre-commit 钩子、隐私风险与 MCP 配置健康状态 |
| `web` | 在本机浏览器中编辑规则、勾选工具、查看差异、确认同步并检查隐私风险 |

## 本地 Web 管理面板

![规则工作台与同步目标](assets/dashboard.zh-CN.png)

面板已加入开发分支，下面固定版本的 v0.7.1 尚未包含。可在本仓库的开发副本中直接体验。

```bash
# 在临时项目中试用，退出后自动清理
uv run --no-project --with . agentsync-guard web --demo

# 打开已初始化的项目
uv run --no-project --with . agentsync-guard web ./my-project
```

安装开发版后，在已有 `agentsync.yaml` 和公共规则文件的项目目录运行 `agentsync-guard web`。新项目先运行 `agentsync-guard init`。如需指定端口并手动打开浏览器，可用 `agentsync-guard web --port 8765 --no-open`。

1. 在左侧编辑 Markdown。**保存规则**只预览并保存公共源文件。勾选右侧工具后点**预览同步**，可把草稿与所选目标一起更新。勾选只影响本次操作，不改写 YAML。
2. 在预览窗口切换文件，检查增删内容后再确认。遇到冲突、预览过期、达到阻断级别的风险或检查未完成，面板会停止写入。即使关闭了命令行阻断阈值，面板仍会拦截高风险内容。文件逐个替换，磁盘错误可能导致部分文件已更新。
3. **隐私审计**显示磁盘上的规则检查结果。**全量扫描**会检查项目文本文件，并按配置检查 Git 历史。最多列出前 200 项，省略匹配原文。

服务只监听 `127.0.0.1`，每次启动都会生成新的本地访问链接。请勿分享完整链接。在终端按 Ctrl+C 停止服务。界面资源随安装包提供，无需安装 Node.js。源文件超过 512,000 个 UTF-8 字节或单文件差异超过 200,000 个字符时，请使用命令行。

## 安装

需要 **Python 3.10+**（`git` 可选，用于历史扫描、`--staged` 与 `hook`）。

```bash
# 使用 uv（推荐）
uv tool install git+https://github.com/486subaru486desu/agentsync-guard.git@v0.7.1

# 或使用 pipx
pipx install git+https://github.com/486subaru486desu/agentsync-guard.git@v0.7.1
```

## 快速上手

```bash
# 1. 初始化新项目。已有 AGENTS.md 的项目可用 init --from AGENTS.md
agentsync-guard init --all-presets

# 2. 预览 diff、同步或开启保存即同步监听（默认带前置隐私安检）
agentsync-guard sync --dry-run
agentsync-guard sync
agentsync-guard watch

# 3. 如果在 Codex 里改了 AGENTS.md，一键反向拉回公共源再分发
agentsync-guard pull codex --dry-run
agentsync-guard pull codex
agentsync-guard sync

# 4. 开源前全量隐私体检（无需 agentsync.yaml 也可独立运行）
agentsync-guard audit --all -s old-handle --sensitive-file .agentsync.terms.local
agentsync-guard clean-plan --fix-gitignore -o CLEANUP.md

# 5. 安装 Git 提交前自动拦截钩子（默认只扫暂存区，极快）
agentsync-guard hook install

# 6. 校验项目里的 MCP 配置 JSON，或一键跑总览体检
agentsync-guard presets
agentsync-guard mcp-audit
agentsync-guard doctor --all

# 7. 导出离线单文件 HTML 报告或 SVG 隐私徽章，或干跑脱敏工作区路径与敏感词
agentsync-guard audit --all --html report.html
agentsync-guard audit --all --badge privacy-badge.svg
agentsync-guard sanitize --all -s old-handle --apply
```

![agentsync-guard doctor dashboard](assets/doctor.svg)

## 同步冲突与自动化

以下功能已加入开发分支，安装示例中固定的 v0.7.1 尚未包含这些更新。

```bash
# 只同步 Codex 和 Claude，任一文件冲突就都先不写
agentsync-guard sync -t codex -t claude --abort-on-conflict

# 自动监听时也能按批次检查冲突
agentsync-guard watch --abort-on-conflict

# 输出机器可读的状态报告
agentsync-guard status --json
```

- **整批检查**。默认仍会跳过有冲突的文件并更新其他目标。`--abort-on-conflict` 与 `--force` 互斥。程序会先检查所有选中的目标，再逐个替换文件。若写入途中磁盘出错，已完成的文件不会自动回滚。
- **反向同步**。如果公共源与上次同步时的校验值不一致，源文件含引用或条件块，或目标带有专属文件头、附加文件，`pull` 会提示冲突。先用 `pull codex --dry-run` 查看差异，再把改动合并到对应源文件。确实要整份替换时才使用 `pull codex --force`。未托管的输入没有历史校验值，无法判断两端是否都改过。
- **状态报告**。`status --json` 返回是否存在差异（`drifted`）、各状态数量（`summary`）和目标名称、路径、状态（`targets`）。退出码 0 表示一致，1 表示存在差异，2 表示参数或配置有误。JSON 省略规则正文，不能同时使用 `--show-diff`。
- **隐私检查**。默认审计和监听会跟踪项目内嵌套的 `@include`，包括 `.agents/` 之外的文件。`sync`、`watch` 和 `pull` 还会检查准备写入或预览的内容。即使输入文件被工作区扫描排除，输出内容仍需通过检查。`--force` 保留隐私检查。

## 模块化拆分与按工具条件段落

在 `.agents/rules.md` 中支持安全相对路径引用和条件输出（对普通 Markdown 阅读完全无干扰）：

```markdown
<!-- @include .agents/rules.d/security.md -->

<!-- @only codex,claude -->
提交改动前优先执行 `pytest -q`。
<!-- @endonly -->

<!-- @exclude cursor -->
总结修改时优先给出精简 diff。
<!-- @endexclude -->
```

## GitHub Actions 一行接入

```yaml
- uses: actions/checkout@v4
- uses: 486subaru486desu/agentsync-guard@v0.7.1
  with:
    mode: both
    args: --all --strict
```

## Windows 与编码兼容性

- 所有文件读写强制 UTF-8，支持中文文件名与 CRLF/LF 归一化哈希（避免 `core.autocrlf=true` 误报冲突）。
- 终端表格使用 ASCII 安全框线，避免 Windows PowerShell 5.1（CP936/GBK）乱码或 `UnicodeEncodeError`。
- 所有扫描报告均自动脱敏，绝不把完整密钥或自定义敏感词明文回显到终端/JSON/SARIF 日志中。

## 隐私提醒

请**不要**把真实的旧账号名、内部代号或私人邮箱提交进公开仓库的 `agentsync.yaml`。建议通过 `--sensitive` 参数或已加入 `.gitignore` 的 `--sensitive-file` 传入。

## 许可证

[MIT](LICENSE)
