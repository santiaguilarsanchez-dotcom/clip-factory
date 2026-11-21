# CLIP FACTORY

Plataforma **local-first** para gestionar el *clipping* de contenido propio o autorizado: registra canales, fuentes y permisos, controla el flujo de trabajos y deja auditoría de cada decisión. Todo corre en tu equipo; ningún servicio escucha fuera de `127.0.0.1`.

> **Versión publicada: `v0.1.0` — Fase 1 (Core System)**: datos, reglas de derechos, API y dashboard. La **Fase 2 está en curso** sobre esa base (transcripciones y clips, worker ARQ). Todavía **no procesa video**.

## Principio esencial: derechos y cumplimiento

CLIP FACTORY solo trabaja con contenido **propio o con autorización documentada**. Esto no es una recomendación: el sistema lo impone.

- Cada `Source` se respalda con un registro de `Rights` (titular, evidencia, alcance, vigencia, estado de verificación).
- Un trabajo ligado a una fuente **sin permiso verificado y vigente** no puede pasar a `analyzing`, `editing`, `approved` ni `scheduled`: la API responde `409 Conflict` y registra un `warning` en `system_logs`.
- La **publicación real está deshabilitada** en la Fase 1: cualquier intento de pasar un trabajo a `published` responde `409 Conflict`.
- Todas las decisiones relevantes quedan en `system_logs`, sin secretos.

## Qué incluye v0.1.0

- **Infraestructura local**: PostgreSQL 16 y Redis 7 con Docker Compose, ligados a `127.0.0.1`.
- **Backend** (Python 3.12 + FastAPI): 23 endpoints bajo `/api/v1` para canales, derechos, fuentes, trabajos, logs, resumen, configuración pública y salud; modelos SQLAlchemy 2.0 y migración Alembic.
- **Reglas de negocio** en `backend/app/services/`: control de derechos, máquina de estados de trabajos, bloqueo de publicación, almacenamiento seguro (anti *path traversal*, SHA-256) y auditoría.
- **Dashboard** (React + TypeScript + Vite + Tailwind CSS): 6 vistas — Overview, Channels, Sources (con Rights), Jobs, Settings y System Status.
- **Datos demo** idempotentes (`[DEMO]`) y **52 pruebas** automatizadas, incluida una prueba de flujo completo.

### Avances de la Fase 2 (posteriores al tag `v0.1.0`)

- **Transcripciones y clips**: tablas `transcripts` y `clips` (migración `0002`) y sus endpoints (30 en total).
- **Guardián de plataforma**: además de permiso verificado y vigente, la plataforma del canal debe figurar en `allowed_platforms` del acuerdo de derechos.
- **Worker asíncrono con ARQ sobre Redis**: los trabajos se encolan en Redis y los ejecuta un proceso aparte. `JOB_DISPATCHER_MODE=background` conserva el modo sin worker para pruebas rápidas.
- **Transcripción local** con FFmpeg y faster-whisper (CUDA en GPU NVIDIA, con respaldo a CPU): `POST /api/v1/sources/{id}/transcribe`.
- **Clip Engine**: render vertical 1080×1920 con FFmpeg (NVENC `h264_nvenc`, con respaldo a `libx264`), audio normalizado y subtítulos quemados desde la transcripción: `POST /api/v1/clips/{id}/render`. Todo clip renderizado queda en `review`; aprobarlo exige permiso válido y plataforma permitida.
- **Vista Clips** en el dashboard (`/clips`): crear candidatos, renderizar, vista previa 9:16 y aprobar/rechazar.
- Ahora son **33 endpoints** y **167 pruebas** automatizadas.

## Fuera de alcance por ahora

No están implementados y no deben darse por disponibles:

- Publicación real en plataformas (sigue prohibida).
- Servidor MCP (Etapa 2.5) e integración con n8n.
- Autenticación de usuarios: la API es de uso local y no tiene login.
- Selección automática de clips (los candidatos se crean a mano).
- Transcripciones y el modo del dispatcher no se muestran todavía en el dashboard.

