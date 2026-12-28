# Architecture: CLIP FACTORY `v0.3.0` (Local Media Pipeline and MCP)

This document describes what is **actually built**: the `v0.1.0` base (data, rights, API and dashboard) and the full second phase (transcripts and clips; ARQ worker on Redis; local transcription with faster-whisper; Clip Engine with FFmpeg/NVENC and the `/clips` view; local MCP server), its decisions, its known limits and the roadmap.

## 1. Overview

```
Browser ──► Dashboard (React/Vite, 127.0.0.1:5173)
                │  fetch /api/v1  (CORS: only origins in CORS_ORIGINS)
                ▼
            FastAPI API (127.0.0.1:8000)
                │
 thin routers   │  app/api/v1/*        → translate HTTP <-> service calls
                ▼
 business logic    app/services/*      → rules, validation and auditing
                │
      ┌─────────┼───────────────┬─────────────────┐
      ▼         ▼               ▼                 ▼
 PostgreSQL 16  Redis 7    STORAGE_ROOT     JobDispatcher
 (Docker,       (Docker,   incoming/        ├─ arq: enqueues in Redis ─► ARQ worker
 127.0.0.1)     health +   processing/      │   (app/worker.py, separate process)
                ARQ queue) completed/       └─ background: BackgroundTasks
                           archive/             (quick, deterministic tests)
```

The backend, worker, MCP server and dashboard run **natively** on the host (Windows, macOS or Linux); only PostgreSQL and Redis run in Docker Compose, bound to `127.0.0.1`.

### Media pipeline

```
AI client ──stdio──► MCP server (app/mcp_server.py)       ─┐   (11 tools; no ports)
Dashboard ──HTTP /api/v1─► FastAPI API                     ├─► app/services/*  (rights, validation, audit)
                                                           ┘          │
                                                                      ▼ enqueues job_id in Redis (ARQ)
Source ─► ARQ worker ─► run_transcribe_job:  ffmpeg (16 kHz mono WAV) ─► faster-whisper (CUDA/CPU) ─► Transcript
                    └─► run_clip_render_job: srt + ffmpeg h264_nvenc 1080x1920 + loudnorm 48 kHz ─► completed/{clip}.mp4
                                                                      │
                                Clip and job in `review` ─► HUMAN review in /clips (approve / reject)
```

Both entry points (API and MCP) share the same services, so the rights and platform rules do not depend on the client.

## 2. Stack

| Layer | Technology |
| --- | --- |
| API | Python 3.12, FastAPI, Pydantic v2, pydantic-settings |
| Data | SQLAlchemy 2.0, psycopg 3, Alembic, PostgreSQL 16 |
| Job queue | ARQ 0.28 on Redis 7 (also used by the health check). ARQ requires `redis-py` 5.x |
| Media and local AI | FFmpeg/ffprobe (run with `shell=False`), faster-whisper (CTranslate2) with CUDA through the `nvidia-cublas-cu12`/`nvidia-cudnn-cu12` wheels (no CUDA Toolkit), NVENC (`h264_nvenc`) with a `libx264` fallback |
| AI integration | Official `mcp` 2.x SDK (`MCPServer`, `stdio` transport) |
| Dashboard | React 19, TypeScript, Vite, Tailwind CSS 4, react-router-dom, lucide-react |
| Quality | pytest, httpx, ruff, `tsc --noEmit`, GitHub Actions CI |
| Infrastructure | Docker Compose (PostgreSQL and Redis only) |

## 3. Architecture decisions (ADR)

### ADR-001: Runtime environment

- **Decision:** the backend (Python 3.12 + FastAPI) and the frontend (React + TS + Vite) run natively on the host. Docker Compose is used only for PostgreSQL 16 and Redis 7 on `127.0.0.1`.
- **Consequences:** simple debugging, direct access to the local file system and, for the media pipeline, native access to the GPU and video tools without going through containers. The data infrastructure stays isolated and reproducible.

### ADR-002: Decoupled job dispatch

