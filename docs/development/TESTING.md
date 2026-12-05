# 测试体系与安全运行

## 目录与类型

- `tests/`：跨模块集成与 API 测试；保留在根目录，因为 `tests/conftest.py` 负责隔离数据库夹具和保护性 `collect_ignore`，部分测试也依赖仓库根资源及相对路径。迁入 `backend/tests/` 前需要先拆分这些依赖。
- `backend/analysis/tests/`：分析业务域的单元测试，随分析包归置。
- `scripts/tests/`：脚本公共路径工具单元测试；保留原位。
- `tests/fixtures/`：可公开的合成测试数据。
- 前端通过 `npm run test` 使用 Node 内置测试运行器和 Vite SSR，覆盖纯格式化/筛选逻辑及共享空状态渲染；目前还没有真实 DOM 交互测试。

pytest 收集目录和标记由根目录 `pytest.ini` 配置。未移动的历史测试由根目录 `conftest.py` 按目录、文件名和 HTTP 测试客户端标记为 `unit`、`integration`、`api` 或 `e2e`。需要数据库快照、运行时分类映射和专用 MySQL 的测试分别标记为 `local_snapshot`、`local_mapping`、`mysql_integration`。

当前分区已分别对应跨模块/API、analysis 域内、工程脚本和前端测试职责；根 `tests/` 暂不整体迁移，避免改变夹具作用范围和历史资源定位。

Python 支持版本为 3.13.13（根目录 `.python-version`）。`requirements.txt` 管理应用运行依赖，`requirements-dev.txt` 在其基础上增加 pytest 和 FastAPI `TestClient` 所需的 httpx。

首次准备测试环境：

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

## 默认运行

从仓库根目录运行：

```powershell
$env:PYTHONPATH = "$(Resolve-Path .\backend);$(Resolve-Path .)"
python -m pytest
```

默认测试集不运行 `local_snapshot`、`local_mapping`、`e2e`、`mysql_integration` 和外部数据测试。若想分别筛选：

```powershell
python -m pytest -m "unit and not local_snapshot and not local_mapping and not e2e and not mysql_integration and not external_data"
python -m pytest -m "integration and not local_snapshot and not local_mapping and not e2e and not mysql_integration and not external_data"
python -m pytest -m "api and not local_snapshot and not local_mapping and not e2e and not mysql_integration and not external_data"
```

浏览器端到端测试需额外安装并配置 Playwright 浏览器，且默认测试集排除 `e2e`。历史快照测试需要显式提供外部、可丢弃的测试快照；`local_mapping` 测试读取项目运行所需的分类映射资源，默认测试集同样排除该标记。

## SQLite 隔离

`tests/conftest.py` 默认只创建临时空 SQLite 文件，并将已导入模块中的应用 `DB_PATH` 别名改指向该文件；它不会连接或复制默认应用数据库。自定义 pytest 标记过滤时请明确排除快照、映射、E2E、MySQL 和外部数据标记。

需要快照结构的标记测试只能通过项目目录外的测试数据库副本运行。设置 `NOVELSCOPE_TEST_DB_SNAPSHOT` 指向外部测试快照；夹具会将它只读复制到本次会话的临时目录，测试写入仅落在临时副本。快照必须位于仓库目录之外，不能使用正式数据库。

```powershell
$env:NOVELSCOPE_TEST_DB_SNAPSHOT = (Join-Path $env:TEMP 'novelscope-synthetic-test.sqlite3')
python -m pytest -m local_snapshot
Remove-Item Env:NOVELSCOPE_TEST_DB_SNAPSHOT
```

需要验证分类映射行为时，可单独运行 `local_mapping` 标记的测试；该组测试会读取版本化运行资源，不连接正式数据库。

`tests/test_task6_migration_rehearsal.py` 还需要通过 `NOVELSCOPE_TEST_PRE_STANDARD_SNAPSHOT` 和 `NOVELSCOPE_TEST_RETAINED_STANDARD_SNAPSHOT` 指定两份仓库外的隔离快照；标准特征离线快照用例另需 `NOVELSCOPE_TEST_STANDARD_FEATURE_SNAPSHOT`。这些路径都必须位于仓库外，不能指向正式数据库或真实作品数据库文件。

跨排名 MySQL 事务测试默认不运行。只有专门配置了 `_test` 或 `_tests` 结尾的隔离数据库及其连接参数后才可手动执行；测试不会加载本地凭据文件。

## 数据与历史用例

- `tests/fixtures/author_tag_detection_synthetic_cases.json` 使用合成文本；测试不依赖真实作品简介。
- 依赖未发布的私有数据源或外部采集实现的历史测试不属于默认测试集；其中少数直接测试外部适配器内部行为的用例由 `tests/conftest.py` 的 `collect_ignore` 排除。不要通过读取私有数据目录或引入外部实现来运行这些测试。
- `tests/fixtures/` 不应保存真实作品简介、完整小说文本、个人信息或正式数据库副本。
- `tests/` 中带 `phase*`、`acceptance` 名称的测试仍有回归价值；只有在数据依赖明确后才标注快照或外部环境要求，不因历史命名删除。

## 前端验证

在 `frontend/` 执行：

```powershell
npm run typecheck
npm run lint
npm run test
npm run build
```

其中 `npm run test` 是前端单元测试；Node 内置测试运行器和 Vite SSR 不会启动 Vite 网络服务，也不会访问后端 API。其他命令分别执行 TypeScript、ESLint 和生产构建检查。
