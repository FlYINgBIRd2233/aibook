# NovelScope scripts

本目录存放启动、验证、数据库维护、数据处理和分类辅助脚本。运行前检查脚本说明和目标数据库；迁移、修复、回填及导入工具不得直接指向正式数据库。

## 目录

| 目录 | 用途 | 风险 |
|---|---|---|
| `startup/` | Windows 启动与停止 FastAPI/Vite；正式 API 入口仍为 `uvicorn webapp.app:app` | 启动后端会连接配置的 SQLite；停止器只停止本启动器登记的服务 |
| `validation/` | 隔离验证服务、API/迁移验收检查 | 各脚本读取的测试数据库和阶段性本地审核输入需按脚本参数确认；不保证全部无写入 |
| `database/migration/` | SQLite schema migration/rollback 工具 | **会修改数据库结构**；仅限经审批的隔离副本/部署流程 |
| `database/backup/` | SQLite 在线备份及校验 | 读取数据库并写入备份和 manifest；默认位置可能与数据目录相关 |
| `database/repair/` | 数据修复、分类回填、统一分类重算 | 可能写入数据库或生成副本；只在显式隔离环境运行 |
| `database/inspection/` | 数据审计、dry-run 与 migration preflight | 以只读为主但会生成报告；不得假设所有历史脚本零副作用。部分历史审计依赖未随仓库发布的本地输入，未确认输入来源前不要运行 |
| `data/import/` | 历史隔离导入工具 | 可能写 SQLite；只允许隔离数据库 |
| `data/backfill/` | 历史阶段批量补充工具 | 可能写数据库及输出文件；禁止对正式库直接运行 |
| `data/processing/` | 历史样本映射、阶段数据处理、统计和摘要 | 可能生成/覆盖阶段性本地审核输出；依赖历史输入文件 |
| `classification/taxonomy/` | 内容特征识别、词库辅助与试验 | 可能调用 AI、读取 SQLite 或生成候选文件；先检查 provider、DB 和输出路径 |
| `classification/quality_check/` | 分类与审阅包构建/校验 | 构建脚本可能输出文件，部分脚本读取正式数据库（只读连接） |
| `development/diagnostics/` | 项目诊断和分析规划工具 | 有脚本会读取配置的 SQLite 并生成报告；部分历史规划工具依赖未发布的本地输入，须先核实来源和目标路径 |
| `_common/` | 脚本公共路径工具 | 不连接数据库、不产生项目输出 |

## 项目路径

Python 脚本通过 `scripts._common.project_paths.PROJECT_ROOT` 定位仓库根目录，依据 `backend/webapp/app.py` 和 `frontend/package.json` 标记查找，不依赖当前工作目录或脚本深度；该工具也将 `backend/` 加入模块搜索路径。数据库路径仍由应用现有 `NOVELSCOPE_CLASSIFICATION_DB` 配置决定；报告输出仍遵守 `reports_config.py` 与 `NOVELSCOPE_REPORT_DIR`。

## 常用操作

- 日常本地启动：从仓库根目录运行 `start.bat`；停止使用 `stop.bat`。
- Python 路径工具测试：在仓库根目录执行 `python -m unittest scripts.tests.test_project_paths`。
- 对脚本做静态语法检查：从仓库根执行 `python -m compileall -q scripts`。这不会执行脚本顶层逻辑。
- 不要随意运行数据库维护脚本。先阅读目标脚本的参数、默认数据库、输入文件、写入语句和备份/回滚说明，再使用隔离副本。

## 重要限制

- `database/migration/`、`database/repair/`、`data/backfill/` 中的历史工具不是日常启动步骤。
- 一些历史脚本依赖未随仓库发布的本地审核输出、报告目录或外部数据；缺少输入时不应临时指向正式数据。
- 部分本地分析脚本依赖私有数据源。此类输入不会随仓库发布；未确认来源、授权和隔离目标前，不要运行或公开依赖这些输入的脚本。
- ingestion CLI 的平台采集和候选抓取命令依赖可选的外部适配器。运行这些命令前，通过 `--adapter-dir <目录>` 指定适配器文件目录，或设置 `NOVELSCOPE_INGESTION_ADAPTER_DIR`；目录应由使用者在本机单独提供，并按命令包含 `fanqie.py`、`qidian.py`、`qimao.py` 或 `jinjiangyue.py`，不随项目仓库分发。未配置或缺少对应文件时 CLI 会明确报错。单纯导入已有 CSV/JSON 的命令不需要该适配器目录。
- 脚本不会由 FastAPI 自动加载。正式后端仍使用 `uvicorn webapp.app:app`。
