# NovelScope classification import

## Start

From the project root, install the Python dependencies from `requirements.txt`, then launch the FastAPI app with `backend/` and the repository root on `PYTHONPATH`:

```powershell
$env:PYTHONPATH = "$(Resolve-Path .\backend);$(Resolve-Path .)"
python -m uvicorn webapp.app:app --host 127.0.0.1 --port 8000
```

Open the React/Vite frontend (default `http://127.0.0.1:5173/`) and use the classification import API. The application stores uploaded results in the configured SQLite database; data persists across restarts. This workflow uses the current FastAPI/SQLite application.

## Supported files

Uploads accept `.xlsx`, `.xls`, and `.csv`. `.xlsx` reads every worksheet. `.xls` requires the `xlrd` package to be installed in the backend environment. CSV decoding checks UTF-8-SIG, UTF-8, then GB18030. Platform detection or missing title fields produce a visible error rather than silently dropping a file/sheet. Raw row values and original headers are retained for CSV export.

## Data model and endpoints

Each source row is stored as a ranking appearance; repeated work IDs are retained and flagged. The overview derives a unique-work count by platform + work ID, falling back to title + author.

- `POST /api/v1/classification/import` (multipart, repeat `files`)
- `GET /api/v1/classification/overview`
- `GET /api/v1/classification/records` (combinable filters)
- `GET /api/v1/classification/records/{appearance_id}`
- `GET /api/v1/classification/export` (same filters; UTF-8-SIG)

Classification rules live in `backend/resources/classification/classification_dictionary.json`. Female L1 relationship type and L2 story topic are assessed separately; uncertain cases remain pending or require review.
