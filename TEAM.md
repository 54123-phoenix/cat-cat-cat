# 团队与协作流程

**队伍名称**：`Team echomind`（复旦大学未来智造智能体大赛）  
**团队成员**：韩奥博 · 胡圣航 · 张语菲 · 史沐凡 · 李柏慷

---

## 自动化验证（GitHub Actions 7 项 CI 门禁）

每次推送 `main` 或发起 Pull Request 后自动运行 7 个独立门禁：

- `build-web`：资产完整性检查 + TypeScript + 182 项 Vitest + ESLint + Vite 构建
- `build-miniprogram`：资源校验 + TypeScript + 14 项单元测试 + Taro 微信小程序编译
- `check-backend`：Python 语法编译 + 473+ 项 pytest 回归与参考库流程验证
- `browser-smoke`：Playwright 真实浏览器端到端冒烟与参考库交互验收
- `redis-runtime`：原生 Redis + 4 进程独立 API SSE 跨进程广播验收
- `docker-runtime`：Docker API / Nginx 镜像构建与新卷恢复验收
- `inference-runtime`：完整 CPU 视觉推理镜像与真实模型权重恢复验收

---

## 本地协作与实时预览

### 1. 克隆与安装

```bash
git clone https://github.com/54123-phoenix/cat-cat-cat.git
cd cat-cat-cat
git lfs pull

# 后端（Python 3.11）
cd cat-backend && python -m venv .venv && python -m pip install -r requirements-dev.txt

# Web 前端（Node.js 24）
cd ../cat-frontend && npm ci

# 微信小程序（Taro 4）
cd ../cat-miniprogram && npm ci
```

### 2. 微信小程序真机预览

```bash
cd cat-miniprogram
npm run dev:weapp
```

使用微信开发者工具导入 `cat-miniprogram/dist/weapp`，点击顶部「预览」即可扫码体验。

### 3. Docker Compose 联调

```bash
cp .env.example .env
docker compose up -d --build
# Web: http://localhost   API Docs: http://localhost:8000/docs
```

更多分支与 PR 协作约定见 [docs/PR_WORKFLOW.md](docs/PR_WORKFLOW.md)。
