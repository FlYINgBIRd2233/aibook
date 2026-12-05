# 开发环境与测试

## 代码边界

- 正式后端入口：`webapp.app:app`；后端模块位于 `backend/`，API 路由模块位于 `backend/webapp/api/`。
- 正式前端位于 `frontend/`，React + TypeScript + Vite；页面按业务域放在 `frontend/src/features/`，共享 API、类型与组件放在 `frontend/src/shared/`。
- 分析算法放在 `backend/analysis/`，采集/导入逻辑放在 `backend/ingestion/`。
- 数据库结构和历史 schema migration 在 `backend/database/`；应用当前业务数据存于仓库根 `data/` 下的 SQLite。
- 分类字典与统一映射位于 `backend/resources/classification/`，由 `novelscope_paths.classification_resource_path()` 定位。

## 测试

测试目录、隔离规则和分组命令见[测试体系与安全运行](TESTING.md)。

Python 运行依赖由根目录 `requirements.txt` 管理；开发和测试依赖由 `requirements-dev.txt` 管理。在安装开发依赖的解释器中，从仓库根目录执行：

```powershell
$env:PYTHONPATH = "$(Resolve-Path .\backend);$(Resolve-Path .)"
python -m unittest analysis.tests.test_female_relation -v
python -m unittest scripts.tests.test_project_paths -v
```

全局 pytest 测试使用 `tests/conftest.py` 创建临时 SQLite 副本并替换数据库路径。新增数据库测试必须隔离数据，不应连接正式库。

前端检查命令见 `frontend/package.json`：

```powershell
cd frontend
npm run typecheck
npm run lint
npm run build
```

## 脚本和数据库维护

`scripts/README.md` 说明启动、检查、迁移、修复、导入和回填脚本的用途与风险。迁移、修复、回填或导入只能在明确指定的隔离副本上验证。不要因脚本名称中有 `dry_run` 就假定它不会写文件；先检查目标脚本的实现和输出位置。

## 配置与输出

使用 `.env.example` 作为环境变量模板；真实 `.env`、SQLite、导出、日志和报告不进入 Git。报告默认位置及覆盖方式见 [报告输出约定](REPORT_OUTPUT.md)。
