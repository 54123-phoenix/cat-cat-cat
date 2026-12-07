# 多角色自动巡检、GitHub PR 生成与主代理分级审核工作流

本文档说明仓库 `54123-phoenix/cat-cat-cat`（本地工作区 `e:\ai_test\cat`）的自动化巡检、PR 生成与主代理分级审核工作流 (`automation/pr_workflow`) 的架构、模型配置、安全脱敏、运行方式及 GitHub Actions 门禁模板安装步骤。

---

## 1. 架构概览

工作流采用“**本地 Python 编排器 + 隔离 `git worktree` + GitHub PR 状态机**”的运行形态：

```text
[本地编排器: python -m automation.pr_workflow / scripts/run_pr_workflow.ps1]
   │
   ├── 1. 环境与同步检查 (sync-check)
   │      ├── 校验本地 Git 远端 (54123-phoenix/cat-cat-cat)、分支与工作区状态
   │      ├── 校验 gh 登录态及 OAuth scopes（识别是否包含 workflow scope）
   │      └── 校验 codex (>= 0.174.0) 与 antigravity (agy.EXE) 可执行文件
   │
   ├── 2. 多角色巡检子代理 (inspect，基于隔离 git worktree: artifacts/pr_workflow/worktrees/<run_id>/<role>)
   │      ├── 使用 codex exec 调用 gpt-6.2-astra (reasoning effort: high / xhigh)
   │      ├── 作用域路径守护 (allowed_path_prefixes) + 密钥/敏感赋值脱敏扫描
   │      ├── 轻量本地验证 (compileall / json.loads / typecheck / 定向 pytest)
   │      └── 创建 inspect/<role>-<run_id> 分支、推送 origin 并调用 gh pr create
   │
   └── 3. 主代理分级审核 (review)
          ├── 确定性前置门禁 (Pre-Gate)：密钥扫描、高敏路径拦截、变更规模阈值、危险代码模式、本地验证结果
          ├── 使用 agy.EXE 调用 gemini-4-neon-high (reasoning effort: high) 输出结构化 JSON 裁决
          ├── Fail-Closed 最终合议：仅当 Pre-Gate 全部放行且主代理判定 low risk / 无安全泄露风险 / 明显简单时标记 PASS
          ├── 同步 GitHub 状态：
          │     ├── PASS    -> 标签 auto-reviewed-pass，评论 <!-- main-reviewer:PASS -->，Commit Status (main-reviewer/antigravity)=success
          │     └── BLOCKED -> 标签 needs-human-approval，评论 <!-- main-reviewer:BLOCKED -->，Commit Status (main-reviewer/antigravity)=failure
          ├── 硬性约束：全流程禁止自动合并 (无任何 gh pr merge 或 Merge API 调用)，最终合并必须由用户手动确认
          └── 输出脱敏运行报告至 artifacts/pr_workflow/<run_id>/report.json
```

之所以采用本地编排器驱动本地 CLI，是因为 `codex`（ChatGPT Desktop/Appx 认证）与 `antigravity`（`agy.EXE` 本地会话认证）均依赖本机桌面认证上下文，无法在无本机凭证的 GitHub Hosted Runner 中直接运行；同时在当前 `gh` token 仅具备 `gist, read:org, repo` 权限时，工作流通过 `repo` 权限即可落地的 Label + Review Comment + Commit Status (`main-reviewer/antigravity`) 在 GitHub 上强制呈现审核状态。

---

## 2. R2 七大巡检维度与角色配置

所有角色在 `automation/pr_workflow/roles.py` 中声明式定义，覆盖 R2 要求的全部 7 个维度：

