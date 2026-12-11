<div align="center">

<img src="cat-frontend/public/brand/mascot-768.webp" alt="复旦校园猫数字档案吉祥物" width="120" />

# 复旦校园猫猫数字档案与社区

**Team echomind（复旦大学 5 人团队）· 未来智造智能体大赛决赛作品**  
韩奥博 · 胡圣航 · 张语菲 · 史沐凡 · 李柏慷

[![CI 7/7](https://img.shields.io/badge/GitHub%20Actions-7%2F7%20CI-0E419C)](https://github.com/54123-phoenix/cat-cat-cat/actions)
[![React](https://img.shields.io/badge/React-18-61DAFB?logo=react)](https://react.dev)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.104-009688?logo=fastapi)](https://fastapi.tiangolo.com)
[![Taro](https://img.shields.io/badge/Taro-4%20WeApp-1677FF)](https://taro.zone)
[![Vision](https://img.shields.io/badge/Vision-YOLOv8m%20%2B%20DINOv3%20%2B%20FAISS-0E419C)](#开放集视觉引擎与冻结实验证据)

融合 **开放集视觉识猫**、**可溯源多工具猫情报 Agent** 与 **人类在环审核治理** 的校园猫数字基础设施（Web 21 页 · 微信小程序 17 页 · FastAPI 27 数据模型）。

</div>

---

## 核心亮点

- **开放集四态视觉识猫（认得准，也不胡猜）**：`YOLOv8m` 检测裁剪 → `letterbox224` 保比例均值填充 → `DINOv3` 特征 → `FAISS` 向量检索，显式区分 `confirmed`、`uncertain`、`unknown`、`unavailable` 四态；通过张量反归一化诊断定位旧 `center224` 切头缺陷，在公开独立留出集上达到 **86.11% 已知确认（Top-1 100%）** 与 **1.67% 未知误认（狗负例 0/20）**。
- **可溯源多工具猫情报 Agent（绝不编造点位）**：内置 `热点统计`、`猫档案检索`、`附近观测`、`寻猫路线` 4 类确定性只读工具，**只读猫协已审核观测库**并强制回显最近观测时间（`observed_at`）；外部 LLM 不可用时自动无缝回退本地确定性引擎（实测 **16 ms** 响应）。
- **人类在环治理闭环（彻底阻断脏数据污染）**：识猫永不自动写库 → 前端双图显式人工核对 → 携 `UUID` 幂等键提交 → 猫协待审隔离队列 → FAISS 参考库版本化原子发布与一键回滚。
- **双端完整产品体验**：**Web 21 页 + 微信小程序 17 页**，支持复旦蓝 `#0E419C` 主视觉与深浅双主题、`⌘K` 全局命令面板、高德校园热力地图（含无 Key 离线降级视图）、寻猫路线、免登录公开猫主页、偶遇纪念卡、每日猫缘扭蛋、勋章护照与个人周报/年报。
- **工程验收与性能打磨**：GitHub Actions **7/7 CI 门禁全绿**，覆盖 **473+ 后端测试**、**182 Web Vitest**、**14 小程序测试**与 **27 个 Playwright 浏览器/重连/参考库场景**；按需拆包与懒加载使 Web 首包体积骤降 **-48.3%**（`509.79 kB → 263.55 kB`，0 Chunk 告警）。

---

## 决赛 Demo 与多图档案（2026-12-11）

**75 秒实机演示**：从北区橘白「饺子」的跨视角识别，走到猫猫护照、校园点位热度视图、猫情报与社区。

[观看 / 下载两版 1080p 视频](https://github.com/54123-phoenix/cat-cat-cat/releases/tag/v2026.12.13-finals-demo) · [完整静态展示页](showcase/index.html) · [分镜与复现说明](docs/DEMO_SCRIPT.md)

- **多角度照片墙**：饺子（id=46）保留 7 张同猫照片，卡卡（id=12）保留 6 张；新增素材来自本地校园实拍源图，校正方向后以长边 1600px 用于页面展示。
- **跨视角核对**：`1ebd1de9_148826_6.jpg` 与 `4581d96c_108968_0.jpg` 留在参考库之外，真实 YOLOv8m + DINOv3 本地引擎均返回 `confirmed`、命中饺子，再由用户双图核对并提交。
- **照护与共同记忆**：段誉（金橘学长）与饺子的健康记录、跨时段偶遇和社区互动一并补充；Agent 读取已审核演示观测并显示观测时间。

![饺子的七图照片墙与猫猫护照](showcase/cat-detail-gallery.png)

| 多图社区 | 猫情报 Agent 的观测依据 |
|---|---|
| ![北区饺子的多图社区帖](showcase/community-multi.png) | ![带观测时间的猫情报实机回复](showcase/intel-finals.png) |

截图来自 Playwright 对真实前端和本地后端的录制，未替换识别响应。照护、偶遇与社区种子记录用于演示流程；本次少量留出图识别结果不代表校内总体准确率。视频存放于 Release，数据库、批量原图、参考向量和本地配置不进入 Git。素材范围见 [showcase/README.md](showcase/README.md)，数据构建入口为 [scripts/prepare_demo_db.py](scripts/prepare_demo_db.py)。

---

## 开放集视觉引擎与冻结实验证据

### 1. 输入张量诊断（根因定位）

通过反归一化检查 35 组真实 `224×224` 模型输入，确认旧 `center224` 对竖长猫图中心裁剪会截掉头脸（例如 `0404-1` 仅保留 **32.29%** 面积、`0404-2` **40.58%**、`0502-3` **44.04%**），同时排除 EXIF 方向标签假说（35/35 无 EXIF Orientation），由此引入长边缩放至 224 + ImageNet 均值 `RGB(124,116,104)` 填充的 `letterbox224` 选项，并在参考库清单中强绑定预处理版本以防新旧向量混用。

### 2. 四组受控开发消融（固定 `0.65 / 0.49 / 分差 0.15`，同批 116 查询）

| 预处理与参考图组合 | 已知正确确认 | 未知猫误确认 | 狗负例误确认 |
|---|---:|---:|---:|
| `center224` + 2 图参考（基线） | 33 / 36 | 3 / 60 | 0 / 20 |
| `center224` + 4 图参考（单增参考） | 34 / 36 | 4 / 60 | 0 / 20 |
| `letterbox224` + 2 图参考（单改几何） | 32 / 36 | 3 / 60 | 0 / 20 |
| **`letterbox224` + 4 图参考（协同最优）** | **34 / 36** | **2 / 60** | **0 / 20** |

### 3. 新身份冻结独立留出盲测（`Cat Individual Images v1` CC BY 4.0 + `AFHQ` CC BY-NC 4.0）

共 328 张去重唯一图片（24 身份 / 96 参考 / 校准与留出各 116 查询），先提交冻结策略（`0.70 / 0.49 / 分差 0`，提交 `eefed5e` / `e354592`）再单次执行留出：

| 评测指标 | 独立留出结果 | 预设目标 | 统计区间 / 备注 |
|---|---:|---|---|
| 已知猫正确确认 | **31 / 36（86.11%）** | ≥ 80%（通过） | Wilson 95% CI：`71.34%–93.92%`；Top-1 **36/36（100%）** |
| 已知猫错误确认 | **0 / 36** | ≤ 5%（通过） | 零已知误认 |
| 未知猫误确认 | **1 / 60（1.67%）** | ≤ 5%（通过） | Wilson 95% CI：`0.29%–8.86%`（退回旧阈值 `0.57` 将升至 `31/60`） |
| 狗图误确认 | **0 / 20（0.00%）** | ≤ 5%（通过） | 上界约 `16.11%` |
| 不可用 / 已确认精度 | `0 / 116` · **96.88%**（31/32） | 不可用 = 0 | CPU 串行热态中位 **1.500s**（p95 `1.685s`，2 CPU / 8 GiB） |

> **诚实口径声明**：以上 `86.11% / 1.67%` 仅代表公开小样本独立留出集通过预设经验门槛，**不等于复旦校内实景准确率**；相似度分数不是经过校准的概率。当前生产默认仍保守保持 `center224`，待联合复旦猫协完成跨时段校内真实标注验收后再统一切换并重建参考库。完整实验记录见 [REFERENCE_COVERAGE_20261101.md](docs/validation/REFERENCE_COVERAGE_20261101.md) 与 [CAMPUS_DATA_PREPARATION.md](docs/CAMPUS_DATA_PREPARATION.md)。

---

## 工程质量与近期里程碑

| 维度 | 最新状态（`2026-12`） | 关键实证 |
|---|---|---|
| **远端 CI 门禁** | **7 / 7 全绿** | `build-web`、`build-miniprogram`、`check-backend`、`browser-smoke`、`redis-runtime`、`docker-runtime`、`inference-runtime` |
| **自动化测试** | **669+ 项测试** | 后端 `473+` pytest · Web `182` Vitest（25 文件全过）· 小程序 `14` 测试 · `27` Playwright 浏览器/重连/参考库场景 |
| **前端性能与无障碍** | **首包瘦身 -48.3%** | `ShareSheet` 动态按需加载导出库 + `CelebrationOverlay` 懒加载（`509.79 → 263.55 kB`，Gzip `149.88 → 84.77 kB`）；WCAG 对比度与 44px 触控靶面修复 |
| **后端与网关加固** | **有界安全防护** | 上传严格 `≤10MB` 流式有界读取；全列表分页参数上下界校验（`ge=0, 1..200`）；Nginx 显式 `client_max_body_size 12m` 与 `proxy_read_timeout 90s` |
| **多进程与灾备** | **隔离验收通过** | Redis 4-Worker SSE 跨进程广播 + 断线自动重连；四类资产离线打包与全新隔离目录恢复（[BACKUP_RECOVERY.md](docs/BACKUP_RECOVERY.md)） |

---

## 技术栈

| 层级 | 主要技术 |
|---|---|
| **Web 前端** | React 18、TypeScript、Vite 5、React Router 6、Tailwind CSS、TanStack Query、Lucide（21 页面 + `⌘K` 命令面板） |
| **微信小程序** | Taro 4、React、TypeScript、SCSS（17 页面、5 Tab） |
| **后端与数据** | Python 3.11、FastAPI、Pydantic、SQLAlchemy（27 模型）、Alembic（`k20261108`）、SQLite |
| **实时事件与缓存** | Redis Pub/Sub、统一 SSE 事件流、有界内存 TTL 回退 |
| **视觉与智能体** | PyTorch、YOLOv8m、DINOv3、FAISS、4 类确定性猫情报工具 + 本地离线回退引擎 |
| **测试与部署** | pytest、Vitest、Testing Library、Playwright、GitHub Actions、Gunicorn / Uvicorn、Nginx、Docker Compose |

---

## 快速启动

### 1. 本地开发（Python 3.11、Node.js 24、Git LFS）

> 模型不是启动档案、社区与管理功能的前提；缺少模型时识别返回 `unavailable`，猫情报自动使用本地引擎。

```bash
git clone https://github.com/54123-phoenix/cat-cat-cat.git
cd cat-cat-cat
git lfs pull

cd cat-backend
python -m venv .venv
# macOS / Linux: source .venv/bin/activate
# Windows PowerShell: .\.venv\Scripts\Activate.ps1

python -m pip install -r requirements-dev.txt
cp ../.env.example .env
# 至少在 .env 中设置 JWT_SECRET、ADMIN_PASSWORD（单进程开发留空 REDIS_URL，无外部 LLM 设 AGENT_ENABLED=0）

python -m alembic upgrade head
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

在另一个终端启动 Web：

```bash
cd cat-frontend
cp .env.example .env.local
npm ci
npm run dev
```

- Web：[http://localhost:5173](http://localhost:5173)
- API 文档：[http://localhost:8000/docs](http://localhost:8000/docs)

### 2. 启用视觉识别与托管参考库

```bash
cd cat-backend
python -m pip install -r requirements-torch.txt huggingface-hub
python scripts/download_model.py
```

在后端 `.env` 中设置 `REFERENCE_STORE` 为独立目录的**绝对路径**，启动构建 worker 并在管理端发起重建（或命令行入队）：

```bash
python scripts/reference_jobs.py worker --wait-schema 60
# 另一终端：
python scripts/reference_jobs.py enqueue
python scripts/reference_jobs.py status
```

详细操作与版本兼容性规则见 [REFERENCE_LIBRARY.md](docs/REFERENCE_LIBRARY.md)。

### 3. Docker Compose 一键部署

```bash
cp .env.example .env
# 设置 JWT_SECRET、ADMIN_PASSWORD；按需挂载模型与参考库目录
docker compose up -d --build
```

默认拉起 `frontend`（Nginx）、`backend`（4 Gunicorn Workers）、`reference-worker` 与 `redis`。宿主机持久化目录映射：`cat-backend/data/cat_community.db`、`cat-backend/uploads/`、`cat-backend/models/`、`cat-backend/reference-store/`。详见 [DEPLOY.md](DEPLOY.md)。

---

## 复验与测试命令

```bash
# 资产完整性校验 + 后端全量回归 + 真实浏览器验收
python scripts/check_assets.py cat-frontend/public cat-miniprogram/src/assets showcase
python -m pytest cat-backend/tests -q
python scripts/verify_browser.py
python scripts/verify_reference_browser.py

# Web（cat-frontend/）
npm ci && npm run typecheck && npm test && npm run lint && npm run build

# 微信小程序（cat-miniprogram/）
npm ci && npm run typecheck && npm test && npm run build:weapp
```

专项复验脚本（Redis 多进程 / Docker 完整推理 / 断线重连 / SQLite 隔离恢复）：`scripts/verify_redis_runtime.py`、`scripts/verify_docker_runtime.py`、`scripts/verify_reconnect_browser.py`、`scripts/verify_sqlite_recovery.py`。

---

## 项目结构

```text
cat-backend/
  app/api/                 # 认证、猫档案、识别、偶遇审核、猫情报与 SSE 接口
  app/agents/              # 猫情报 4 工具链与本地离线兜底引擎
  app/services/            # YOLO/DINOv3/FAISS 视觉管线、参考库原子生命周期
  app/models.py            # 27 个 SQLAlchemy 数据模型
  alembic/                 # 数据库显式迁移（head: k20261108）
  scripts/                 # 参考库构建、任务 worker、识别消融与校内准备工具
  tests/                   # 473+ 单元、API、迁移与并发回归测试
cat-frontend/src/          # React 18 + TS Web 应用（21 页、⌘K 命令面板、182 Vitest）
cat-miniprogram/           # Taro 4 微信小程序（17 页、5 Tab、14 单元测试）
scripts/                   # 资源校验、浏览器/Redis/Docker/恢复自动化验收脚本
docs/validation/           # 全套实验冻结协议、哈希证据与阶段验收记录
showcase/                  # 最新复旦蓝实机界面预览与资源说明
```

---

## 关键接口速览

| 模块 | 核心接口 |
|---|---|
| 认证 | `POST /api/auth/register`、`POST /api/auth/login`、`POST /api/admin/login` |
| 猫档案 | `GET /api/cats`、`POST /api/cats`、`POST /api/cats/{id}/images` |
| 识别与偶遇 | `POST /api/recognize`、`POST /api/sightings`、`GET /api/sightings` |
| 猫协审核 | `POST /api/admin/sightings/{id}/review`、`POST /api/discoveries/{id}/review` |
| 参考库管理 | `GET /api/admin/reference/status`、`GET/POST /api/admin/reference/jobs` |
| 猫情报 Agent | `POST /api/agents/cat-intel/messages` |
| 社区与实时流 | `GET/POST /api/posts`、`GET /api/events/stream`、`GET /api/system/health` |

---

## 后续演进与开放边界

1. **校内实标验收与阈值切换**：联合复旦猫协采集跨时段、多光照、带人工核对的校园真实标注集，按场次隔离验收后将 `letterbox224` 切换为业务默认。
2. **校园伴学智能体拓展**：接入复旦课表与校园时空上下文，拓展课间寻猫路线与校园生活问答能力（见 [tasks/agent_student_schedule_task.md](tasks/agent_student_schedule_task.md)）。
3. **微信小程序正式发布与轻量化**：完成正式 AppID、HTTPS 合法域名及真机地图定位验收，探索视觉模型蒸馏与量化以进一步降低推理延迟。
4. **数据与素材范围**：仓库保留经确认用于决赛展示的实机截图，不分发校园照片原图库、运行数据库或参考向量；公开实验严格遵循 `Cat Individual Images v1 (CC BY 4.0)` 与 `AFHQ (CC BY-NC 4.0)` 协议。

---

## 详细文档与历史验证索引

| 文档 | 说明 |
|---|---|
| [REFERENCE_COVERAGE_20261101.md](docs/validation/REFERENCE_COVERAGE_20261101.md) | 输入诊断、四组消融、冻结留出盲测与 Wilson 95% 区间完整报告 |
| [CAMPUS_DATA_PREPARATION.md](docs/CAMPUS_DATA_PREPARATION.md) | 校内照片盘点、去重与验收准入工具链说明 |
| [REFERENCE_LIBRARY.md](docs/REFERENCE_LIBRARY.md) | 托管参考库生命周期、预处理版本校验与回滚指南 |
| [BACKUP_RECOVERY.md](docs/BACKUP_RECOVERY.md) | 四类资产离线打包、哈希校验与全新隔离恢复手册 |
| [KNOWN_ISSUES.md](docs/KNOWN_ISSUES.md) / [RELEASE_CHECKLIST.md](docs/RELEASE_CHECKLIST.md) | 已知问题台账与发布前核对清单 |
| [DOCKER_ACCEPTANCE_20261101.md](docs/validation/DOCKER_ACCEPTANCE_20261101.md) / [INFERENCE_20261101.md](docs/validation/INFERENCE_20261101.md) | 容器多 Worker、完整 CPU 推理与新卷恢复验收记录 |
| [RECONNECT_20261101.md](docs/validation/RECONNECT_20261101.md) / [SSE_KEEPALIVE_20261101.md](docs/validation/SSE_KEEPALIVE_20261101.md) | 真实浏览器断线恢复与 Redis 多进程 SSE 广播验收 |
| [TEAM.md](TEAM.md) / [DEPLOY.md](DEPLOY.md) | 团队协作指南与部署运维说明 |
