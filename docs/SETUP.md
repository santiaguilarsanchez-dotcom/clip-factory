# Setup: CLIP FACTORY v0.3.0

Reproducible setup for Windows 11, macOS and Linux. Every command assumes you start from the **repository root** unless stated otherwise. Each step gives a Bash version (macOS/Linux) and a PowerShell version (Windows).

## Prerequisites

| Tool | Version | Check with |
| --- | --- | --- |
| Python | 3.12 or newer | `python3 --version` (Windows: `python --version`) |
| Node.js | 22 or newer | `node --version` |
| Git | any recent version | `git --version` |
| Docker | Docker Desktop (Windows/macOS, WSL2 on Windows) or Docker Engine + Compose (Linux) | `docker --version` |
| FFmpeg | any recent version | `ffmpeg -version` |

An NVIDIA GPU is optional. Without it, Whisper and the video encoder fall back to CPU.

## 1. Environment variables

```bash
cp .env.example .env
```

```powershell
Copy-Item .env.example .env
```

The root `.env` is read by the backend and by Docker Compose. **It is not versioned.** All example values are local (`127.0.0.1`); `POSTGRES_PASSWORD=change_me_local_only` is only a placeholder. You can change it, but do it **before** the first start (see *PostgreSQL password rejected* below).

The backend refuses to start if `POSTGRES_DB`, `POSTGRES_USER` or `POSTGRES_PASSWORD` are missing, or if `API_HOST` or `REDIS_HOST` are not local.

`JOB_DISPATCHER_MODE` chooses how jobs run:

- `arq` (the `.env.example` value): a real queue on Redis; requires the **ARQ worker** (section 3).
- `background`: FastAPI `BackgroundTasks` inside the API itself, no worker. Handy for quick tests.

Local transcription, rendering and subtitles (all optional; defaults are the `.env.example` values):

| Variable | Values | Purpose |
| --- | --- | --- |
| `WHISPER_MODEL` | `tiny`, `base`, `small` (default), `medium`, `large-v3`... | faster-whisper model. Downloaded on first use into the Hugging Face cache of the current user. |
| `WHISPER_DEVICE` | `auto` (default), `cuda`, `cpu` | `auto` tries the NVIDIA GPU and falls back to CPU if CUDA is unavailable. |
| `WHISPER_COMPUTE_TYPE` | `auto` (default), `float16`, `int8_float16`, `int8`, `float32` | `auto` uses `float16` on CUDA and `int8` on CPU. |
| `FFMPEG_BIN` / `FFPROBE_BIN` | `ffmpeg` / `ffprobe` (default) | Name or full path of the binaries if they are not on `PATH`. |
| `FFMPEG_VIDEO_ENCODER` | `auto` (default), `h264_nvenc`, `libx264` | Clip render encoder. `auto` uses the NVIDIA GPU (`h264_nvenc`) and falls back to CPU (`libx264`, `-preset fast -crf 20`) if it fails. |
| `STALE_JOB_TIMEOUT_SECONDS` | `1800` (default) | On startup and every 5 minutes, the worker moves `analyzing`/`editing` jobs with no progress for this long, and no longer in the queue, to `error` (their `rendering` clips too) so they can be retried. Must be greater than 0. |
| `SUBTITLE_FONT` / `SUBTITLE_FONT_SIZE` | `Arial` / `12` (default) | Font name and size for burned-in subtitles. The font must be installed on the machine. Only letters, digits, spaces, `.`, `_` and `-` are accepted. The size means the same in both formats (`.ass` scales it to the 1080x1920 canvas). |
| `SUBTITLE_FORMAT` | `ass` (default), `srt` | `ass` writes styled subtitles using the preset below; `srt` keeps the previous plain look. |
| `SUBTITLE_STYLE_PRESET` | `clean` (default), `bold`, `boxed` | `.ass` only. `clean`: white with black outline. `bold`: 25% larger yellow text, thick outline and shadow. `boxed`: white on a solid dark box. All bottom-centered, above the TikTok/Shorts interface. |

Optional for the dashboard: `dashboard/.env.example` defines `VITE_API_BASE_URL=http://127.0.0.1:8000/api/v1` (also the default). Copy it to `dashboard/.env` only if you need a different URL.

