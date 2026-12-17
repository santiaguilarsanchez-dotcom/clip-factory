# Security Policy

## Security model (v0.2)

CLIP FACTORY v0.2 is a **local-first** tool and has **no authentication or authorization**.
The REST API, the local MCP server (stdio) and the dashboard all trust the loopback interface.

- Run it only on `127.0.0.1` / `localhost`. The backend refuses non-local `API_HOST` and
  `REDIS_HOST` values on purpose.
- **Never expose it directly to the internet** (port forwarding, a public reverse proxy, a tunnel,
  a `0.0.0.0` bind). Anyone who can reach the API can read and modify your data and queue
  FFmpeg/Whisper jobs.
- PostgreSQL and Redis in `infrastructure/docker-compose.yml` are published on `127.0.0.1` only.
  Keep it that way and set your own `POSTGRES_PASSWORD` in `.env` (never commit `.env`).
- If you need remote access, put authentication in front of it yourself; built-in auth is not
  planned for v0.2.

## Supported versions

Only the latest release on `main` receives fixes.

## Reporting a vulnerability

Please **do not open a public issue** for security problems.

Use GitHub's private reporting instead:
<https://github.com/santiaguilarsanchez-dotcom/clip-factory/security/advisories/new>

Include the affected version or commit, reproduction steps and the impact you observed. You can
expect an acknowledgement as soon as the maintainer can review it; fixes are published through a
GitHub Security Advisory once a patch is available.

## In scope

Path traversal out of `STORAGE_ROOT`, command injection through FFmpeg/ffprobe arguments,
bypassing the rights/platform guard, secrets leaking into logs or API responses, and anything that
corrupts the MCP stdio transport.

## Out of scope

Attacks that require exposing the service to an untrusted network (see the model above).
