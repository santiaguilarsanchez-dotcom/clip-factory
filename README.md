# CLIP FACTORY

**A local-first video clipping pipeline with a built-in rights guard, a full audit trail and strict human-in-the-loop control.** Register your sources and their usage rights, transcribe with Whisper, render vertical 9:16 clips with FFmpeg, and let an AI agent work through a local MCP server: it can inspect the system, propose clips and enqueue renders, but it can never approve, delete or bypass rights.

[![CI](https://github.com/santiaguilarsanchez-dotcom/clip-factory/actions/workflows/ci.yml/badge.svg)](https://github.com/santiaguilarsanchez-dotcom/clip-factory/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)](backend/pyproject.toml)
[![React 19](https://img.shields.io/badge/React-19-61dafb.svg)](dashboard/package.json)

> **Version `v0.3.0`.** Everything runs on your machine; no service listens outside `127.0.0.1`.

## Architecture

```mermaid
flowchart LR
    A[("Local storage<br/>incoming/")] --> B{"Rights guard<br/>verified, current,<br/>platform allowed"}
    B -->|409 if blocked| X[Audit log]
    B --> C["ARQ worker<br/>(Redis queue)"]
    C --> D["faster-whisper<br/>transcription"]
    C --> E["FFmpeg<br/>9:16 render"]
    D --> F[(PostgreSQL)]
    E --> F
    G["MCP server<br/>(stdio, 11 tools)"] --> B
    H["REST API<br/>(FastAPI)"] --> B
    F --> I["Human review<br/>dashboard"]
    I -->|approve / reject| F
```

Both entry points (REST API and MCP server) go through the same service layer, so the rights and platform rules do not depend on the client.

## The rights guard

CLIP FACTORY only works with content you own or have documented permission to use. The system enforces this; it is not a recommendation.

- Every `Source` is backed by a `Rights` record (holder, evidence, scope, validity, allowed platforms, verification status).
- Without **verified, current rights and an allowed platform**, the API answers `409 Conflict` (and writes a warning to `system_logs`) when advancing a job, transcribing, rendering or approving a clip.
- **Every rendered clip stops in `review`.** Approving it is a human decision, made in the dashboard.
- **Real publishing is disabled by design:** moving a job to `published` returns `409 Conflict`.
- Every relevant decision is written to `system_logs`, without secrets.

## MCP server

`python -m app.mcp_server` starts a local MCP server over `stdio` (no network ports). Claude Desktop or Claude Code launches it as a child process.

| Tool | Type | What it does |
| --- | --- | --- |
| `get_system_overview` | read | Health, channels, sources, jobs, clips and latest logs |
| `list_channels` | read | Channels, with optional status and platform filters |
| `list_sources` | read | Sources with their effective authorization (Rights) |
| `list_transcripts` | read | Transcript summaries (without the full text) |
| `get_transcript` | read | Full text and `{start, end, text}` segments |
| `list_clips` | read | Clips, with optional filters |
| `list_jobs` | read | Processing jobs |
| `list_recent_logs` | read | Latest audit log entries (max 100) |
| `propose_clip_candidate` | write | Creates a clip that is **always** `candidate`; validates timing against the transcript |
| `enqueue_transcription` | write | Enqueues local transcription (same rights guard as the API) |
| `enqueue_clip_render` | write | Enqueues the 9:16 render; the clip always ends in `review` |

The server exposes **no** tool to approve clips, publish, create or edit `Rights`, delete records, or read and write arbitrary files. Writes and blocked attempts are audited with `component="mcp"`.

### Connect Claude Desktop or Claude Code

Add `clip-factory` to the `mcpServers` section of your configuration (Claude Desktop: *Settings → Developer → Edit Config*; Claude Code: `.mcp.json`). Use the absolute path of the virtual-environment Python from the backend install.

macOS / Linux:

```json
{
  "mcpServers": {
    "clip-factory": {
      "command": "/path/to/clip-factory/backend/.venv/bin/python",
      "args": ["-m", "app.mcp_server"]
    }
  }
}
```

Windows (backslashes must be doubled in JSON):

```json
{
  "mcpServers": {
    "clip-factory": {
      "command": "C:\\path\\to\\clip-factory\\backend\\.venv\\Scripts\\python.exe",
      "args": ["-m", "app.mcp_server"]
    }
  }
}
```

Restart the client completely. Requirements, config file locations per OS and troubleshooting are in [docs/SETUP.md](docs/SETUP.md#connect-claude-desktop-or-claude-code-mcp).

## Quick start

Requirements: Python 3.12+, Node.js 22+, Git, Docker (Docker Desktop on Windows/macOS) and FFmpeg. An NVIDIA GPU is optional: without it, transcription and rendering run on CPU. Full details and troubleshooting are in [docs/SETUP.md](docs/SETUP.md).

**1. Infrastructure (PostgreSQL 16 and Redis 7)** from the repository root:

```bash
cp .env.example .env
docker compose --env-file .env -f infrastructure/docker-compose.yml up -d
```

```powershell
Copy-Item .env.example .env
docker compose --env-file .env -f infrastructure/docker-compose.yml up -d
```

**2. Backend: environment, migrations and demo data:**

```bash
cd backend
python3 -m venv .venv
.venv/bin/python -m pip install -e ".[dev]"      # on Windows/Linux with an NVIDIA GPU: ".[dev,cuda]"
.venv/bin/alembic upgrade head
.venv/bin/python -m app.seed
```

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[dev,cuda]"
.\.venv\Scripts\alembic upgrade head
.\.venv\Scripts\python -m app.seed
```

**3. API, worker and dashboard**, each in its own terminal:

```bash
# API (from backend/)
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
# Worker (from backend/)
.venv/bin/arq app.worker.WorkerSettings
# Dashboard (from dashboard/)
npm install && npm run dev
```

```powershell
# API (from backend\)
.\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
# Worker (from backend\)
.\.venv\Scripts\arq.exe app.worker.WorkerSettings
# Dashboard (from dashboard\)
npm install; npm run dev
```

**4. Verify:** open <http://127.0.0.1:5173/status> (API, PostgreSQL, Redis and storage should show **OK**) and <http://127.0.0.1:8000/docs> for the interactive API docs.

To stop everything, press `Ctrl+C` in each terminal and run `docker compose --env-file .env -f infrastructure/docker-compose.yml down` (data is kept in named volumes).

## Tests and quality

Tests need PostgreSQL and Redis running. Each test runs in a transaction that is rolled back, so the development database stays clean. FFmpeg and Whisper are mocked.

```bash
cd backend && .venv/bin/python -m pytest && .venv/bin/ruff check .
cd dashboard && npm run build
```

On Windows use `.\.venv\Scripts\python` and `.\.venv\Scripts\ruff`. CI runs the same checks on every push and pull request.

## Local-only, no authentication

The API has **no authentication** and is designed to be reachable only from loopback: it refuses to start with a non-local `API_HOST`. Do not expose it to a network. See [SECURITY.md](SECURITY.md) for the threat model and how to report a vulnerability.

## Repository layout

```
backend/          FastAPI API, ARQ worker and MCP server: app/{api,core,models,schemas,services}, alembic/, tests/
dashboard/        React 19 + TypeScript + Vite + Tailwind frontend
infrastructure/   docker-compose.yml (PostgreSQL 16 and Redis 7)
storage/          incoming, processing, completed, archive (contents ignored by Git)
docs/             ARCHITECTURE.md and SETUP.md
```

## Documentation

- [Architecture, decision records, security and roadmap](docs/ARCHITECTURE.md)
- [Setup guide, MCP connection and troubleshooting](docs/SETUP.md)
- [Contributing](CONTRIBUTING.md) · [Security policy](SECURITY.md)

## Roadmap (v0.4.0)

- Frontend test suite (Vitest + React Testing Library) for core dashboard flows.
- Surface subtitle format and style presets in the Dashboard `Settings` view.
- Smart framing/crop options for 9:16 vertical renders.

## License

[MIT](LICENSE)