## 2. Local infrastructure (PostgreSQL 16 and Redis 7)

The services run in Docker Compose and listen only on `127.0.0.1`.

Start:

```bash
docker compose --env-file .env -f infrastructure/docker-compose.yml up -d
```

Health check (both `clip-factory-postgres` and `clip-factory-redis` must be `healthy` and published on `127.0.0.1`):

```bash
docker compose --env-file .env -f infrastructure/docker-compose.yml ps
```

Stop **without deleting data**:

```bash
docker compose --env-file .env -f infrastructure/docker-compose.yml down
```

These commands are identical in Bash and PowerShell. Data persists in the named volumes `clip_factory_pgdata` and `clip_factory_redisdata`. Use `down -v` only to delete them (see *Reset the development database*).

## 3. Backend (FastAPI)

From the repository root:

```bash
cd backend
python3 -m venv .venv
.venv/bin/python -m pip install -e ".[dev]"
```

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[dev,cuda]"
```

The `dev` extra installs pytest, httpx and ruff. The `cuda` extra installs the `nvidia-cublas-cu12` and `nvidia-cudnn-cu12` wheels (NVIDIA GPU only); add it on Linux too if you want GPU transcription: `.venv/bin/python -m pip install -e ".[dev,cuda]"`.

Migrations (create all tables from an empty database):

```bash
.venv/bin/alembic upgrade head
```

```powershell
.\.venv\Scripts\alembic upgrade head
```

Demo seed data. It is **idempotent**: it creates 3 channels, 2 rights agreements (one verified and current, one expired), 3 sources and 3 jobs with `is_demo=True` and the `[DEMO]` prefix; running it again duplicates nothing.

```bash
.venv/bin/python -m app.seed
```

```powershell
.\.venv\Scripts\python -m app.seed
```

Start the API:

```bash
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

