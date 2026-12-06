# NovelScope

**NovelScope 是一个本地优先的小说数据管理、分类分析与创作辅助应用。**
它整合多平台导入适配、统一分类与标签管理、SQLite 分析和 React 管理界面。

> 项目仍在持续开发，当前 GitHub 仓库为 Private。部分详情页面和工作流仍在完善；仓库不包含正式数据库、真实作品数据或个人资料。

## 核心功能

- **多平台数据接入**：为番茄、晋江、起点和七猫来源定义适配与规范化流程，保留平台来源字段。
- **分类与内容标签**：维护原始分类、统一分类和多维内容标签；提供来源记录审核与映射工作流。
- **本地数据分析**：基于 SQLite 提供作品、榜单、分类和标签的统计、筛选与趋势视图。
- **创作与推荐辅助**：包含市场分析、推荐策略、生成记录和 AI 短文生成入口；AI 生成可使用 DeepSeek 兼容接口，也支持 mock 配置。
- **运行期映射资源**：分类逻辑使用项目内映射 JSON，作为版本化运行资源保留。

## 数据分析逻辑与实现

NovelScope 将平台导入记录整理为可追溯的作品、原始分类、标签和榜单数据，再以可审查的分类与标签口径生成管理分析结果。下面描述的是当前源码和数据模型中已经实现的流程；不代表自动爬取所有平台，也不代表分类已达到某个准确率指标。

### 1. 多平台数据接入

导入适配器负责接收番茄、七猫、晋江和起点等来源的数据，将不同文件字段名映射到内部字段，并保留平台标识和平台作品 ID。作品基础记录保存标题、作者、频道、原始分类、原始标签、简介、字数等相对稳定的信息；作品身份按平台及平台作品 ID 区分。导入批次和文件指纹用于追踪输入来源及识别重复导入。

榜单是另一类具有时间变化特征的数据，保存在独立的榜单出现记录中，并通过作品主键关联作品基础记录。榜单记录保留榜单名称、类型、周期、来源分类、频道、名次、采集时间及批次等字段。因此分析榜单表现时，系统以榜单记录为时间和名次依据，再关联作品基础信息；不会把榜单快照与作品主数据当作同一种记录或直接合并为一张无来源表。

### 2. 数据预处理与标准化

导入层为平台字段配置别名和规范化过程，将异构表头转为内部字段，并处理数值等格式。平台、平台作品 ID、导入批次和原始记录共同支撑来源追踪与重复识别。作品表保存平台原始分类和原始标签；导入出现记录还保留原始及规范化载荷。分类解析和分析视图在这些来源数据之上生成标准化字段，不以统一值覆盖原始值。

### 3. 内容特征识别与标签分析

系统区分三类标签来源：作品原始字段中的作者自标内容、平台提供的原始标签，以及标签候选表中的系统/人工提议（其中 `ai_proposed_tag` 是一种候选来源标记）。结构化作者自标识别会保留原文片段、位置、识别方法和置信度等证据元数据；来源标签记录保留平台、作品和原始文本。标准标签体系将候选、审核状态、映射关系和审核审计分开保存，待审核候选不会自动等同于已发布标签。

作品特征匹配代码以本地标准词典和经批准的词条扩展为依据，并保留文本证据及审核状态；低特异性或需要确认的匹配进入待审流程。源码包含受控的候选校验与人工审核路径，但这不表示作品已经由在线 AI/NLP 模型批量识别。原始标签分析按平台和标签文本统计作品覆盖，并对明确配置的平台运营状态词做分析口径过滤；该处理只作用于分析结果，不改写作品原始标签。标签组合统计的是同一作品上的共现关系，不表示因果或用户偏好。当前标签趋势接口说明历史记录不足，提供的是当前覆盖视图，不能据此声称已有完整的历史标签趋势序列。

### 4. 跨平台分类匹配

版本化分类字典和 `unified_subcategory_mapping_all_channels_v1.json` 定义一级题材、统一细分类、统一分类 ID 及来源分类列表。映射身份按频道、一级题材、平台和原始分类共同确定；一个标准细分类可以关联多个平台来源。映射结果与作品原始分类分开记录，保留原始平台及分类身份、原始频道、统一分类字段、映射状态和规则版本。配置关系既包含单来源映射，也包含多来源归并；`unmapped_passthrough` 表示原类直通，保留其业务状态，不应解释为普通的已配置归并。

男频和女频使用独立的分类分组与展示/统计筛选，避免将不同频道的同名分类混为同一口径。当前映射文件包含规则版本等元数据；具体版本以运行时配置和 API 返回值为准。

