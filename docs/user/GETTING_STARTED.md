# 安装、配置与本地启动

## 环境

- Windows：仓库提供 `start.bat`/`stop.bat`，需安装 Python、Node.js/npm，并在 `frontend/` 安装 npm 依赖。
- Python 后端以 `uvicorn webapp.app:app` 启动，数据使用 SQLite。
- Python 3.13.13 为当前支持版本。运行依赖见根目录 `requirements.txt`，开发测试依赖见 `requirements-dev.txt`；前端依赖由 `frontend/package-lock.json` 锁定。
- Node.js 需满足 Vite 的引擎范围（20.19+ 或 22.12+）；npm 9+ 支持当前 v3 lockfile。

## 安装 Python 环境

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

开发和测试环境额外安装：

```powershell
python -m pip install -r requirements-dev.txt
```

## 安装前端依赖

```powershell
Set-Location frontend
npm ci
Set-Location ..
```

## 配置

从根目录 `.env.example` 复制所需环境变量到本地环境（不要提交 `.env`）。AI 生成使用 `NOVELSCOPE_AI_PROVIDER`、`NOVELSCOPE_AI_API_KEY`、`NOVELSCOPE_AI_BASE_URL` 和 `NOVELSCOPE_AI_MODEL`。不要把密钥写入源码或公开 issue。

应用默认使用 `data/classification.sqlite3`；可用 `NOVELSCOPE_CLASSIFICATION_DB` 指向本地数据库副本。项目不提供正式作品数据库下载，空环境的业务数据显示取决于本地 SQLite 数据。

## 启动

Windows 本地完整启动：在仓库根目录运行 `start.bat`。默认 API 为 `http://127.0.0.1:8000`，Vite 前端为 `http://127.0.0.1:5173`；`stop.bat` 只停止本启动器登记的服务。

独立演示环境的启动脚本当前位于 `scripts/demo/start_demo.bat` 和 `scripts/demo/stop_demo.bat`，使用演示端口 8010/5174 与独立数据库。它们不是根目录包装器；使用前请阅读[脚本说明](../../scripts/README.md)，并确认演示配置和数据库路径符合预期。

仅启动后端：

```powershell
$env:PYTHONPATH = "$(Resolve-Path .\backend);$(Resolve-Path .)"
python -m uvicorn webapp.app:app --host 127.0.0.1 --port 8000
```

单独开发前端：

```powershell
Set-Location frontend
npm run dev
```

## 常用前端检查

```powershell
Set-Location frontend
npm run typecheck
npm run lint
npm run test
npm run build
```

后端测试示例：从仓库根目录先设置 `PYTHONPATH` 包含 `backend` 和仓库根目录，再运行 `python -m unittest analysis.tests.test_female_relation -v`。测试数据隔离行为见 `tests/conftest.py`；不要为测试指向正式数据库。