- **Decision:** `JobDispatcher` is an abstract interface (`services/job_dispatcher.py`) with two implementations selected by `JOB_DISPATCHER_MODE`:
  - `arq` (default): `ArqJobDispatcher` enqueues in Redis and a **dedicated ARQ worker** (`app/worker.py`) runs the job in another process.
  - `background`: `BackgroundTaskJobDispatcher` on FastAPI `BackgroundTasks`; kept for quick, deterministic tests and for running without a worker.
- **In practice:**
  - The `get_job_dispatcher` dependency returns the implementation for the mode; tests replace it without touching the logic.
  - `POST /jobs/{id}/simulate` validates the state and the rights/platform guard (`received → analyzing`) **synchronously** *before* enqueuing, so any `409` answers immediately and nothing invalid reaches the queue.
  - `ArqJobDispatcher` enqueues with `_job_id="clip-factory:{job_id}"`, which prevents duplicate concurrent runs of the same job. It opens one pool per enqueue (so it is not tied to a closed event loop). If Redis does not answer it logs `job.enqueue_failed` (level `error`), returns `503 Service Unavailable` and leaves the job in `error` so it can be retried, instead of stuck in `analyzing`.
  - The worker uses `max_jobs=2` (local video/GPU workloads without saturating VRAM), `job_timeout=1800` s, `max_tries=2` and `keep_result=0` (if ARQ kept the result it would refuse to re-enqueue the same `_job_id` for an hour). It only connects to local Redis.
  - The handlers (`run_demo_simulation`, `run_transcribe_job`, `run_clip_render_job`) delegate to `services/job_runner.py`, which opens **its own** PostgreSQL session, records start/end/error in `system_logs` and never propagates exceptions. The simulation advances 25, 60, 100 and leaves the job in `candidate` without calling external services. `run_transcribe_job` and `run_clip_render_job` are real and described in section 5. If a job is not in the expected state (or does not exist), the runner skips it with a `warning` instead of failing.
  - Jobs enqueued while the worker is off stay in Redis and are processed when it starts.
- **Consequences:** changing the executor does not affect `job_service`. With `arq`, simulated jobs stay in `analyzing` while no worker is running.

### ADR-003: Centralized business logic

- **Decision:** all logic lives in `backend/app/services/` and is exposed under `/api/v1`, so other integrations (the MCP server) can reuse it. `Rights` relates 1:N to `Source`, and auditing is indexed in `SystemLog`.
- **In practice:** routers are thin (validate input and delegate). Services receive a `Session` and Pydantic schemas, and raise business errors (`NotFoundError` 404, `ConflictError` 409, `BusinessValidationError` 422) that a single handler turns into HTTP.

### ADR-004: Local, controlled MCP server

- **Decision:** AI clients connect through a **local `stdio` MCP server** (`python -m app.mcp_server`), launched by the client itself as a child process. There is no HTTP server and no open port.
- **Why:** it keeps the local-first principle, avoids exposing the unauthenticated API (a known limit) and reuses the ADR-003 rules instead of duplicating them.
- **Hard limits (by design, not configurable):** the server registers no tool to approve clips, publish, create/edit/revoke `Rights`, delete records, or read or write arbitrary files. A test checks the exact tool list and that none combines those capabilities. Approving and managing rights are human decisions, made in the dashboard.
- **Consequences:** the agent can *propose* work (`candidate` clips, transcriptions, renders) and query status, but every final legal or editorial decision stays with a person. It uses `MCPServer` from SDK 2.x (called `FastMCP` in 1.x).

### Technical decisions applied during development

| Decision | Reason |
| --- | --- |
| Enums stored as `VARCHAR(32)` (not native PostgreSQL types) | Add values later without `ALTER TYPE` migrations. |
| Password as `SecretStr` plus a logging filter that masks messages containing `password`, `secret`, `token` | Avoid accidental leaks in logs and representations. |
| `API_HOST` may only be `127.0.0.1`, `localhost` or `::1` (validated at startup) | Make it impossible to expose the API to the network by configuration. |
| `Source.file_path` stored **relative to `STORAGE_ROOT`**, in posix format | Never expose absolute system paths; portability. |
| **Logical** archiving (`status="archived"` + `archived_at`), no `DELETE` endpoints | Keep traceability and evidence. |
| Hard rights and `published` blocks in the service, not in the UI | The rules hold for any client (dashboard, MCP, scripts). |
| Idempotent seed by natural key (slug, `evidence_ref`, name, `demo_ref`) | Allow repeating it without duplicating data. |
| Tests with an outer transaction plus a `SAVEPOINT`, rolled back at the end | Keep the development database clean. |
| Timezone-aware dates (`DateTime(timezone=True)`, the API rejects naive dates) | Avoid ambiguity in rights validity windows. |
| Subtitle font and size validated against a strict pattern | Prevent filter injection into the FFmpeg `subtitles` filter. |

