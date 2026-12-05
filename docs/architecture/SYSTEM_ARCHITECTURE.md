# NovelScope 系统架构

NovelScope 当前由 React/Vite 前端、FastAPI 后端、分析模块、导入模块和 SQLite 业务数据库构成。正式启动入口是 `uvicorn webapp.app:app`；Windows 一键开发启动由根目录 `start.bat` 调用。

```text
frontend/             React + TypeScript + Vite
webapp/app.py         FastAPI 应用、生命周期与遗留路由注册
webapp/api/           按业务域拆分的 FastAPI Router
webapp/               后端业务、分类数据与工作流
analysis/             描述统计、推荐、分类及标签算法
ingestion/            数据源适配、规范化和导入服务
database/             SQLite/MySQL 历史 schema 与 migration 文件
phase13_workspace/    运行时统一分类映射 JSON
scripts/              启动、验证及受控维护脚本
tests/                全局测试；analysis/tests/ 为专项测试
```

前端通过 Vite `/api` 代理访问 FastAPI。主要只读分析逻辑集中于 `analysis/`，HTTP 路由负责参数解析和响应组装。详细说明见[前端架构](FRONTEND_ARCHITECTURE.md)和[SQLite 数据库说明](DATABASE.md)。

`database/` 中的早期 MySQL schema、采集和管理工作流文档属于历史资产；当前应用代码使用 SQLite，不能把历史 MySQL 文档当作当前部署步骤。