### 5. 层级分类与数据质量评估

作品分类由一级题材、统一细分类及其原始来源关系组成。分类分析根据已确认的分类记录生成题材分布；规则统计分别识别已配置映射、原类直通、未配置来源分类、待确认题材，以及已配置但当前样本中尚未命中的规则。作品查询也可按分类状态检查分类覆盖和待处理记录。这里衡量的是规则配置和当前数据命中/待确认情况，不是经人工标注集评估的准确率、召回率或模型效果。

### 6. 作品画像与统计可视化

分析 API 集中在 `backend/analysis/descriptive.py`，通过只读 SQLite 查询生成筛选结果；前端的概览、市场分析、分类和标签页面再将结果组织为图表、指标或列表。主要统计口径包括：

- **频道及题材分布**：输入是作品及其分类出现记录；按频道、平台、一级题材和细分类筛选，使用当前可用且已确认的分类记录计数并计算分布占比。女频关系状态单独处理，不与男频字典混算。
- **平台作品分布与作品画像**：输入是去重后的作品主记录；按平台、频道和分类统计作品，并展示字数区间、连载状态及字段完整情况等分布。
- **原始标签使用情况**：输入是作品原始标签；在频道、平台等筛选后，按标签统计涉及作品数、平台分布和当前可分析覆盖。标签共现以作品为单位计数。
- **榜单与题材表现**：输入是时间化榜单记录，再关联作品和已确认题材；按平台、榜单类型/周期及采集日期分组，输出上榜作品数、名次均值/中位数及前列名次计数等描述统计。未验证日期的数据单独标识，不据此作因果或热度增长结论。
- **数据质量与覆盖**：输入是作品字段、分类状态和规则命中信息；输出缺失字段、已配置规则当前是否命中、未配置及待确认分类等计数，供检查数据完整度和映射待办。

这些查询对应的 API 包括 `/api/v1/analysis/overview`、`workbench`、`genres`、`genre-performance`、`tags`、`tag-combinations` 及作品查询等。实际统计范围由页面传入的平台、频道、分类、榜单和日期筛选决定；本项目不在 README 中预设数据规模或准确率。

### 7. 数据分析流程总结

下图对应导入、分析、分类映射和前端展示的现有模块。特征识别和待审核候选不是未经审核的自动分类结论。

```mermaid
flowchart LR
    A[多平台文件与榜单接入<br/>backend/ingestion] --> B[字段规范化与来源留存<br/>backend/webapp/classification_data.py]
    B --> C[作品主记录 + 时间化榜单记录<br/>SQLite]
    C --> D[内容特征与标签来源分析<br/>backend/analysis]
    C --> E[跨平台分类匹配<br/>版本化 JSON + unified_categories.py]
    D --> F[层级分类与覆盖/待确认检查<br/>descriptive.py]
    E --> F
    F --> G[作品画像与统计 API<br/>backend/webapp/api/analytics.py]
    G --> H[管理页面与图表<br/>frontend/]
```

## 管理工作空间

### 跨平台题材映射

NovelScope 建立了统一的跨平台题材分类体系，用于解决不同小说平台在题材命名和分类层级上的差异问题。

不同平台可能对同一类作品采用不同的分类名称和分类结构。系统通过统一分类字典与映射规则，将各平台原始题材分类归并至统一分类体系，同时保留原始平台分类信息，避免覆盖或丢失原始数据。

主要功能：

- **统一分类字典**：建立统一的一级题材和细分类体系。
- **跨平台分类匹配**：将不同平台的原始分类映射至统一分类。
- **原始数据保留**：保留平台原始分类名称及其来源信息。
- **频道隔离展示**：男频与女频分类体系分别展示，避免不同频道之间的分类混淆。
- **统一分析口径**：为跨平台作品统计和题材分布分析提供标准化分类依据。

该模块采用只读展示方式，映射规则由系统统一维护，避免前端随意修改造成分类关系与统计口径不一致。

## 系统界面

当前仓库没有真实产品截图，`frontend/public/novelscope.svg` 是站点标志，不是界面截图。后续适合拍摄的页面：

1. 创作工作台 / AI 生成
2. 内容标签管理与标准标签体系
3. 市场数据分析
4. 作品管理与详情

截图应使用合成或脱敏数据，隐藏个人信息、作品隐私和密钥；实际截图完成前不放占位图。

## 技术栈