| Role ID | 巡检维度（R2） | Codex 模型与思考强度 | 分支前缀 | 允许修改范围（Scope Guard） |
|---|---|---|---|---|
| `code_quality` | 代码质量与结构重构（规范、冗余、可维护性） | `gpt-6.2-astra` / `high` | `inspect/code-quality` | `cat-backend/app/`, `cat-frontend/src/`, `cat-miniprogram/src/` |
| `security_audit` | 安全性与数据泄露审计（敏感信息/密钥、鉴权、注入等风险） | `gpt-6.2-astra` / `xhigh` | `inspect/security-audit` | `cat-backend/app/`, `cat-frontend/src/`, `cat-miniprogram/src/`, `.env.example`, `docker-compose.yml` |
| `product_ux` | 功能完善与产品视角（缺失流程、交互逻辑、产品体验） | `gpt-6.2-astra` / `high` | `inspect/product-ux` | `cat-frontend/src/`, `cat-miniprogram/src/`, `cat-backend/app/api/`, `cat-backend/app/schemas.py` |
| `frontend_layout` | 前端优化与按钮分布（页面布局、按钮位置与层级、交互流畅度） | `gpt-6.2-astra` / `high` | `inspect/frontend-layout` | `cat-frontend/src/`, `cat-frontend/index.html`, `cat-miniprogram/src/` |
| `backend_db` | 后端与数据库活动（接口逻辑、查询性能、数据一致性与索引） | `gpt-6.2-astra` / `xhigh` | `inspect/backend-db` | `cat-backend/app/`, `cat-backend/alembic/` |
| `test_coverage` | 测试覆盖与边界用例（单测/集成测试与异常分支补全） | `gpt-6.2-astra` / `high` | `inspect/test-coverage` | `cat-backend/tests/`, `cat-frontend/src/__tests__/`, `cat-miniprogram/tests/` |
| `perf_a11y_eng` | 性能、无障碍与工程化（加载速度、可访问性、CI/脚本） | `gpt-6.2-astra` / `high` | `inspect/perf-a11y-eng` | `cat-frontend/`, `cat-miniprogram/`, `cat-backend/`, `scripts/`, `harness/`（仅当 `gh` 具备 `workflow` scope 时才放开 `.github/workflows/`） |

每次巡检均在 `artifacts/pr_workflow/worktrees/<run_id>/<role>` 的独立临时 `git worktree` 中执行，并在 `try/finally` 中自动清理，确保主工作区干净无污染；若角色未产生有效修改（`no_change`）或越权修改了范围外文件（`scope_violation`），编排器会中止提 PR。

---

## 3. R3 主代理分级审核与人工手动合并把关

由于本地执行身份 `shenghanghu` 同时是 PR 作者与审核触发方，GitHub API 不允许对自己提交的 PR 调用 `--approve` 或 `--request-changes`（`Can not approve your own pull request`）。因此主代理（`automation/pr_workflow/reviewer.py`）采用 **确定性前置门禁 + Antigravity 模型评审 + GitHub 三位一体状态同步** 的 Fail-Closed 机制：

1. **确定性前置门禁（Deterministic Pre-Gate，任意命中即硬拦截为 `BLOCKED`）**：
   - 密钥/凭据泄露检测（diff 新增行、PR 标题及正文）。
   - 高敏路径修改：`cat-backend/app/api/auth.py`、`cat-backend/app/api/admin.py`、`automation/pr_workflow/redact.py`、`cat-backend/app/config/`、`cat-backend/app/middleware/`、`cat-backend/alembic/versions/`、`.github/workflows/`、任意 `.env` / `.env.*`。
   - 变更爆炸半径超限：`changed_files > 4` 或 `changed_lines > 120`。
   - 高危代码模式：`DEBUG_AUTH_BYPASS`、`verify=False`、`shell=True`、`eval(`/`exec(`、CORS `allow_origins=["*"]`、SQL f-string 拼接、`dangerouslySetInnerHTML`、`os.system(`、`pickle.load`/`loads`、`chmod 777`、未指定 `SafeLoader` 的 `yaml.load(`。
   - PR 本地验证状态为 `FAILED`。

2. **Antigravity 主代理审核（`agy.EXE` + `gemini-4-neon-high`）**：
   - 将脱敏后的 PR 元信息、Pre-Gate 信号与 Unified Diff 提交给主代理，强制输出符合 `MAIN_REVIEW_SCHEMA` 的结构化 JSON。
   - 若 diff 超过内联命令长度阈值，自动写入临时 review bundle 并通过 `--add-dir` 与 `--sandbox` 传参。

