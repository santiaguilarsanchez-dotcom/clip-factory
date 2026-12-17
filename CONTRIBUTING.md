# Contributing to CLIP FACTORY

Thanks for helping out. Keep changes small and focused.

## Requirements

- Python 3.12+
- Node.js 20+
- Docker (for PostgreSQL 16 and Redis 7)
- FFmpeg and ffprobe on your `PATH` (or set `FFMPEG_BIN` / `FFPROBE_BIN`)
- Optional: an NVIDIA GPU for NVENC and CUDA transcription; everything falls back to CPU

## Setup

```bash
cp .env.example .env            # then set your own POSTGRES_PASSWORD
docker compose -f infrastructure/docker-compose.yml --env-file .env up -d

cd backend
python -m venv .venv
source .venv/bin/activate       # Windows: .\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"         # on Windows with an NVIDIA GPU: pip install -e ".[dev,cuda]"
alembic upgrade head
python -m app.seed              # optional demo data
```

Run the API with `python -m uvicorn app.main:app --host 127.0.0.1 --port 8000`, the worker with
`arq app.worker.WorkerSettings`, and the dashboard with `npm run dev` inside `dashboard/`.

## Checks before opening a pull request

```bash
cd backend
ruff check .
pytest                          # needs PostgreSQL and Redis running

cd ../dashboard
npm ci
npm run build                   # type-checks (tsc) and builds
```

All three must pass; CI runs the same commands.

## Conventions

- Business rules live in `backend/app/services/`; routers and the MCP server stay thin.
- Paths are always relative to `STORAGE_ROOT` and validated with `storage.resolve_in_storage`.
- FFmpeg is always called with an argument list (`shell=False`), never a shell string.
- The MCP server must never write to stdout (it is the JSON-RPC channel); log to stderr.
- Add or update tests for behavior changes.

## Commit messages

Use [Conventional Commits](https://www.conventionalcommits.org/): `feat:`, `fix:`, `docs:`,
`test:`, `chore:`, `ci:`, `refactor:`, optionally with a scope such as `feat(backend):`. Write the
subject in the imperative, in English, and keep each commit to one logical change.

## Security

Report vulnerabilities privately; see [SECURITY.md](SECURITY.md).