```powershell
.\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Interactive docs: <http://127.0.0.1:8000/docs>. Health: <http://127.0.0.1:8000/api/v1/health>. Stop the API with `Ctrl+C`.

### ARQ worker (only with `JOB_DISPATCHER_MODE=arq`)

The worker runs the jobs queued in Redis. Start it in **another terminal**, from `backend/`, with Docker (Redis) running:

```bash
.venv/bin/arq app.worker.WorkerSettings
```

```powershell
.\.venv\Scripts\arq.exe app.worker.WorkerSettings
```

It should print `Starting worker for 3 functions: run_demo_simulation, run_transcribe_job, run_clip_render_job`. Stop it with `Ctrl+C`.

- Without a worker, simulated jobs stay in `analyzing`; queued jobs are kept in Redis and processed as soon as the worker starts.
- Settings: `max_jobs=2`, `job_timeout=1800` s, `max_tries=2`. It only connects to Redis on `127.0.0.1`.
- To try it: create a job with a source that has current rights and press **Simulate** in `/jobs`; it should go through `analyzing` (10, 25, 60 %) to `candidate` (100 %).
- `run_transcribe_job` and `run_clip_render_job` are real handlers (see the next two sections). They need FFmpeg; transcription also needs the Whisper model.

### FFmpeg and local Whisper transcription

Transcription extracts audio with **FFmpeg** and transcribes with **faster-whisper**, all on your machine.

**1. Install FFmpeg** (once):

```bash
# macOS
brew install ffmpeg
# Debian / Ubuntu
sudo apt install ffmpeg
```

```powershell
winget install --id Gyan.FFmpeg -e --scope user
```

Open a **new** terminal (`PATH` is refreshed when it opens) and check:

```bash
ffmpeg -version
ffprobe -version
```

If you prefer not to touch `PATH`, set the full path in `FFMPEG_BIN` and `FFPROBE_BIN` in `.env`. `/settings` in the dashboard (and the informational `tools` field of `/api/v1/health`) shows whether they are detected. `GET /api/v1/settings` also reports `subtitle_format`, `subtitle_style_preset` and `subtitle_style_presets`.

**2. NVIDIA GPU (optional).** The `cuda` extra installs the CUDA libraries as Python packages: you do **not** need the CUDA Toolkit, only the NVIDIA driver. On Windows the backend registers those folders automatically before loading the model. With `WHISPER_DEVICE=auto`, if there is no GPU or CUDA fails, it uses CPU (`int8`) without errors.

**3. First run.** The model is downloaded once (`tiny` is about 75 MB, `small` about 480 MB) into the Hugging Face cache (`~/.cache/huggingface`, on Windows `%USERPROFILE%\.cache\huggingface`). An internet connection is needed only that once.

**4. Use it.** The source needs a `file_path` (relative to `storage/`, for example `incoming/interview.mp4`) pointing to an existing file, and verified, current `Rights`. With the API, the worker and Redis running:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/sources/<SOURCE_ID>/transcribe \
  -H 'Content-Type: application/json' -d '{"language":"en"}'
```

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/sources/<SOURCE_ID>/transcribe -ContentType 'application/json' -Body '{"language":"en"}'
```

Replace `<SOURCE_ID>`. The body is optional (`channel_id`, `language`, `priority`). It answers `202` with the job; the worker moves it through `analyzing` (10, 30, 75 %) to `candidate` (100 %) and stores the `Transcript` (`GET /api/v1/transcripts?source_id=...`). With `channel_id`, it also checks that the channel's platform is allowed. The temporary audio (`storage/processing/<job_id>.wav`) is always deleted. Errors: `422` if `file_path` or the file is missing; `409` if there are no valid rights or the platform is not allowed.

### 9:16 clip render (FFmpeg + NVENC)

Turns a range of a source into a vertical **1080x1920** MP4 with normalized audio (`loudnorm`, AAC 192 kbit/s at 48 kHz) and burned-in subtitles if the clip has a transcript. Requires FFmpeg, the API, the worker and Redis.

1. The source needs a `file_path` (relative to `storage/`) pointing to an existing file, and verified, current `Rights`.
2. Create a candidate clip (the dashboard **Clips** view, or `POST /api/v1/clips`) with `source_id`, `start_sec`, `end_sec` and, optionally, `channel_id` and `transcript_id`. With `transcript_id`, the segments inside the range become an `.ass` (or `.srt`, see `SUBTITLE_FORMAT`) file relative to the clip start; with no transcript or no segments in range, the clip renders without subtitles.
3. Render from the dashboard (**Render**) or the API:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/clips/<CLIP_ID>/render
```

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/clips/<CLIP_ID>/render
```

It answers `202` with the job (`clip_render`). The worker moves it through `editing` (10, 30, 80 %) to `review` (100 %) and leaves `storage/completed/<clip_id>.mp4` (and `<clip_id>.ass` or `.srt`). The render is first written to `storage/processing/<job_id>.mp4` and moved when done; the temporary file is always deleted.

- **Mandatory human review:** the clip and the job always end in `review`, never `approved` or `published`. Approving (`PATCH /api/v1/clips/<CLIP_ID>` with `{"status":"approved"}`, or the **Approve** button in the preview) requires verified, current rights and an allowed channel platform (`409` otherwise). Publishing stays disabled.
- **Errors:** `422` if `file_path` or the file is missing; `409` if there are no valid rights, the platform is not allowed, or the clip is already rendering (or approved). If the render fails, the job and the clip end in `error` with the reason, and can be retried.
- **Preview:** `GET /api/v1/clips/<CLIP_ID>/media` serves the MP4 (with `Range` support) and answers `404` if the clip has no video yet.
- **Encoder:** with `FFMPEG_VIDEO_ENCODER=auto`, NVENC is used and `libx264` is the fallback; the encoder used is stored in the job's `output_payload.encoder_used`.

### Backend tests and quality

They need PostgreSQL and Redis running and the migrations applied. Each test runs in a transaction that is rolled back, so the development database stays clean.

```bash
.venv/bin/python -m pytest
.venv/bin/ruff check .
```

```powershell
.\.venv\Scripts\python -m pytest
.\.venv\Scripts\ruff check .
```

If PostgreSQL is unreachable, the test run stops after a few seconds with a clear message instead of hanging.

### Business rules

- Real publishing is disabled: moving a job to `published` returns `409 Conflict`.
- A job linked to a source without verified, current `Rights` cannot move to `analyzing`, `editing`, `approved` or `scheduled`: `409 Conflict` and a `warning` in `system_logs`.

## 4. Dashboard (React + TypeScript + Vite + Tailwind CSS)

From the repository root:

```bash
cd dashboard
npm install
npm run dev
```

The commands are the same in PowerShell. The API must be running to see data. Open <http://127.0.0.1:5173>. Vite listens only on `127.0.0.1:5173` with `strictPort`: if the port is busy it fails instead of moving, because the backend CORS only allows `5173`. Stop with `Ctrl+C`.

Type-check and production build:

```bash
npx tsc --noEmit
npm run build
```

| Route | View |
| --- | --- |
| `/` | Overview: KPIs, services and latest logs |
| `/channels` | Channels: search, filters, create/edit/archive |
| `/sources` | Sources and authorizations (Rights) |
| `/clips` | Clips: create candidates, render, 9:16 preview, approve/reject |
| `/jobs` | Jobs: detail, simulate and status changes |
| `/settings` | Public configuration, media engine and integration status |
| `/status` | Live health and `system_logs` |

## 5. Daily workflow (four terminals with `arq`; three with `background`)

```bash
docker compose --env-file .env -f infrastructure/docker-compose.yml up -d
cd backend && .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
cd backend && .venv/bin/arq app.worker.WorkerSettings
cd dashboard && npm run dev
```

```powershell
docker compose --env-file .env -f infrastructure/docker-compose.yml up -d
cd backend; .\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
cd backend; .\.venv\Scripts\arq.exe app.worker.WorkerSettings
cd dashboard; npm run dev
```

Run the last three lines each in their own terminal.

## Connect Claude Desktop or Claude Code (MCP)

The local MCP server (`app/mcp_server.py`) lets an AI client inspect CLIP FACTORY and propose clips. It uses the `stdio` transport: **the client launches it as a child process and it opens no port**. This guide does not modify your client configuration: you copy the block yourself.

### Requirements

- Docker running (PostgreSQL and Redis) and `.env` created (sections 1 and 2).
- The backend installed with `pip install -e ".[dev]"` (section 3). It includes the `mcp` SDK and makes the `app` package importable from any folder, so no `cwd` is needed.
- `JOB_DISPATCHER_MODE=arq` and the **ARQ worker** running so `enqueue_transcription` and `enqueue_clip_render` make progress. With `background`, those two tools are rejected.
- Migrations applied (`alembic upgrade head`).

### Configuration file location

| OS | Claude Desktop config file |
| --- | --- |
| Windows | `%APPDATA%\Claude\claude_desktop_config.json` |
| macOS | `~/Library/Application Support/Claude/claude_desktop_config.json` |
| Linux | `~/.config/Claude/claude_desktop_config.json` (Claude Desktop has no official Linux build; use Claude Code or the client of your choice) |

In Claude Desktop you can also open it from *Settings → Developer → Edit Config*. For Claude Code, put the same `mcpServers` block in a `.mcp.json` file at the project root, or register the server with `claude mcp add`.

### JSON block

Add `clip-factory` inside `mcpServers`. Replace the path with the absolute path of your repository.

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

Windows (JSON requires **doubled** backslashes):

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

If the file already has other servers, add only the `"clip-factory": { ... }` entry inside `mcpServers` and keep the rest. To get the exact interpreter path, from the repository root:

```bash
realpath backend/.venv/bin/python
```

```powershell
(Resolve-Path .\backend\.venv\Scripts\python.exe).Path
```

Quit Claude Desktop **completely** (also from the system tray) and reopen it. The `clip-factory` server should appear with its 11 tools. To test it, ask: "Use `get_system_overview` and tell me how the system is doing."

### Available tools

| Tool | Type | What it does |
| --- | --- | --- |
| `get_system_overview` | read | Health, channels, sources, jobs, clips and latest logs |
| `list_channels(status, platform)` | read | Channels, with optional filters |
| `list_sources(status)` | read | Sources with their effective authorization (Rights) |
| `list_transcripts(source_id)` | read | Transcript summaries (without the full text) |
| `get_transcript(transcript_id)` | read | Full text and `{start, end, text}` segments so the agent can spot moments |
| `list_clips(status, source_id, channel_id)` | read | Clips, with optional filters |
| `list_jobs(status)` | read | Processing jobs |
| `list_recent_logs(limit, level)` | read | Latest audit log entries (max 100) |
| `propose_clip_candidate(...)` | write | Creates a clip that is **always `candidate`**; validates timing and the link to the transcript |
| `enqueue_transcription(source_id, channel_id, language)` | write | Enqueues local transcription (same rights guard as the API) |
| `enqueue_clip_render(clip_id)` | write | Enqueues the 9:16 render; the clip always ends in `review` |

### Safety limits (not configurable)

The MCP server **offers no tool** to approve clips, publish, create/edit/revoke `Rights`, delete records, or read or write arbitrary files. Approving and managing rights are human decisions, made in the dashboard. In addition:

- Every operation goes through `backend/app/services/` (same validations and same rights and platform guard as the API): if rights are missing or the platform is not allowed, the tool returns a clear error and **enqueues nothing**.
- Writes and blocks are recorded in `system_logs` with `component="mcp"` (events `mcp.clip_proposed`, `mcp.transcription_enqueued`, `mcp.clip_render_enqueued`, `mcp.*_blocked` and `mcp.*_failed`). Reads are not audited. Look at them in the dashboard (`/status`, component filter `mcp`) or at `http://127.0.0.1:8000/api/v1/logs?component=mcp`.
- Responses contain only non-sensitive data: paths relative to `storage/`, no passwords or system paths.