3. **Fail-Closed 最终合议与 GitHub 状态同步**：
   - **仅当** `pre_gate.passed == True` **且** `verdict == "PASS"` **且** `risk_level == "low"` **且** `has_security_or_leak_risk == False` **且** `is_obvious_and_simple == True` 时，才判定为 **`PASS`**：
     - 添加标签 `auto-reviewed-pass`（并移除 `needs-human-approval`）
     - 发表带 `<!-- main-reviewer:PASS -->` 标记的评审评论，明确说明已禁用自动合并、需人工确认合并
     - 设置 Commit Status `main-reviewer/antigravity` 为 `success`
   - 其余一切情况（含安全风险、高敏路径、大范围改动、不确定性、CLI 调用失败或输出非法）全部判定为 **`BLOCKED`**：
     - 添加标签 `needs-human-approval`（并移除 `auto-reviewed-pass`）
     - 发表带 `<!-- main-reviewer:BLOCKED -->` 标记的拦截评论
     - 设置 Commit Status `main-reviewer/antigravity` 为 `failure`

4. **人工手动合并原则（NO-MERGE Invariant）**：
   - `automation/pr_workflow` 全包及 `github_ops.py` 严格禁止任何自动合并行为（不包含 `gh pr merge` 或 REST `/merge` 调用），无论 `PASS` 还是 `BLOCKED`，最终 Merge 按钮始终保留给人类用户手动操作。

---

## 4. R4 强制 CLI 与模型配置

`automation/pr_workflow/config.py` 与 `cli_adapters.py` 严格锁定以下 CLI 与模型配置：

- **巡检子角色（Inspector）**：
  - CLI：`codex`（强制解析 **`0.174.0` 及以上** 版本；优先检查 `CODEX_BIN`、PowerShell `(Get-AppxPackage OpenAI.Codex).InstallLocation\app\resources\codex.exe`、`~/.codex/config.toml` 中的 `CODEX_CLI_PATH`，拒绝旧版 PATH 上 `0.144.x` 的 `codex.exe`，避免 `gpt-6.2-astra` 报错及 `models_cache.json` 解析失败）。
  - 模型：`gpt-6.2-astra`
  - 思考强度：`high` 或 `xhigh`（通过 `-c model_reasoning_effort="high|xhigh"` 传递）
  - 非交互参数：`codex exec --ignore-user-config -m gpt-6.2-astra -c model_reasoning_effort="<effort>" -c approval_policy="never" [-c windows.sandbox="elevated"] -s <read-only|workspace-write> -C <worktree_dir> --ephemeral --output-schema <schema.json> --json -`（Prompt 通过 `stdin` 传入）。

- **主审核代理（Main Reviewer）**：
  - CLI：`antigravity` 对应无头命令行工具 **`agy.EXE`**（禁止调用 GUI 启动器 `antigravity-ide.cmd`；支持 `ANTIGRAVITY_BIN` 环境变量及默认安装路径 `D:\Tools\agy\bin\agy.EXE`）。
  - 模型：`gemini-4-neon-high`
  - 思考强度：`high`
  - 非交互参数：`agy.EXE --model gemini-4-neon-high --effort high --output-format json --json-schema <review_schema.json> --disable-slash-commands --mode plan --sandbox -p=<prompt_text>`（注意 `-p=` 必须使用等号连接，避免 `--model` 被误吞为 prompt；从 Python `subprocess.run` 直接调用并优先读取 `structured_output`，规避 PowerShell `2>&1` 下的 `NativeCommandError`）。

---

## 5. 敏感信息与密钥脱敏规则

`automation/pr_workflow/redact.py` 在落盘、终端打印、Prompt 组装、PR 标题/正文、Review 评论及报告生成前，均会执行自动脱敏（替换为 `[REDACTED:<RULE_NAME>]`）与扫描拦截：