## 4. Data model

Seven tables, with UUID primary keys and timezone-aware timestamps. Migrations: `0001_initial_schema` (the 5 base tables) and `0002_add_transcripts_and_clips` (transcripts and clips).

```
rights 1 ────< N sources 1 ────< N processing_jobs >──── N 1 channels
                 │ 1                  │ 0..1                │ 0..1
                 ├────< N transcripts >┘                    │
                 └────< N clips >──────────────────────────┘   (clips also → transcripts and jobs)
                                                       system_logs (audit, no FK)
```

| Table | Purpose | Key fields |
| --- | --- | --- |
| `channels` | Target channels | `slug` (unique), `platform` (`youtube_shorts`, `tiktok`, `instagram_reels`, `other`), `status` (`active`, `paused`, `archived`), `editorial_config` (JSONB), `is_demo`, `archived_at` |
| `rights` | Usage authorizations | `holder_name`, `evidence_ref`, `scope`, `allowed_platforms` (JSONB), `commercial_use_allowed`, `valid_from`/`valid_until`, `verification_status` (`pending`, `verified`, `expired`, `revoked`, `ambiguous`) |
| `sources` | Source material | `source_type` (`local_file`, `creator_delivery`, `authorized_url`, `demo`), `file_path`, `sha256_checksum` (indexed), `file_size_bytes`, `status` (`registered`, `verified`, `blocked`, `archived`), `rights_id` → `rights.id` (nullable, indexed) |
| `processing_jobs` | Processing jobs | `job_type`, `status` (10 states), `priority`, `channel_id`, `source_id` (both nullable and indexed), `input_payload`/`output_payload` (JSONB), `progress` (CHECK 0-100), `error_message`, `started_at`, `completed_at` |
| `system_logs` | Audit | `level`, `event`, `component`, `entity_type`, `entity_id`, `message`, `metadata_json` (JSONB), `created_at`; indexes on level, event, component, entity and date |
| `transcripts` | Transcripts of a source | `source_id` (required), `job_id`, `language`, `model_name`, `full_text`, `segments` (JSONB: list of `{start, end, text}`), `duration_seconds`, `status` (`pending`, `completed`, `failed`) |
| `clips` | Candidate clips | `source_id` (required), `channel_id`, `transcript_id`, `job_id`, `title`, `start_sec`/`end_sec` (CHECK `start_sec >= 0` and `end_sec > start_sec`), `editorial_score` (CHECK 0-100), `output_path`/`subtitle_path` (relative to `STORAGE_ROOT`), `aspect_ratio` (`9:16` by default), `status` (`candidate`, `rendering`, `review`, `approved`, `rejected`, `error`) |

Every business table carries `is_demo` to tell demonstration data apart.

## 5. Business rules

### Job state machine

Defined explicitly in `job_service.ALLOWED_TRANSITIONS`:

```
received → analyzing → candidate → editing → review → approved → scheduled → (published: BLOCKED)
   review → editing | scheduled → approved           (backward moves allowed)
   any non-terminal state → rejected | error
   error → received (retry) | rejected
   rejected and published are terminal
```

Each transition updates `started_at`/`completed_at`/`progress`/`error_message` as appropriate and writes an entry to `system_logs`.

### Rights control (`is_rights_valid`)

A permission is valid only if `verification_status == verified` and the current date is inside `valid_from`/`valid_until`. It is rejected with an explicit reason if the permission is missing, `pending`, `expired`, `revoked`, `ambiguous`, not yet valid, or expired by date. A `blocked` or `archived` source is not authorized either.

Transitions to `analyzing`, `editing`, `approved` and `scheduled` of a job with a source require that authorization; if it fails: `409 Conflict` and a persisted `warning` in `system_logs`.