| 层 | 技术 |
|---|---|
| 前端 | React、TypeScript、Vite、React Router、TanStack Query、Ant Design、ECharts |
| 后端 | Python 3.13.13、FastAPI、Pydantic、Uvicorn |
| 数据与导入 | SQLite；Python 导入适配、规范化和持久化模块 |
| AI 接口 | 可选的 DeepSeek / OpenAI-compatible API 配置；AI 调用需要本地密钥和网络 |
| 测试 | pytest；前端使用 Node 内置测试运行器 |

## 系统架构

```mermaid
flowchart LR
    Browser[浏览器] --> UI[React + TypeScript 界面]
    Vite[Vite 开发服务 / 构建] --> UI
    UI --> Client[共享 API Client]
    Client -->|开发环境 /api 代理| Vite
    Vite --> API[FastAPI<br/>webapp.app:app]
    API --> Routers[backend/webapp/api 路由模块<br/>及 app.py 现有路由]
    Routers --> Domain[backend/webapp 业务与分类模块]
    Domain --> Analysis[backend/analysis 分析、分类与推荐]
    Domain --> Ingestion[backend/ingestion 适配、规范化与导入]
    Domain --> DB[(本地 SQLite)]
    Analysis --> DB
    Ingestion --> DB
    Domain --> Mapping[分类 JSON<br/>backend/resources/classification/]
    Analysis -. 可选 AI 调用 .-> Model[DeepSeek 兼容服务]
```

Vite 在开发模式下提供前端并代理 `/api` 到 FastAPI；生产构建由 `npm run build` 生成前端静态文件。FastAPI 正式入口是 `webapp.app:app`，由 `backend/` 作为 Python 模块搜索根目录提供。部分路由已拆到 `backend/webapp/api/`，其余现有路由仍在 `backend/webapp/app.py`。

## 项目结构

```text
backend/webapp/           FastAPI 应用、API 路由和业务模块
backend/analysis/         分类、标签、统计、推荐和 AI 辅助逻辑
backend/ingestion/        平台适配、数据规范化与导入服务
backend/database/         Schema 和历史迁移 SQL（运行前需核对适用性）
backend/resources/classification/ 正式分类字典与统一映射 JSON
frontend/                 React + TypeScript + Vite 前端
scripts/startup/          Windows 本地启动与停止脚本
scripts/demo/             独立演示环境入口
tests/                    跨模块/API 测试与合成夹具
backend/analysis/tests/   分析业务域专项测试
scripts/tests/            工程路径工具测试
frontend/tests/           前端测试
docs/                     用户、开发和架构文档
```

两个正式运行分类资源文件为 `backend/resources/classification/classification_dictionary.json` 和 `backend/resources/classification/unified_subcategory_mapping_all_channels_v1.json`。根 `tests/` 保留在仓库根目录，以维持其 `conftest.py` 隔离夹具、保护性收集规则和仓库根资源路径；各子目录测试职责见[测试说明](docs/development/TESTING.md)。

## 项目实现亮点

- **按职责拆分后端**：FastAPI 入口负责应用组装，部分分析、清理、平台信息和女频关系 API 使用独立 Router。
- **平台适配与统一记录**：导入层将不同平台字段转换为统一数据契约，再交由服务层处理。
- **来源与标准体系并存**：保留平台原始分类/标签，并通过统一分类、内容标签和审核状态管理映射关系。
- **数据库查询与分析分层**：分析模块集中处理统计和分类逻辑，应用使用本地 SQLite 保存业务数据。
- **规则优先、AI 可选**：分类识别包含本地规则路径和可选 AI 辅助；分类候选经过结构校验，未审核结果保留待审状态。
- **隔离测试**：后端测试夹具使用临时 SQLite，测试资源包含合成数据；前端测试覆盖格式化、筛选和共享组件基础渲染。

## Windows 本地部署

### 环境要求

- Python **3.13.13**（见根目录 `.python-version`）。
- Node.js **20.19+** 或 **22.12+**（由当前 Vite 7 依赖的 engines 要求）。
- npm 与 Windows PowerShell。
- 一个已存在、可由 NovelScope 使用的本地 SQLite 数据库。正式数据库不会随仓库提供。

### 安装依赖