### MCP troubleshooting

- **The client shows the server as disconnected:** check the client log (Claude Desktop: `%APPDATA%\Claude\logs\mcp-server-clip-factory.log` on Windows, `~/Library/Logs/Claude/mcp-server-clip-factory.log` on macOS). The usual causes are a wrong `command` path (undoubled backslashes on Windows) or a missing `.env`.
- **Tools return connection errors:** Docker (PostgreSQL and Redis) is not running, or the migrations are missing.
- **`enqueue_*` says it requires `JOB_DISPATCHER_MODE=arq`:** change it in `.env` and restart the client (the server reads its configuration at startup).
- **A queued job does not advance:** the ARQ worker is not running (section 3).
- **Test the server by hand:** from `backend/`, run `.venv/bin/python -m app.mcp_server` (Windows: `.\.venv\Scripts\python -m app.mcp_server`). It starts and waits for messages on standard input; it writes only to `stderr`. Quit with `Ctrl+C`.

## Reset the development database

This deletes **all data** in PostgreSQL and Redis (the volumes) and leaves the system as freshly installed, with the demo data. From the repository root:

```bash
docker compose --env-file .env -f infrastructure/docker-compose.yml down -v
docker compose --env-file .env -f infrastructure/docker-compose.yml up -d
```

Wait until both services are `healthy` (`ps`), then, from `backend/`:

```bash
.venv/bin/alembic upgrade head
.venv/bin/python -m app.seed
```

```powershell
.\.venv\Scripts\alembic upgrade head
.\.venv\Scripts\python -m app.seed
```

## Troubleshooting

### Docker is not running (or WSL2 on Windows)

Symptom: `docker compose` fails with `failed to connect to the docker API` or `The system cannot find the file specified (dockerDesktopLinuxEngine)`.

1. Open **Docker Desktop** (Linux: `sudo systemctl start docker`) and wait for *Engine running*.
2. Check that the engine responds:

```bash
docker info
```

3. On Windows, if WSL2 does not start, update and restart it, then reopen Docker Desktop:

```powershell
wsl --update
wsl --shutdown
```

If `wsl --status` says WSL2 is not enabled, turn on *Virtual Machine Platform* and *Windows Subsystem for Linux* in *Turn Windows features on or off* and reboot.

### `python` opens the Microsoft Store or is not found (Windows)

Windows ships aliases that redirect `python` to the Store. Disable them in *Settings → Apps → Advanced app settings → App execution aliases* (turn off `python.exe` and `python3.exe`), or use the `py` launcher with an explicit version:

```powershell
py -3.12 -m venv .venv
```

Check with `python --version` (must be 3.12 or newer). The commands in this guide call `.\.venv\Scripts\python` directly, so you do **not** need to activate the virtual environment or change the PowerShell execution policy.