**Platform:** when an operation involves both a source and a channel, `channel.platform` must also be in `rights.allowed_platforms` (if the list is not empty). This applies to the same job transitions and to approving a clip (`status → approved`, which also requires verified, current rights). A clip is evaluated against the channel resulting from the same request, without persisting anything if it is blocked.

### Publishing block

Moving a job to `published` always returns `409 Conflict` (checked before any other rule) and records the `job.publish_blocked` event.

### Safe storage (`services/storage.py`)

`resolve_in_storage` resolves with `Path.resolve()` and requires the result to stay strictly inside `STORAGE_ROOT`; it rejects empty paths, invalid characters (`< > " | ? * :` in relative paths, NUL), `..` that escapes, and external absolute paths. It computes SHA-256 and size by chunked reads, **without copying** the file, and detects duplicates by checksum among non-archived sources.

### Local transcription

`POST /api/v1/sources/{id}/transcribe` synchronously validates that the source has a `file_path` with an existing file inside `STORAGE_ROOT` (`422`) and applies the rights guard (and the platform guard if there is a `channel_id`, `409`). It creates a `transcribe` job already in `analyzing` and enqueues it. The worker (`job_runner.execute_transcribe`) revalidates rights when it runs and:

1. extracts audio with `media_service.extract_audio_wav` (`ffmpeg -vn -ac 1 -ar 16000 -c:a pcm_s16le`) to `storage/processing/{job_id}.wav` (progress 30);
2. transcribes with `transcription_service.transcribe_audio` (progress 75). With `WHISPER_DEVICE=auto` it tries CUDA (`float16`) and falls back to CPU (`int8`) on failure; on Windows it registers the `bin/` folders of the `nvidia-*` wheels with `os.add_dll_directory`. The WAV is read with `wave`/numpy and passed as an array, so it does not depend on the PyAV version;
3. stores the `Transcript` and leaves the job in `candidate` (100 %) with an `output_payload` (`transcript_id`, `device_used`, `language`, `segments_count`...). The temporary WAV is always deleted (`finally`). Audio with no speech leaves the job in `error`.

A lock serializes transcriptions within each process so VRAM is not saturated.

### Clip Engine

`POST /api/v1/clips/{id}/render` validates the clip, that the source has a file (`422`) and the rights and platform guard (`409`); it creates a `clip_render` job in `editing`, sets the clip to `rendering` and enqueues. Only clips in `candidate`, `review`, `rejected` or `error` can be re-rendered. The worker (`job_runner.execute_clip_render`) revalidates rights when it runs and:

1. generates the subtitles with `generate_clip_subtitles` (`.ass` or `.srt` per `SUBTITLE_FORMAT`; it filters the segments overlapping the clip, subtracts `start_sec` and trims to the duration) or skips it if there is no transcript or no segments in range (progress 30);
2. renders with `clip_render_service.render_clip_video` (progress 80): `scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920`, burned-in subtitles (font and size from `SUBTITLE_FONT`/`SUBTITLE_FONT_SIZE`), `loudnorm=I=-14:TP=-1.5:LRA=11` and AAC 192 kbit/s at 48 kHz, MP4 with `+faststart`. It writes to `storage/processing/{job_id}.mp4` and atomically moves it to `storage/completed/{clip_id}.mp4`; the temporary file is always deleted. FFmpeg runs with `cwd=STORAGE_ROOT` and **relative paths with `/`**, which avoids the problem of drive-letter paths (`C:`) inside the `subtitles` filter on Windows;
3. encodes according to `FFMPEG_VIDEO_ENCODER` (`auto`: NVENC and, if it fails, `libx264 -preset fast -crf 20`);
4. leaves the clip **and** the job in `review` (100 %). It **never** moves to `approved` or `published`: approval is human (`PATCH /clips/{id}`) and again requires valid rights and an allowed platform.

If anything fails, the job and the clip end in `error` with a message that contains no system paths. `GET /api/v1/clips/{id}/media` serves the MP4 (`FileResponse`, with `Range`) after validating `output_path` with `storage.py`; it answers `404` if there is no video yet.

### MCP server