在仓库根目录打开 PowerShell：

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
Push-Location frontend
npm ci
Pop-Location
```

仅运行后端可安装 `requirements.txt`；开发和测试使用 `requirements-dev.txt`。

### 数据库与环境变量

根目录的 `.env.example` 是模板。需要 AI 功能时复制为未跟踪的本地 `.env`，再自行填写密钥：

```powershell
Copy-Item .env.example .env
```

不要把真实密钥写入 Git 文件或提交到仓库。AI 变量包括：

| 变量 | 用途 |
|---|---|
| `NOVELSCOPE_AI_PROVIDER` | `deepseek` 或 `mock` |
| `NOVELSCOPE_AI_API_KEY` | DeepSeek 兼容服务密钥；使用 `deepseek` 时需要 |
| `NOVELSCOPE_AI_BASE_URL` | 服务地址；默认 `https://api.deepseek.com` |
| `NOVELSCOPE_AI_MODEL` | 模型名称；默认 `deepseek-chat` |

其他运行变量通过当前进程环境设置：

| 变量 | 默认/说明 |
|---|---|
| `NOVELSCOPE_CLASSIFICATION_DB` | 默认 `data/classification.sqlite3`；路径必须指向已存在的本地数据库 |
| `NOVELSCOPE_API_PORT` | 启动脚本默认 `8000` |
| `NOVELSCOPE_UI_PORT` | 启动脚本默认 `5173` |
| `NOVELSCOPE_PYTHON` | 可指定 Python 解释器；否则启动器优先查找项目虚拟环境 |
| `NOVELSCOPE_REPORT_DIR` | 报告输出目录；启动脚本默认使用仓库旁的 `aibookoutput` |

启动器要求 SQLite 文件已存在，不会替你下载作品数据或创建演示数据库。仓库中的历史 migration/seed 文件不是通用的新库初始化命令；使用前先核对数据库类型与适用版本。

### 启动与停止

从仓库根目录运行：

```powershell
.\start.bat
```

默认地址：

- 前端：<http://127.0.0.1:5173/>
- 后端健康检查：<http://127.0.0.1:8000/api/v1/health>

关闭由 NovelScope 启动器登记的服务：

```powershell
.\stop.bat
```

独立演示环境入口位于 `scripts/demo/start_demo.bat` 和 `scripts/demo/stop_demo.bat`，其配置使用演示端口 8010/5174 和隔离演示数据库。当前仓库根目录没有 `start_demo.bat`/`stop_demo.bat` 转发文件；演示环境启动前请阅读对应脚本及 [脚本说明](scripts/README.md)。

启动器不会停止未登记的占用进程。若端口被其他服务占用，可通过 `NOVELSCOPE_API_PORT` 和 `NOVELSCOPE_UI_PORT` 调整端口；启动器会严格检查端口占用。

### 常见启动问题

- **找不到 Python**：安装 Python 3.13.13，或设置 `NOVELSCOPE_PYTHON` 指向解释器。
- **找不到 Node/npm**：安装满足 Vite 要求的 Node.js，并确保 `node.exe`、`npm.cmd` 位于 PATH。
- **前端依赖缺失**：在 `frontend/` 运行 `npm ci`。
- **数据库文件不存在**：设置 `NOVELSCOPE_CLASSIFICATION_DB` 指向你有权使用的现有 SQLite 文件；项目不提供真实数据库。
- **端口已被占用**：确认占用服务后使用其他端口；启动器不会擅自结束其他程序。
- **AI 返回未配置或服务错误**：检查本地 `.env` 中 AI 变量、密钥和网络；不要将密钥写入报告或代码。

## 测试与检查

Python（仓库根目录）：

```powershell
$env:PYTHONPATH = "$(Resolve-Path .\backend);$(Resolve-Path .)"
python -m pytest
python -m unittest analysis.tests.test_female_relation -v
python -m unittest scripts.tests.test_project_paths -v
```

前端（在 `frontend/`）：

```powershell
npm run typecheck
npm run lint
npm run test
npm run build
```

默认 pytest 配置会排除需要外部数据库快照、映射资源、浏览器、MySQL 或外部数据的测试。数据库相关测试使用隔离夹具；运行前请阅读 [测试说明](docs/development/TESTING.md)，不要让测试指向正式数据库。构建通过不等同于浏览器视觉验收。

## 文档入口

- [文档导航](docs/README.md)
- [系统架构](docs/architecture/SYSTEM_ARCHITECTURE.md)
- [数据库说明](docs/architecture/DATABASE.md)
- [开发指南](docs/development/DEVELOPMENT.md)
- [测试说明](docs/development/TESTING.md)
- [脚本说明与风险](scripts/README.md)

## 后续开发候选

以下是依据当前代码状态整理的候选方向，不代表已排期或承诺：

- 补齐尚处于占位状态的详情页面与工作流。
- 采集使用合成/脱敏数据的真实界面截图，并补充浏览器交互验收。
- 编写可公开、无真实作品数据的演示数据库准备说明。
