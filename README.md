# Prism — Stage 1 LaTeX Workspace

A React (Vite) + FastAPI + SQLite + local object storage LaTeX editor implementing Stage 1 of [latex-editor-plan.md](latex-editor-plan.md) with local `latexmk` compilation (skipping the Docker sandbox for trusted input).

## Prerequisites

- **Python 3.11+**
- **Node.js 20+**
- **TeX Live or MiKTeX** with `latexmk` on your `PATH` for live PDF compilation. (Without `latexmk`, the editor, file tree, and image management still work, and clicking **Compile** reports that `latexmk` is missing.)

## Running locally

### 1. Backend (FastAPI)

```powershell
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```

### 2. Frontend (Vite + React)

```powershell
cd frontend
npm run dev
```

Open `http://localhost:5173`. Vite proxies `/api/*` requests to `http://127.0.0.1:8000`.

## Running backend tests

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -v
```
