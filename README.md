# Course RAG Learning Companion

OpenClaw-ready course RAG learning companion for course material ingestion, text-only RAG chat, wrong-question notebooks, exam scope management, and mock exam generation.

## Features

- Dynamic course management with six seeded courses.
- Knowledge ingestion for `.pdf`, `.ppt`, `.pptx`, `.md`, `.txt`, and `.tex`.
- Optional AI-assisted ingestion cleanup: parsed course materials can be rewritten into cleaner Markdown before chunking.
- AI-assisted text-only RAG chat with citations.
- Wrong-question notebook per course.
- Optional AI extraction of wrong-question knowledge points, explanations, and error reasons.
- Variant question generation.
- Required / excluded exam scope management.
- Mock exam export as Markdown or LaTeX with an optional AI quality pass.
- OpenClaw-backed study planning from the web UI.
- React + Vite course knowledge workspace with batch upload, tree navigation, graph view, and printable reports.
- OpenClaw API tools and skill prompt artifacts under `openclaw/`.

No OCR is implemented in v1. Images, scans, screenshots, handwritten material, and images inside PDFs/PPTs are ignored.

## Quick Start

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

Then open:

- Web app: http://127.0.0.1:8000
- API docs: http://127.0.0.1:8000/docs

The production web app is built into `static/`. If you edit frontend source, rebuild it:

```bash
cd frontend
npm install
npm run build
```

Optional cloud model:

```powershell
$env:AI_PROVIDER="deepseek"
$env:DEEPSEEK_API_KEY="your_deepseek_key"
$env:AI_BASE_URL="https://api.deepseek.com"
$env:AI_MODEL="deepseek-v4-flash"
$env:OPENCLAW_ENABLED="true"
$env:OPENCLAW_BIN="openclaw"
$env:OPENCLAW_TIMEOUT_SECONDS="120"
```

You can also copy `.env.example` to `.env` and put the same values there. `.env` is ignored by git, so do not commit real keys.

Without an API key, the app uses deterministic extractive fallbacks so the project remains runnable for demos and tests.

Supported AI environment variables:

- `AI_PROVIDER`: `deepseek` or `openai`. Defaults to `deepseek` when `DEEPSEEK_API_KEY` exists.
- `AI_API_KEY`: generic key. If omitted, the app checks `DEEPSEEK_API_KEY`, then `OPENAI_API_KEY`.
- `AI_BASE_URL`: OpenAI-compatible endpoint. DeepSeek uses `https://api.deepseek.com`.
- `AI_MODEL`: model name. For DeepSeek, use `deepseek-v4-flash` for the cheapest default path, or another model available to your account.
- `AI_INGEST_REWRITE`: `true` or `false`. When true and a key is configured, uploaded material is cleaned into Markdown before chunking.
- `AI_INGEST_MAX_CHARS`: maximum characters sent to AI per parsed section during ingestion.
- `OPENCLAW_ENABLED`: `true` or `false`. Enables the web UI's OpenClaw study-plan agent.
- `OPENCLAW_BIN`: OpenClaw CLI executable path. Defaults to `openclaw`.
- `OPENCLAW_TIMEOUT_SECONDS`: maximum time for one OpenClaw study-plan run.

## OpenClaw from Zero

This project exposes HTTP tools through FastAPI. OpenClaw can use those tools while DeepSeek powers both OpenClaw itself and this app's backend AI features.

### 1. Prepare the project

```powershell
cd \\wsl.localhost\Ubuntu\home\syynia\course-rag-agent
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

If you work inside WSL instead:

```bash
cd /home/syynia/course-rag-agent
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Add your DeepSeek key to this app

Create `.env` in the project root:

```text
AI_PROVIDER=deepseek
DEEPSEEK_API_KEY=sk-your-deepseek-key
AI_BASE_URL=https://api.deepseek.com
AI_MODEL=deepseek-v4-flash
AI_INGEST_REWRITE=true
AI_INGEST_MAX_CHARS=9000
OPENCLAW_ENABLED=true
OPENCLAW_BIN=openclaw
OPENCLAW_TIMEOUT_SECONDS=120
```

Do not put the key in frontend files, screenshots, Git commits, or OpenClaw skill text.

### 3. Start the backend

```powershell
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Open these URLs:

- Web app: http://127.0.0.1:8000
- API docs: http://127.0.0.1:8000/docs
- OpenAPI schema: http://127.0.0.1:8000/openapi.json
- Health check: http://127.0.0.1:8000/api/health

In `/api/health`, confirm:

```json
"ai": {
  "enabled": true,
  "provider": "deepseek",
  "model": "deepseek-v4-flash"
}
```

### 4. Configure OpenClaw to use DeepSeek

Run OpenClaw onboarding:

```bash
openclaw onboard --install-daemon --auth-choice deepseek-api-key
```

When prompted, paste your DeepSeek API key and set the default model to `deepseek-v4-flash`.

### 5. Register this app as OpenClaw HTTP tools

Use the OpenAPI schema URL:

```text
http://127.0.0.1:8000/openapi.json
```

Recommended tool endpoints are listed in `openclaw/tools.md`. At minimum, expose:

- `GET /api/courses`
- `POST /api/materials`
- `POST /api/search`
- `POST /api/answer`
- `GET /api/wrong-questions`
- `POST /api/wrong-questions`
- `POST /api/wrong-questions/variants`
- `GET /api/exam-scope`
- `POST /api/exam-scope`
- `POST /api/mock-exams`

### 6. Add the agent behavior prompt

Copy the contents of `openclaw/course-learning-agent.skill.md` into the OpenClaw agent or skill instructions for this project.

The important behavior rules are:

- Always call the backend API for course Q&A instead of answering from memory.
- Cite the returned sources.
- Ask whether the user wants to add a question to the wrong-question notebook.
- Query required and excluded exam scope before generating exams.
- Do not claim OCR/image support.

### 7. First manual test

1. Open http://127.0.0.1:8000.
2. Create or select a course.
3. Upload a `.md`, `.txt`, `.pdf`, or `.pptx` file.
4. Check that the material status becomes `ready`.
5. Ask a question in the RAG tab.
6. In OpenClaw, ask the same course question and verify it calls `/api/answer`.
7. Add the answer to the wrong-question notebook.
8. Add required/excluded exam scope and generate a mock exam.
9. Open the `OpenClaw 复习规划` tab in the web app and generate a study plan to show OpenClaw working behind the web UI.
10. Open the course workspace to inspect the tree, graph, batch upload, and printable course report.

## Legacy `.ppt`

`.pptx` is parsed directly. Legacy `.ppt` requires LibreOffice or PowerPoint-compatible conversion support. If no converter is available, upload returns a clear error instead of silently skipping content.

## Tests

```powershell
pytest
```
