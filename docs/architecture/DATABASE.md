# 数据库结构与运行方式

## 当前应用

NovelScope FastAPI 当前主要业务数据存于 SQLite，默认路径为 `data/classification.sqlite3`，可通过 `NOVELSCOPE_CLASSIFICATION_DB` 覆盖。正式数据库与本地导入作品数据不随代码仓库分发。测试应使用隔离数据库；`tests/conftest.py` 默认创建临时空 SQLite 文件，不会读取、连接或复制默认应用数据库。显式配置的外部测试快照会先复制到临时目录，详见[测试说明](../development/TESTING.md)。

分类映射配置与分类字典位于 `backend/resources/classification/`，是运行时资源而非用户作品数据，部署时需保留这两个 JSON 文件。

## Schema 与迁移

`backend/database/` 当前保留早期 MySQL schema/seed/workflow 和多版本迁移文件，部分迁移对应已完成的历史任务。不要仅凭文件名对当前 SQLite 执行这些 SQL。应用 SQLite 初始化逻辑位于 `backend/webapp/classification_data.py` 等模块；数据库结构调整必须先确认当前数据库类型、脚本目标和隔离验证流程。

## 安全要求

- 不提交 SQLite 数据库、WAL/SHM sidecar、导入文件或真实作品数据。
- 不在开发验证中把 `NOVELSCOPE_CLASSIFICATION_DB` 指向正式数据库。
- 对可能写数据库的 GET、启动期初始化和维护脚本进行只读/隔离审查。
- MySQL 采集工作流的旧说明已归档至 `docs/archive/`，不代表当前 FastAPI 应用的安装流程。