### Port 5173 or 8000 already in use

Vite (`5173`) uses `strictPort` and fails with `Port 5173 is already in use` instead of switching; uvicorn shows a `bind` error on `8000`. Find the process and close it:

```bash
lsof -i :5173
kill <PID>
```

```powershell
netstat -ano | findstr :5173
Stop-Process -Id <PID>
```

Replace `<PID>` with the process id. Repeat with `:8000` if needed. **Do not change the dashboard port**: the backend CORS only allows `http://127.0.0.1:5173` and `http://localhost:5173` (set in `CORS_ORIGINS` in `.env`).

If the conflict is with `5432` (PostgreSQL) or `6379` (Redis) from another local install, change `POSTGRES_PORT` or `REDIS_PORT` in `.env` and restart the containers and the API.

### PostgreSQL password rejected

PostgreSQL fixes the password when the volume is first created. If you change `POSTGRES_PASSWORD` in `.env` afterwards, the API fails with `password authentication failed`. Restore the previous value or reset the database (section above).

### A job stays in `analyzing`, or Simulate answers `503`

- **Stays in `analyzing`:** the mode is `arq` and the worker is not running. Start it (section 3); the queued job is processed as soon as it connects.
- **`503 Service Unavailable` on simulate:** the API could not enqueue because Redis does not answer (usually Docker is stopped). The job is left in `error`; start the containers and retry by moving it from `error` to `received` in `/jobs`.
- **To run without a worker,** set `JOB_DISPATCHER_MODE=background` in `.env` and restart the API.

### Transcription fails: FFmpeg, CUDA or model

- **`ffmpeg is not installed or is not on the PATH`:** install it (FFmpeg section) and **restart the worker from a new terminal**: an already-open process keeps the old `PATH`. Or set `FFMPEG_BIN`/`FFPROBE_BIN` to the full path.
- **It uses CPU although you have a GPU:** check that you installed the `cuda` extra and that `nvidia-smi` works. Run a transcription and look in the worker log for the line `transcription attempt failed device=cuda`. With `WHISPER_DEVICE=cuda` (instead of `auto`) the CUDA error is shown instead of falling back to CPU.
- **`No speech detected in the audio`:** the file has no speech (or is silent); the job ends in `error`.
- **Slow model download or a *symlinks* warning:** normal the first time; the Hugging Face warning about symbolic links on Windows is harmless (the backend already silences it).
- **VRAM:** `large-v3` needs more memory than most 8 GB GPUs have; use `small` or `medium`.

### A clip render fails or the video does not play

- **The clip ends in `error`:** open the job in `/jobs` and read `error_message`. Typical causes: FFmpeg is not on the worker's `PATH` (restart it from a new terminal), the clip start or end exceeds the video duration, or the source has no video track.
- **It does not use the GPU:** with `FFMPEG_VIDEO_ENCODER=auto` it falls back to `libx264` if NVENC fails (for example without an NVIDIA driver). Check `encoder_used` in the job. With an explicit `h264_nvenc`, the NVENC error is shown instead of falling back.
- **Subtitles are not visible:** the clip needs a `transcript_id` from the same source with segments inside its range. Also check that `SUBTITLE_FONT` is installed.
- **The preview does not load:** check that the API is running and open `/api/v1/clips/<CLIP_ID>/media` directly; `404` means the clip has not been rendered yet.

### `Logging error` messages or `?` characters in the worker (Windows)

ARQ writes Unicode arrows in its logs; with output redirected to a file, Windows (cp1252) cannot encode them. `app/worker.py` already replaces those characters with `?` to avoid the error. If you see the warning in your own console, set `$env:PYTHONUTF8 = "1"` before starting the worker.

### Git `LF will be replaced by CRLF` warnings (Windows)

The repository has a `.gitattributes` that normalizes line endings to LF. If you cloned before it existed, run `git add --renormalize .` once. The warnings are harmless and do not indicate an error.
