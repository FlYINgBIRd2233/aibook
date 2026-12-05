# NovelScope 系统架构

NovelScope 当前由 React/Vite 前端、FastAPI 后端、分析模块、导入模块和 SQLite 业务数据库构成。正式启动入口是 `uvicorn webapp.app:app`；Python 通过 `backend/` 作为模块搜索根目录加载后端包，Windows 一键开发启动由根目录 `start.bat` 调用。

```text
frontend/             React + TypeScript + Vite
backend/webapp/app.py FastAPI 应用、生命周期与遗留路由注册
backend/webapp/api/   按业务域拆分的 FastAPI Router
backend/analysis/     描述统计、推荐、分类及标签算法
backend/ingestion/    数据源适配、规范化和导入服务
backend/database/     SQLite/MySQL 历史 schema 与 migration 文件
backend/resources/classification/ 分类字典与统一映射 JSON
scripts/              启动、验证及受控维护脚本
tests/                跨模块与 API 测试、隔离夹具
backend/analysis/tests/ 分析域专项测试
scripts/tests/        工程路径工具测试
frontend/tests/       前端单元测试
```

前端通过 Vite `/api` 代理访问 FastAPI。主要只读分析逻辑集中于 `backend/analysis/`，HTTP 路由负责参数解析和响应组装。pytest 从根目录 `pytest.ini` 读取目录和标记配置，默认排除 `local_snapshot`、`local_mapping`、`e2e`、`mysql_integration` 和 `external_data` 测试。运行时分类资源文件为 `backend/resources/classification/classification_dictionary.json` 与 `backend/resources/classification/unified_subcategory_mapping_all_channels_v1.json`。详细说明见[前端架构](FRONTEND_ARCHITECTURE.md)、[测试说明](../development/TESTING.md)和[SQLite 数据库说明](DATABASE.md)。

`backend/database/` 中的早期 MySQL schema、采集和管理工作流文档属于历史资产；当前应用代码使用 SQLite，不能把历史 MySQL 文档当作当前部署步骤。