`app/mcp_server.py` registers 11 tools with `MCPServer("clip-factory")` and always runs them through `app/services/` with its own SQLAlchemy session:

| Type | Tools |
| --- | --- |
| Read (non-sensitive data) | `get_system_overview`, `list_channels`, `list_sources` (with effective authorization), `list_transcripts`, `get_transcript` (full text and segments), `list_clips`, `list_jobs`, `list_recent_logs` |
| Controlled write | `propose_clip_candidate` (always `candidate`; validates timing, the transcript and its duration), `enqueue_transcription` and `enqueue_clip_render` (same service and same rights/platform guard as `POST /sources/{id}/transcribe` and `POST /clips/{id}/render`) |

- **Auditing:** writes and blocks are recorded in `system_logs` with `component="mcp"` (`mcp.clip_proposed`, `mcp.transcription_enqueued`, `mcp.clip_render_enqueued`, `mcp.*_blocked` for `409` and `mcp.*_failed` for the rest). Reads are not audited, to avoid flooding the log.
- **Errors:** business (`AppError`) and validation errors become tool errors with a clear message; if rights are missing or the platform is not allowed, nothing is enqueued.
- **Dispatcher:** the server requires `JOB_DISPATCHER_MODE=arq` (it has no `BackgroundTasks` loop); in `background` mode it rejects the enqueue tools.
- **stdout reserved for the protocol:** over `stdio`, stdout is the JSON-RPC channel. The server sends logging to `stderr` and does not import `app.main`; a test starts the real process and checks that stdout stays empty.

## 6. Security and compliance

- **Network:** everything is bound to `127.0.0.1` (API, Vite, and PostgreSQL and Redis in Docker). The API cannot be configured to listen outside loopback.
- **CORS:** only the origins in `CORS_ORIGINS`; no credentials.
- **Secrets:** no real secret in the repository; `.env` is ignored by Git and `.env.example` only has placeholders. `/api/v1/settings` and API responses never include passwords or absolute system paths.
- **Auditing:** `record_log` replaces with `[REDACTED]` the value of any key containing `password`, `secret`, `token` or `key` before saving.
- **Input validation:** strict Pydantic schemas (`extra="forbid"` on updates, validated allowed platforms, timezone-aware dates, `http(s)` URLs).
- **External tool execution:** FFmpeg and ffprobe are invoked only with argument lists and `shell=False`, with paths validated inside `STORAGE_ROOT`; error output is summarized without absolute paths.
- **MCP server:** `stdio` transport (no ports), no tools for approval, publishing, `Rights` editing, deletion or arbitrary file access; everything goes through `app/services/` and is audited with `component="mcp"` (ADR-004). Its responses include only non-sensitive data and paths relative to `storage/`.
- **Compliance:** the system requires verified, current `Rights` to advance jobs, transcribe, render and approve clips, and does not allow publishing. It does not replace a legal review of each agreement.

See also [SECURITY.md](../SECURITY.md).

## 7. Known limitations

- **No authentication or authorization:** the API relies on loopback isolation, and the MCP server on the fact that only a local client launches it. This must be solved before exposing any remote integration (n8n, access from another machine).
- **MCP:** reads are not audited; each list returns up to 200 records without pagination; the enqueue tools require `JOB_DISPATCHER_MODE=arq` and a running worker. The agent can propose candidate clips but the backend has no automatic moment detection.
- **`commercial_use_allowed` is informational.** The guard **does** validate `allowed_platforms`: if the list is not empty and the channel platform is not in it, it blocks with `409` and records a `warning` (`job.platform_blocked` / `clip.platform_blocked`). An empty list means "no restriction".
- **No publishing or automatic clip selection:** candidates are created by hand; real publishing stays blocked by design.
- **A single render type:** vertical 9:16 with center crop and burned-in subtitles with three fixed `.ass` presets (or plain SRT); no smart reframing or extra editing.
- **Machine dependencies:** FFmpeg must be installed and on the worker's `PATH`; the Whisper model is downloaded on first use. Transcription processes one job at a time per process.
- **The ARQ worker must be running** for queued jobs to advance (with `JOB_DISPATCHER_MODE=arq`). If the worker stops mid-run, a sweep (at worker startup and every 5 minutes) moves jobs that are no longer queued and have been idle in `analyzing`/`editing` for `STALE_JOB_TIMEOUT_SECONDS` (default 1800) to `error`, and their `rendering` clip too; retrying them is still manual.
- **No `DELETE`:** only logical archiving; cleaning temporary data requires SQL.
- **Basic pagination:** `limit` (max 500) and `offset`, no totals; the dashboard loads up to 500 records per list. The dashboard shows clips (`/clips`) and transcripts.
- **No full state machine for clips:** the move to `approved` is protected (rights and platform) and rendering only starts from certain states; other changes through `PATCH` are free.
- **Backend dependencies are not pinned** (`pyproject.toml`, no lockfile); ARQ forces `redis-py` 5.x. The dashboard does pin versions with `package-lock.json`.
- **No dashboard tests:** the interface is verified with `tsc`, the build and manual testing. The backend has 237 automated tests (FFmpeg and Whisper are mocked in them; real execution was verified by hand with NVENC and CUDA). CI runs the backend checks and the dashboard build.
- **No retention policy** for `system_logs`.

