# CLIP FACTORY

Plataforma **local-first** para convertir contenido propio o autorizado en clips verticales: registra canales, fuentes y permisos, transcribe con Whisper en tu GPU, renderiza clips 9:16 con FFmpeg y deja auditoría de cada decisión. Todo corre en tu equipo; ningún servicio escucha fuera de `127.0.0.1`.

> **Versión `v0.2.0` — Fase 2 (Local Media Pipeline y MCP).** Se construye sobre la base de `v0.1.0` (Fase 1: datos, derechos, API y dashboard). Claude Desktop puede consultar el sistema y proponer clips mediante un servidor **MCP local**, pero **nunca aprueba ni publica**.

## Principio esencial: derechos y cumplimiento

CLIP FACTORY solo trabaja con contenido **propio o con autorización documentada**. Esto no es una recomendación: el sistema lo impone.

- Cada `Source` se respalda con un registro de `Rights` (titular, evidencia, alcance, vigencia, plataformas permitidas, estado de verificación).
- Sin un permiso **verificado, vigente y con la plataforma del canal permitida**, la API responde `409 Conflict` (y registra un `warning` en `system_logs`) al avanzar un trabajo, transcribir, renderizar o aprobar un clip.
- **Todo clip renderizado queda en `review`.** Aprobarlo es una decisión humana, en el Dashboard.
- La **publicación real está deshabilitada**: pasar un trabajo a `published` responde `409 Conflict`.
- El servidor MCP **no puede** aprobar clips, publicar, gestionar `Rights`, borrar registros ni leer o escribir archivos arbitrarios.
- Todas las decisiones relevantes quedan en `system_logs`, sin secretos.

## Qué incluye v0.2.0

**Base (v0.1.0)**
- PostgreSQL 16 y Redis 7 con Docker Compose, ligados a `127.0.0.1`.
- Backend Python 3.12 + FastAPI bajo `/api/v1`, modelos SQLAlchemy 2.0, migraciones Alembic y datos demo idempotentes (`[DEMO]`).
- Reglas de negocio en `backend/app/services/`: derechos, máquina de estados de trabajos, almacenamiento seguro (anti *path traversal*, SHA-256) y auditoría.

**Fase 2 (v0.2.0)**
- **Worker ARQ sobre Redis**: los trabajos se encolan y los ejecuta un proceso aparte (`JOB_DISPATCHER_MODE=arq`; `background` conserva el modo sin worker para pruebas rápidas).
- **Transcripción local** con FFmpeg + faster-whisper: CUDA en GPU NVIDIA (`float16`, sin instalar el CUDA Toolkit) con respaldo a CPU. `POST /api/v1/sources/{id}/transcribe`.
- **Clip Engine**: render vertical 1080×1920 con FFmpeg `h264_nvenc` (respaldo a `libx264`), audio normalizado con `loudnorm` a 48 kHz y subtítulos quemados desde la transcripción. `POST /api/v1/clips/{id}/render`.
- **Dashboard** (React + TypeScript + Vite + Tailwind): 7 vistas — Overview, Channels, Sources (con Rights), **Clips** (candidatos, render, vista previa 9:16, aprobar/rechazar), Jobs, Settings y System Status.
- **Servidor MCP local** (`python -m app.mcp_server`, transporte `stdio`, sin puertos): 8 herramientas de lectura y 3 de escritura controlada, auditadas con `component="mcp"`. Ver [Conectar con Claude Desktop](docs/SETUP.md#conectar-clip-factory-con-claude-desktop-mcp).
- 33 endpoints REST y **193 pruebas** automatizadas.

## Fuera de alcance en v0.2.0

No están implementados y no deben darse por disponibles:

- Publicación real en plataformas (prohibida por diseño).
- Aprobación de clips o gestión de derechos desde Claude/MCP (solo humana, en el Dashboard).
- Selección automática de clips: Claude puede *proponer* candidatos, pero no hay detección automática.
- Integración con n8n y autenticación de usuarios (la API es local y no tiene login).
- Transcripciones y el modo del dispatcher no se muestran todavía en el dashboard.

El plan de la Fase 3 está en [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#9-hoja-de-ruta-fase-3).

## Inicio rápido (Windows 11, PowerShell)

Requisitos: Python 3.12+, Node.js 24+, Git y Docker Desktop con WSL2 (detalle y solución de problemas en [docs/SETUP.md](docs/SETUP.md)). Para transcribir y renderizar necesitas **FFmpeg** (`winget install --id Gyan.FFmpeg -e --scope user`, y abrir una terminal nueva) y, para usar la GPU, un controlador NVIDIA reciente (no hace falta el CUDA Toolkit); sin GPU todo funciona en CPU. Los pasos 3, 4 y 5 dejan procesos corriendo: usa una terminal por cada uno.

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

**4. Worker ARQ** (terminal 3, dentro de `backend/`). Ejecuta las transcripciones, los renders y las simulaciones; sin él, esos trabajos se quedan esperando. Si prefieres no usarlo, pon `JOB_DISPATCHER_MODE=background` en `.env` y salta este paso (el MCP exige el modo `arq`).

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
- Estado del sistema: <http://127.0.0.1:5173/status> (API, PostgreSQL, Redis y las 4 carpetas de storage deben salir en **OK**).
- Worker: en `/jobs`, abre un trabajo demo con permiso vigente, pulsa **Simular** y comprueba que llega a `candidate` (100 %). Esto cambia el estado de ese trabajo demo (para volver a empezar, resetea la base como indica [docs/SETUP.md](docs/SETUP.md)).

**7. (Opcional) Conecta Claude Desktop** por MCP: copia el bloque JSON de [docs/SETUP.md](docs/SETUP.md#conectar-clip-factory-con-claude-desktop-mcp) a tu `claude_desktop_config.json` y reinicia Claude Desktop. El servidor MCP lo lanza Claude Desktop; no hay que arrancarlo a mano.

## Detener todo

1. En las terminales de la API, del worker y del dashboard, pulsa `Ctrl+C`. (El servidor MCP se cierra solo al cerrar Claude Desktop.)
2. Desde la raíz del repositorio, detén los contenedores **sin borrar datos**:

```powershell
docker compose --env-file .env -f infrastructure/docker-compose.yml down
```

Los datos viven en los volúmenes `clip_factory_pgdata` y `clip_factory_redisdata`. No uses `-v` salvo que quieras borrarlos (ver *Resetear la base* en [docs/SETUP.md](docs/SETUP.md)).

## Pruebas y calidad

Las pruebas necesitan PostgreSQL y Redis en marcha. Cada prueba corre en una transacción que se revierte: no ensucian la base de desarrollo. FFmpeg y Whisper se simulan en ellas.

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
backend/          API FastAPI, worker ARQ y servidor MCP: app/{api,core,models,schemas,services}, alembic/, tests/
dashboard/        Frontend React + TypeScript + Vite + Tailwind
infrastructure/   docker-compose.yml (PostgreSQL 16 y Redis 7)
storage/          incoming, processing, completed, archive (contenido ignorado por Git)
docs/             ARCHITECTURE.md y SETUP.md
.env.example      Variables de entorno de ejemplo (sin secretos reales)
```

## Documentación

- [Arquitectura, decisiones (ADR), seguridad y hoja de ruta](docs/ARCHITECTURE.md)
- [Guía de configuración, MCP y solución de problemas](docs/SETUP.md)
