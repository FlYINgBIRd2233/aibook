# 测试体系与安全运行

## 目录与类型

- `tests/`：全项目集成、API 和端到端测试；因历史测试引用仓库根路径，保留在原位。
- `analysis/tests/`：分析业务域的单元测试；不为统一目录而移动。
- `scripts/tests/`：脚本公共路径工具单元测试；保留原位。
- `tests/fixtures/`：可公开的合成测试数据。
- 前端通过 `npm run test` 使用 Node 内置测试运行器和 Vite SSR，覆盖纯格式化/筛选逻辑及共享空状态渲染；目前还没有真实 DOM 交互测试。

pytest 收集目录和标记由根目录 `pytest.ini` 配置。未移动的历史测试由根目录 `conftest.py` 按目录、文件名和 HTTP 测试客户端标记为 `unit`、`integration`、`api` 或 `e2e`。需要数据库快照、运行时分类映射和专用 MySQL 的测试分别标记为 `local_snapshot`、`local_mapping`、`mysql_integration`。

Python 支持版本为 3.13.13（根目录 `.python-version`）。`requirements.txt` 管理应用运行依赖，`requirements-dev.txt` 在其基础上增加 pytest 和 FastAPI `TestClient` 所需的 httpx。

首次准备测试环境：

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

## 默认运行

从仓库根目录运行：

```powershell
python -m pytest
```

默认测试集不运行 `local_snapshot`、`local_mapping`、`e2e`、`mysql_integration` 和外部数据测试。若想分别筛选：

```powershell
python -m pytest -m "unit and not local_snapshot and not local_mapping and not e2e and not mysql_integration and not external_data"
python -m pytest -m "integration and not local_snapshot and not local_mapping and not e2e and not mysql_integration and not external_data"
python -m pytest -m "api and not local_snapshot and not local_mapping and not e2e and not mysql_integration and not external_data"
```

浏览器测试需额外安装并配置 Playwright 浏览器。历史快照测试目前需要显式提供外部、可丢弃的测试快照；`local_mapping` 测试读取运行所需分类映射资源，本轮不运行这些测试。

## SQLite 隔离

`tests/conftest.py` 默认只创建临时空 SQLite 文件，并将已导入模块中的应用 `DB_PATH` 别名改指向该文件；它不会连接或复制默认应用数据库。自定义 pytest 标记过滤时请明确排除快照、映射、E2E、MySQL 和外部数据标记。

需要快照结构的标记测试只能通过项目目录外的测试数据库副本运行。设置 `NOVELSCOPE_TEST_DB_SNAPSHOT` 指向外部测试快照；夹具会将它只读复制到本次会话的临时目录，测试写入仅落在临时副本。快照必须位于仓库目录之外，不能使用正式数据库。

```powershell
$env:NOVELSCOPE_TEST_DB_SNAPSHOT = 'C:\test-data\novelscope-synthetic-test.sqlite3'
python -m pytest -m local_snapshot
Remove-Item Env:NOVELSCOPE_TEST_DB_SNAPSHOT
```

仅在允许读取运行时映射资源的工作阶段，才单独运行 `local_mapping` 标记的测试。

`tests/test_task6_migration_rehearsal.py` 还需要通过 `NOVELSCOPE_TEST_PRE_STANDARD_SNAPSHOT` 和 `NOVELSCOPE_TEST_RETAINED_STANDARD_SNAPSHOT` 指定两份仓库外的隔离快照；标准特征离线快照用例另需 `NOVELSCOPE_TEST_STANDARD_FEATURE_SNAPSHOT`。这些路径都必须位于仓库外，不能指向正式数据库或真实作品数据库文件。

跨排名 MySQL 事务测试默认不运行。只有专门配置了 `_test` 或 `_tests` 结尾数据库名、测试主机、用户和密码后才可手动执行；测试会绕过本地 `.env` 加载。

## 数据与历史用例

- `tests/fixtures/author_tag_detection_synthetic_cases.json` 使用合成文本；测试不依赖真实作品简介。
- 原先 8 个依赖个人爬虫目录的测试模块中，6 个已改用项目适配器或合成 CSV/文本输入；仅直接测试爬虫内部私有解析函数的 `test_qimao_period_contract.py`、`test_qidian_rank_extraction.py` 仍由 `tests/conftest.py` 的 `collect_ignore` 排除。不要通过导入或读取受保护目录来运行这些测试。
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