El plan de evolución está en [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#8-mapa-de-integración-para-la-fase-2).

## Inicio rápido (Windows 11, PowerShell)

Requisitos: Python 3.12+, Node.js 24+, Git y Docker Desktop con WSL2 (detalle y solución de problemas en [docs/SETUP.md](docs/SETUP.md)). Para transcribir y renderizar clips también necesitas **FFmpeg** (`winget install --id Gyan.FFmpeg -e --scope user`, en una terminal nueva) y, para usar la GPU, un controlador NVIDIA reciente (no hace falta el CUDA Toolkit); sin GPU todo funciona en CPU. Los pasos 3, 4 y 5 dejan procesos corriendo, así que usa una terminal por cada uno.

**1. Infraestructura (Docker Compose)** — desde la raíz del repositorio:

```powershell
Copy-Item .env.example .env
```

```powershell
docker compose --env-file .env -f infrastructure/docker-compose.yml up -d
```

Comprueba que PostgreSQL y Redis aparezcan `healthy`:

```powershell
docker compose --env-file .env -f infrastructure/docker-compose.yml ps
```

**2. Backend: entorno, migraciones y datos demo:**

```powershell
cd backend
```

```powershell
python -m venv .venv
```

```powershell
.\.venv\Scripts\python -m pip install -e ".[dev,cuda]"
```

```powershell
.\.venv\Scripts\alembic upgrade head
```

```powershell
.\.venv\Scripts\python -m app.seed
```

**3. API FastAPI** en `127.0.0.1:8000` (terminal 2, dentro de `backend/`):

```powershell
.\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

**4. Worker ARQ** (terminal 3, dentro de `backend/`). Ejecuta los trabajos encolados en Redis; sin él, **Simular** deja los trabajos en `analyzing`. Si prefieres no usarlo, pon `JOB_DISPATCHER_MODE=background` en `.env` y salta este paso.

```powershell
.\.venv\Scripts\arq.exe app.worker.WorkerSettings
```

**5. Dashboard** en `127.0.0.1:5173` (terminal 4, desde la raíz):

```powershell
cd dashboard
```

```powershell
npm install
```

```powershell
npm run dev
```

**6. Verifica:**

- API y documentación interactiva: <http://127.0.0.1:8000/docs>
- Estado del sistema en el dashboard: <http://127.0.0.1:5173/status> (API, PostgreSQL, Redis y las 4 carpetas de storage deben salir en **OK**).
- Worker: en `/jobs`, abre un trabajo demo con permiso vigente, pulsa **Simular** y comprueba que llega a `candidate` (100 %). Esto cambia el estado de ese trabajo demo (para volver a empezar, resetea la base como indica [docs/SETUP.md](docs/SETUP.md)).

## Detener todo

1. En las terminales de la API, del worker y del dashboard, pulsa `Ctrl+C`.
2. Desde la raíz del repositorio, detén los contenedores **sin borrar datos**:

```powershell
docker compose --env-file .env -f infrastructure/docker-compose.yml down
```

Los datos viven en los volúmenes `clip_factory_pgdata` y `clip_factory_redisdata`. No uses `-v` salvo que quieras borrarlos (ver *Resetear la base* en [docs/SETUP.md](docs/SETUP.md)).

## Pruebas y calidad

Las pruebas necesitan PostgreSQL y Redis en marcha. Cada prueba corre en una transacción que se revierte: no ensucian la base de desarrollo.

Desde `backend/`:

```powershell
.\.venv\Scripts\python -m pytest
```

```powershell
.\.venv\Scripts\ruff check .
```

Desde `dashboard/`:

```powershell
npx tsc --noEmit
```

```powershell
npm run build
```

## Estructura del repositorio

```
backend/          API FastAPI: app/{api,core,models,schemas,services}, alembic/, tests/
dashboard/        Frontend React + TypeScript + Vite + Tailwind
infrastructure/   docker-compose.yml (PostgreSQL 16 y Redis 7)
storage/          incoming, processing, completed, archive (contenido ignorado por Git)
docs/             ARCHITECTURE.md y SETUP.md
.env.example      Variables de entorno de ejemplo (sin secretos reales)
```

## Documentación

- [Arquitectura, decisiones (ADR), seguridad y hoja de ruta](docs/ARCHITECTURE.md)
- [Guía de configuración y solución de problemas](docs/SETUP.md)
