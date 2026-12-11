# 界面截图来源说明

当前展示截图更新于 **2026-12**，基于主干提交 `be7657f`（复旦蓝 `#0E419C` 主视觉与性能优化版），使用本机无头 Chromium 访问真实运行的 Vite + FastAPI + 隔离演示 SQLite 服务生成，未替换或伪造后端响应：

- `login.png`：`/login` 桌面端双栏品牌登录页（含自绘吉祥物）
- `scan.png`：`/scan` 拍照识猫入口（展示本地视觉引擎状态、三步引导与 10 MB 上传限制）
- `intel.png` / `intel-dark.png`：`/intel` 猫情报 Agent 亮色与暗色实机问答页（展示已核查社区观测、最近观测时间与 `16ms` 本地引擎回退）
- `routes.png`：`/routes` 校园寻猫路线推荐页
- `badges.png`：`/badges` 勋章护照与进度展示页

说明：
1. 为严守图片版权合规，公开展示截图均仅截取自研界面与自绘吉祥物，不向公开 Git 仓库分发第三方未授权校园猫原图。
2. `showcase/img/` 与 `showcase/avatars/` 保留为隔离容器与推理验收脚本（`scripts/verify_docker_runtime.py`）的既有测试夹具。
3. 小程序 Tab 图标来自 Lucide，对应许可保存在 `cat-miniprogram/src/assets/LICENSE-lucide`。
