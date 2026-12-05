# NovelScope

NovelScope 是一个用于多平台小说数据管理、分类分析与内容标签研究的本地优先应用。项目提供 React 管理/分析界面、FastAPI 后端、SQLite 数据存储，并保留导入适配与分类分析工具。业务数据库和作品数据由使用者本地维护，不随代码仓库提供。

项目仍在持续开发。本仓库对应阶段性发布准备状态，不表示全部规划功能已经完成。

## 核心功能

- 导入并管理跨平台作品与榜单数据，保留原始分类、标签和来源信息。
- 查看作品、榜单、标签和分类的描述统计与市场分析。
- 管理平台原始分类/标签及内容标签审核流程。
- 提供基于本地数据的推荐和写作辅助界面；AI 生成需配置兼容的服务提供方和 API 密钥。
- 使用 SQLite 保存本地业务数据；数据导入和维护操作应先在隔离副本上验证。

## 技术栈

- 前端：React、TypeScript、Vite、React Router、TanStack Query、Ant Design、ECharts。
- 后端：Python、FastAPI、Pydantic、SQLite。
- 数据导入：`ingestion/` 中的适配、标准化与服务模块。
- 支持 Python 3.13.13；直接运行依赖见根目录 `requirements.txt`，开发和测试依赖见 `requirements-dev.txt`。

## 目录结构

```text
frontend/                React/Vite 前端
webapp/                  FastAPI 应用与后端业务模块
  api/                   按域拆分的 API Router
analysis/                分类、统计、推荐与标签分析
ingestion/               数据源适配和导入
database/                schema 与历史迁移材料
phase13_workspace/       运行时统一分类映射资源
scripts/                 启动、验证和受控维护脚本
tests/                   全局测试；analysis/tests/ 为分析专项测试
docs/                    用户、开发、架构、参考和历史资料
```

## 环境要求

- Windows 本地一键启动：Python、Node.js/npm，并安装 Python 后端依赖和前端 npm 依赖。
- Node.js：Vite 7 要求 `^20.19.0` 或 `>=22.12.0`；npm 9 或更新版本支持当前 v3 lockfile。当前启动器要求 `node.exe`、`npm.cmd` 在 PATH 中。
- 前端依赖版本由 `frontend/package-lock.json` 锁定。
- Python 版本由根目录 `.python-version` 指定为 3.13.13。后端运行依赖和开发测试依赖分别由 `requirements.txt`、`requirements-dev.txt` 管理。
- 需要本地 SQLite 数据库才能看到已导入的真实业务数据。不要从公共仓库下载或提交作品数据库。

## 安装

在 Windows PowerShell 中从仓库根目录准备后端环境和前端依赖：

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
cd frontend
npm ci
cd ..
```

若只部署后端，可安装 `requirements.txt`。启动脚本自动优先使用仓库根目录的 `.venv\Scripts\python.exe`，也可通过 `NOVELSCOPE_PYTHON` 指定解释器。

配置可选环境变量时，参考根目录 `.env.example`，将实际密钥放在本地环境或未跟踪的 `.env` 文件中。`.env.example` 中的 AI key 为空。

## 启动

Windows 在仓库根目录运行：

```text
start.bat
```

默认后端地址为 `http://127.0.0.1:8000`，Vite 前端为 `http://127.0.0.1:5173`。结束由启动器登记的服务时运行 `stop.bat`。

也可以分别启动：

```powershell
python -m uvicorn webapp.app:app --host 127.0.0.1 --port 8000
cd frontend
npm run dev
```

正式后端入口保持 `uvicorn webapp.app:app`。应用默认读取 `data/classification.sqlite3`；使用 `NOVELSCOPE_CLASSIFICATION_DB` 可将其指向其他本地 SQLite 文件。不要让测试或实验写入正式库。

## 测试与检查

从仓库根目录运行默认安全测试集（会排除需要本地快照、浏览器或 MySQL 的历史测试）：

```powershell
python -m pytest
```

前端（在 `frontend/`）：

```powershell
npm run typecheck
npm run lint
npm run test
npm run build
```

Python 示例（仓库根目录，需先安装项目依赖）：

```powershell
python -m unittest analysis.tests.test_female_relation -v
python -m unittest scripts.tests.test_project_paths -v
```

全局 pytest fixture 默认创建空的临时 SQLite 数据库，不连接正式库；只有显式提供仓库外测试快照时才复制快照。运行数据库测试前确认隔离夹具已启用，不要绕过隔离机制连接正式库。

## 配置和数据边界

- `.env.example` 是模板；`.env`、SQLite 数据库、作品数据、日志、导出、缓存和报告均为本地资源。
- Python 依赖清单使用经过核实的直接依赖及约束；不要以开发机的 `pip freeze` 生成项目依赖。
- `phase13_workspace/phase13_mapping/unified_subcategory_mapping_all_channels_v1.json` 是运行时分类映射，必须保留原路径。
- `pachong/` 是个人爬虫目录，整个目录被 `.gitignore` 忽略，不属于项目发布内容。
- `database/` 中的旧 MySQL schema/workflow 文档已归档，不是当前 FastAPI SQLite 应用的安装步骤。

## 文档

从 [文档导航](docs/README.md) 开始：其中包含用户指南、开发测试、系统与数据库架构、参考资料和历史归档说明。脚本用途及风险见 [scripts/README.md](scripts/README.md)。