- `PRIVATE_KEY`：`-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----`
- `GITHUB_TOKEN`：`gho_*`、`ghp_*`、`ghs_*`、`github_pat_*`
- `LLM_API_KEY`：`sk-[A-Za-z0-9_-]{16,}`
- `BEARER_TOKEN`：`Bearer <token>`
- `JWT_TOKEN`：`eyJ... . ... . ...` 三段式 JWT
- `SENSITIVE_ENV_ASSIGNMENT`：`JWT_SECRET`、`ADMIN_PASSWORD`、`DEMO_PASSWORD`、`AGENT_API_KEY`、`WECHAT_SECRET`、`DATABASE_URL`、`REDIS_URL`、`PASSWORD`、`SECRET`、`TOKEN`、`API_KEY` 的非空、非占位符、非代码表达式赋值

若巡检子代理在 diff 新增行中引入真实密钥模式，`inspector_runner.py` 会直接阻断提交与推送并标记 `blocked_secret_leak`；若在已有 PR 评审阶段发现敏感信息，Pre-Gate 会硬拦截为 `BLOCKED`。

---

## 6. 常用运行命令

可通过 PowerShell 封装脚本 `scripts/run_pr_workflow.ps1` 或直接通过 Python 模块 `python -m automation.pr_workflow` 运行：

```powershell
# 1. 查看环境、Git 同步状态、gh 权限与 CLI/模型就绪情况
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/run_pr_workflow.ps1 sync-check
# 或等价 Python 命令：
E:\Python\python.exe -m automation.pr_workflow sync-check --json

# 2. 查看全部 7 个巡检角色、模型、思考强度与允许路径范围
E:\Python\python.exe -m automation.pr_workflow list-roles

# 3. 只读预演单个角色（read-only 沙盒，不创建分支或 PR）
E:\Python\python.exe -m automation.pr_workflow inspect --roles code_quality --dry-run

# 4. 运行指定角色并在发现有效改进时创建 PR + 自动触发主代理分级审核（永不自动合并）
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/run_pr_workflow.ps1 inspect --roles code_quality perf_a11y_eng --create-pr --review

# 5. 对全部 7 个维度执行一轮完整巡检、提 PR 与主代理分级审核
E:\Python\python.exe -m automation.pr_workflow inspect --roles all --create-pr --review

# 6. 对指定已有 PR 单独执行主代理审核（支持 --dry-run 预演）
E:\Python\python.exe -m automation.pr_workflow review --pr 12 --dry-run
E:\Python\python.exe -m automation.pr_workflow review --pr 12
```

测试验证命令：

```powershell
E:\Python\python.exe -m pytest automation/pr_workflow/tests -q
E:\Python\python.exe -m unittest automation/pr_workflow/tests/test_e2e_harness.py
```

---

## 7. 可选：安装 GitHub Actions PR 门禁工作流

仓库内置了可复用的 GitHub Actions 门禁模板：`automation/pr_workflow/templates/pr-main-reviewer-gate.yml`。

该工作流监听 `pull_request`（`opened`、`synchronize`、`reopened`、`labeled`、`unlabeled`），按以下 fail-closed 规则校验 PR 状态，且**不包含任何自动合并步骤**：
- 存在 `needs-human-approval` 标签：直接失败阻断，等待人工审批；
- 存在 `auto-reviewed-pass` 且不存在 `needs-human-approval`：门禁通过，提示需人工手动合并；
- 两者皆缺失（新创建 PR 尚未完成主代理审核）：默认 fail-closed 等待 `gemini-4-neon-high` 主代理完成评测。

由于当前本地 `gh` CLI 默认 OAuth token 缺少 `workflow` scope，直接推送 `.github/workflows/` 变更会被 GitHub 拒绝；因此默认将模板保存在 `automation/pr_workflow/templates/pr-main-reviewer-gate.yml`。如需在远程仓库启用该 Actions 门禁，请按以下步骤手动安装：

```powershell
# 1. 为 gh 补充 workflow OAuth 权限
gh auth refresh -s workflow

# 2. 复制模板到 .github/workflows/
Copy-Item automation/pr_workflow/templates/pr-main-reviewer-gate.yml .github/workflows/pr-main-reviewer-gate.yml

# 3. 提交并推送至仓库
git add .github/workflows/pr-main-reviewer-gate.yml
git commit -m "ci: add Main Reviewer PR gate workflow"
git push
```