## 8. Integration map

| Capability | Where it connects | Approach |
| --- | --- | --- |
| **ARQ** (done) | `services/job_dispatcher.py` (`ArqJobDispatcher`), `app/worker.py`, `services/job_runner.py` | Enqueues only the `job_id` in Redis; the worker opens its own session and uses `job_service.transition_job`/`set_progress`, so the rights control is preserved. |
| **FFmpeg** (done) | `services/media_service.py`, `services/clip_render_service.py` | Audio extraction and 9:16 render with NVENC (or `libx264`), reading through `storage.resolve_in_storage`, writing to `processing/` and publishing to `completed/`, with metadata in `output_payload`. Runs as a native process (ADR-001). |
| **Local Whisper** (done) | `services/transcription_service.py` | Native faster-whisper with CUDA (`float16`) and a CPU fallback. With 8 GB of VRAM, `small` or `medium` fit comfortably; `large-v3` is tight. |
| **n8n** | HTTP calls to `/api/v1` | Own container bound to `127.0.0.1`. **Requires** API authentication first (section 7). It would use the same endpoints, so it inherits the rights rules. |
| **MCP** (done) | `app/mcp_server.py` | 11 local tools over `stdio` that call `backend/app/services/`, translate `AppError` into tool errors and audit with `component="mcp"`. This is the reason for ADR-003: the rules are not in the routers. Hard limits in ADR-004. |
| **Real publishing** | `job_service.transition_job` | Blocked by design today. Enabling it must be an explicit decision (a configuration flag, prior human review and auditing), never a side effect of another integration. |

## 9. Roadmap

Ordered by dependencies; none of this is implemented in `v0.3.0`.

**Next (`v0.4.0`)**

1. Frontend test suite (Vitest + React Testing Library) for core dashboard flows.
2. Surface subtitle format and style presets in the dashboard `Settings` view.
3. Smart framing/crop options for 9:16 vertical renders.

**Later**

4. **Local API authentication.** A prerequisite for any integration that leaves the machine (n8n, another computer). Options: a local header token, or users with roles; the MCP server would stay local.
5. **Operations and quality.** Pin backend dependencies (lockfile), `system_logs` retention and PostgreSQL backups.
6. **Full pipeline dashboard.** Edit a clip range, batch approval, and show `component="mcp"` activity and the dispatcher mode.
7. **Assisted clip selection.** Let an AI client (via MCP) or a local service score moments in the transcript and propose candidates with `editorial_score`; always as `candidate`, never skipping human review.
8. **Advanced render.** Face-tracking reframing (beyond the `v0.4.0` framing options), word-level subtitles, other aspect ratios and codecs; GPU scheduling for several concurrent jobs.
9. **Finer rights rules.** Also enforce `commercial_use_allowed` and per-channel restrictions; alerts for permissions about to expire.
10. **n8n.** Local automations on `/api/v1` (with authentication), for example notifications when a clip reaches `review`.
11. **Assisted publishing (explicit decision).** Only with per-clip human approval, a configuration flag, full auditing and prior legal review; it is blocked by design today and nothing enables it implicitly.
