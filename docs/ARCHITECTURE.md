# Arquitectura – CLIP FACTORY `v0.2.0` (Fase 2 – Local Media Pipeline y MCP)

Este documento describe lo que **realmente está construido**: la base `v0.1.0` (Fase 1) y la Fase 2 completa (2.1: transcripciones y clips; 2.2: worker ARQ sobre Redis; 2.3: transcripción local con faster-whisper; 2.4: Clip Engine con FFmpeg/NVENC y vista `/clips`; 2.5: servidor MCP local), sus decisiones, sus límites conocidos y la hoja de ruta de la Fase 3.

## 1. Visión general

```
Navegador ──► Dashboard (React/Vite, 127.0.0.1:5173)
                  │  fetch /api/v1  (CORS: solo orígenes de CORS_ORIGINS)
                  ▼
              API FastAPI (127.0.0.1:8000)
                  │
   routers finos  │  app/api/v1/*        → traducen HTTP ⇄ llamadas a servicios
                  ▼
   lógica de negocio  app/services/*     → reglas, validaciones y auditoría
                  │
        ┌─────────┼───────────────┬─────────────────┐
        ▼         ▼               ▼                 ▼
   PostgreSQL 16  Redis 7    STORAGE_ROOT     JobDispatcher
   (Docker,       (Docker,   incoming/        ├─ arq: encola en Redis ─► Worker ARQ
   127.0.0.1)     health +   processing/      │   (app/worker.py, proceso aparte)
                  cola ARQ)  completed/       └─ background: BackgroundTasks
                             archive/             (pruebas rápidas y deterministas)
```

Backend, worker, servidor MCP y dashboard corren **nativos en Windows 11**; solo PostgreSQL y Redis corren en Docker Compose, ligados a `127.0.0.1`.

### Pipeline de la Fase 2

```
Claude Desktop ──stdio──► Servidor MCP (app/mcp_server.py)  ─┐   (11 herramientas; sin puertos)
Dashboard ──HTTP /api/v1─► API FastAPI                       ├─► app/services/*  (derechos, validación, auditoría)
                                                             ┘          │
                                                                        ▼ encola job_id en Redis (ARQ)
Fuente ─► Worker ARQ ─► run_transcribe_job:  ffmpeg (WAV 16 kHz mono) ─► faster-whisper (CUDA/CPU) ─► Transcript
                    └─► run_clip_render_job: srt + ffmpeg h264_nvenc 1080x1920 + loudnorm 48 kHz ─► completed/{clip}.mp4
                                                                        │
                                  Clip y trabajo en `review` ─► revisión HUMANA en /clips (aprobar / rechazar)
```

Las dos puertas de entrada (API y MCP) comparten los mismos servicios, por lo que las reglas de derechos y plataforma no dependen del cliente.

## 2. Stack

| Capa | Tecnología |
| --- | --- |
| API | Python 3.12, FastAPI, Pydantic v2, pydantic-settings |
| Datos | SQLAlchemy 2.0, psycopg 3, Alembic, PostgreSQL 16 |
| Cola de trabajos | ARQ 0.28 sobre Redis 7 (también usado por el health check). ARQ exige `redis-py` 5.x |
| Medios e IA local | FFmpeg/ffprobe (ejecutados con `shell=False`), faster-whisper (CTranslate2) con CUDA mediante las ruedas `nvidia-cublas-cu12`/`nvidia-cudnn-cu12` (sin CUDA Toolkit), NVENC (`h264_nvenc`) con respaldo a `libx264` |
| Integración con Claude | SDK oficial `mcp` 2.x (`MCPServer`, transporte `stdio`) |
| Dashboard | React 19, TypeScript, Vite, Tailwind CSS 4, react-router-dom, lucide-react |
| Calidad | pytest, httpx, ruff, `tsc --noEmit` |
| Infraestructura | Docker Compose (solo PostgreSQL y Redis) |

## 3. Decisiones de arquitectura (ADR)

### ADR-001: Entorno de ejecución

- **Decisión:** Backend (Python 3.12 + FastAPI) y frontend (React + TS + Vite) nativos en Windows 11. Docker Compose solo para PostgreSQL 16 y Redis 7 en `127.0.0.1`.
- **Consecuencias:** depuración simple, acceso directo al sistema de archivos local y —en la Fase 2— acceso nativo a la GPU y a herramientas de video sin atravesar contenedores. La infraestructura de datos queda aislada y reproducible.

### ADR-002: Despacho de trabajos desacoplado

- **Decisión:** `JobDispatcher` es una interfaz abstracta (`services/job_dispatcher.py`) con dos implementaciones seleccionables por `JOB_DISPATCHER_MODE`:
  - `arq` (por defecto, **Fase 2**): `ArqJobDispatcher` encola en Redis y un **worker ARQ dedicado** (`app/worker.py`) ejecuta el trabajo en otro proceso.
  - `background` (Fase 1): `BackgroundTaskJobDispatcher` sobre `BackgroundTasks` de FastAPI; se conserva para pruebas rápidas y deterministas y para correr sin worker.
- **Aplicación real:**
  - La dependencia `get_job_dispatcher` devuelve la implementación según el modo; las pruebas la sustituyen sin tocar la lógica.
  - `POST /jobs/{id}/simulate` valida **de forma síncrona** el estado y el guardián de derechos/plataforma (`received → analyzing`) *antes* de encolar, de modo que cualquier `409` responde al instante y nada incorrecto llega a la cola.
  - `ArqJobDispatcher` encola con `_job_id="clip-factory:{job_id}"`, lo que evita ejecuciones concurrentes duplicadas del mismo trabajo. Abre un pool por encolado (no queda ligado a un bucle de eventos cerrado). Si Redis no responde registra `job.enqueue_failed` (nivel `error`), devuelve `503 Service Unavailable` y deja el trabajo en `error` para que pueda reintentarse, en vez de atascado en `analyzing`.
  - El worker usa `max_jobs=2` (cargas locales de video/GPU sin saturar VRAM), `job_timeout=1800` s, `max_tries=2` y `keep_result=0` (si ARQ conservara el resultado rechazaría re-encolar el mismo `_job_id` durante una hora). Solo se conecta a Redis local.
  - Los handlers (`run_demo_simulation`, `run_transcribe_job`, `run_clip_render_job`) delegan en `services/job_runner.py`, que abre su **propia sesión** de PostgreSQL, registra inicio/fin/error en `system_logs` y nunca propaga excepciones. La simulación avanza 25 → 60 → 100 y deja el trabajo en `candidate` sin llamar a servicios externos. `run_transcribe_job` (etapa 2.3) y `run_clip_render_job` (etapa 2.4) son reales y están descritos en la sección 5. Si un trabajo no está en el estado esperado (o no existe), el runner lo omite con un `warning` en vez de fallar.
  - Los trabajos encolados mientras el worker está apagado quedan en Redis y se procesan al arrancarlo.
- **Consecuencias:** cambiar de ejecutor no afecta a `job_service`. Con `arq`, sin worker en marcha los trabajos simulados se quedan en `analyzing`.

### ADR-003: Lógica de negocio centralizada

- **Decisión:** toda la lógica vive en `backend/app/services/` y se expone bajo `/api/v1`, para reutilizarla en futuras integraciones MCP. `Rights` se relaciona 1:N con `Source`, y la auditoría queda indexada en `SystemLog`.
- **Aplicación real:** los routers son delgados (validan entrada y delegan). Los servicios reciben una `Session` y esquemas Pydantic, y lanzan errores de negocio (`NotFoundError` 404, `ConflictError` 409, `BusinessValidationError` 422) que un único manejador convierte en HTTP.

### ADR-004: Servidor MCP local y controlado

- **Decisión:** Claude Desktop se conecta mediante un servidor MCP **local por `stdio`** (`python -m app.mcp_server`), lanzado por el propio Claude Desktop como proceso hijo. No hay servidor HTTP ni puertos abiertos.
- **Por qué:** mantiene el principio local-first, evita exponer la API sin autenticación (limitación conocida) y reutiliza las reglas de ADR-003 en lugar de duplicarlas.
- **Límites duros (por diseño, no configurables):** el servidor no registra herramientas para aprobar clips, publicar, crear/editar/revocar `Rights`, borrar registros ni leer o escribir archivos arbitrarios. Un test verifica la lista exacta de herramientas y que ninguna combine esas capacidades. Aprobar y gestionar derechos son decisiones humanas, en el Dashboard.
- **Consecuencias:** Claude puede *proponer* trabajo (clips `candidate`, transcripciones, renders) y consultar el estado, pero toda decisión legal o editorial final queda en manos de una persona. Se usa `MCPServer` del SDK 2.x (en la 1.x se llamaba `FastMCP`).

### Decisiones técnicas aplicadas durante el desarrollo

| Decisión | Motivo |
| --- | --- |
| Enums guardados como `VARCHAR(32)` (no tipos nativos de PostgreSQL) | Añadir valores en el futuro sin migraciones de `ALTER TYPE`. |
| Contraseña como `SecretStr` + filtro de logging que enmascara mensajes con `password`, `secret`, `token` | Evitar fugas accidentales en logs y representaciones. |
| `API_HOST` solo puede ser `127.0.0.1`, `localhost` o `::1` (validado al arrancar) | Imposibilitar exponer la API a la red por configuración. |
| `Source.file_path` se guarda **relativo a `STORAGE_ROOT`**, en formato posix | Nunca exponer rutas absolutas del sistema; portabilidad. |
| Archivado **lógico** (`status="archived"` + `archived_at`), sin endpoints `DELETE` | Conservar trazabilidad y evidencia. |
| Bloqueo duro de derechos y de `published` en el servicio, no en la interfaz | Las reglas valen para cualquier cliente (dashboard, MCP, scripts). |
| Seed idempotente por clave natural (slug, `evidence_ref`, nombre, `demo_ref`) | Poder repetirlo sin duplicar datos. |
| Pruebas con transacción exterior + `SAVEPOINT` revertida al final | No ensuciar la base de desarrollo. |
| Fechas con zona horaria (`DateTime(timezone=True)`, API rechaza fechas sin zona) | Evitar ambigüedad en vigencias de permisos. |

## 4. Modelo de datos

Siete tablas, con UUID como clave primaria y timestamps con zona horaria. Migraciones: `0001_initial_schema` (5 tablas de la Fase 1) y `0002_add_transcripts_and_clips` (Fase 2, etapa 2.1).

```
rights 1 ────< N sources 1 ────< N processing_jobs >──── N 1 channels
                   │ 1                  │ 0..1                │ 0..1
                   ├────< N transcripts >┘                    │
                   └────< N clips >──────────────────────────┘   (clips también → transcripts y jobs)
                                                         system_logs (auditoría, sin FK)
```

| Tabla | Propósito | Campos clave |
| --- | --- | --- |
| `channels` | Canales de destino | `slug` (único), `platform` (`youtube_shorts`, `tiktok`, `instagram_reels`, `other`), `status` (`active`, `paused`, `archived`), `editorial_config` (JSONB), `is_demo`, `archived_at` |
| `rights` | Autorizaciones de uso | `holder_name`, `evidence_ref`, `scope`, `allowed_platforms` (JSONB), `commercial_use_allowed`, `valid_from`/`valid_until`, `verification_status` (`pending`, `verified`, `expired`, `revoked`, `ambiguous`) |
| `sources` | Material de origen | `source_type` (`local_file`, `creator_delivery`, `authorized_url`, `demo`), `file_path`, `sha256_checksum` (índice), `file_size_bytes`, `status` (`registered`, `verified`, `blocked`, `archived`), `rights_id` → `rights.id` (nullable, índice) |
| `processing_jobs` | Trabajos de procesamiento | `job_type`, `status` (10 estados), `priority`, `channel_id`, `source_id` (ambos nullable e indexados), `input_payload`/`output_payload` (JSONB), `progress` (CHECK 0–100), `error_message`, `started_at`, `completed_at` |
| `system_logs` | Auditoría | `level`, `event`, `component`, `entity_type`, `entity_id`, `message`, `metadata_json` (JSONB), `created_at`; índices en nivel, evento, componente, entidad y fecha |

Tablas de la Fase 2 (etapa 2.1):

| Tabla | Propósito | Campos clave |
| --- | --- | --- |
| `transcripts` | Transcripciones de una fuente | `source_id` (obligatorio), `job_id`, `language`, `model_name`, `full_text`, `segments` (JSONB: lista de `{start, end, text}`), `duration_seconds`, `status` (`pending`, `completed`, `failed`) |
| `clips` | Clips candidatos a publicar | `source_id` (obligatorio), `channel_id`, `transcript_id`, `job_id`, `title`, `start_sec`/`end_sec` (CHECK `start_sec >= 0` y `end_sec > start_sec`), `editorial_score` (CHECK 0–100), `output_path`/`subtitle_path` (relativas a `STORAGE_ROOT`), `aspect_ratio` (`9:16` por defecto), `status` (`candidate`, `rendering`, `review`, `approved`, `rejected`, `error`) |

Todas las tablas de negocio llevan `is_demo` para distinguir los datos de demostración.

## 5. Reglas de negocio

### Máquina de estados de trabajos

Definida explícitamente en `job_service.ALLOWED_TRANSITIONS`:

```
received → analyzing → candidate → editing → review → approved → scheduled → (published: BLOQUEADO)
   review → editing | scheduled → approved           (retrocesos permitidos)
   cualquier estado no terminal → rejected | error
   error → received (reintento) | rejected
   rejected y published son terminales
```

Cada transición actualiza `started_at`/`completed_at`/`progress`/`error_message` según corresponda y escribe una entrada en `system_logs`.

### Control de derechos (`is_rights_valid`)

Un permiso es válido solo si `verification_status == verified` y la fecha actual está dentro de `valid_from`/`valid_until`. Se rechaza con motivo explícito si el permiso falta, está `pending`, `expired`, `revoked`, `ambiguous`, aún no vigente o vencido por fecha. Una fuente `blocked` o `archived` tampoco está autorizada.

Las transiciones a `analyzing`, `editing`, `approved` y `scheduled` de un trabajo con fuente exigen esa autorización; si falla: `409 Conflict` y un `warning` persistido en `system_logs`.

**Plataforma (desde la etapa 2.1):** cuando la operación involucra una fuente y un canal, además se exige que `channel.platform` esté en `rights.allowed_platforms` (si la lista no está vacía). Aplica a las mismas transiciones de trabajos y a la aprobación de un clip (`status → approved`, que además exige permiso verificado y vigente). Un clip se evalúa con el canal resultante de la misma petición, sin persistir cambios si se bloquea.

### Bloqueo de publicación (Fase 1)

Pasar un trabajo a `published` devuelve siempre `409 Conflict` (se comprueba antes que cualquier otra regla) y registra el evento `job.publish_blocked`.

### Almacenamiento seguro (`services/storage.py`)

`resolve_in_storage` resuelve con `Path.resolve()` y exige que el resultado quede estrictamente dentro de `STORAGE_ROOT`; rechaza rutas vacías, caracteres inválidos (`< > " | ? * :` en rutas relativas, NUL), `..` que escape y rutas absolutas externas. Calcula SHA-256 y tamaño por lectura en bloques, **sin copiar** el archivo, y detecta duplicados por checksum entre fuentes no archivadas.

### Transcripción local (etapa 2.3)

`POST /api/v1/sources/{id}/transcribe` valida de forma síncrona que la fuente tenga `file_path` con un archivo existente dentro de `STORAGE_ROOT` (`422`) y aplica el guardián de derechos (y de plataforma si hay `channel_id`, `409`). Crea un trabajo `transcribe` ya en `analyzing` y lo encola. El worker (`job_runner.execute_transcribe`) revalida los derechos al ejecutar y:

1. extrae el audio con `media_service.extract_audio_wav` (`ffmpeg -vn -ac 1 -ar 16000 -c:a pcm_s16le`) a `storage/processing/{job_id}.wav` (progreso 30);
2. transcribe con `transcription_service.transcribe_audio` (progreso 75). Con `WHISPER_DEVICE=auto` intenta CUDA (`float16`) y cae a CPU (`int8`) si falla; en Windows registra las carpetas `bin/` de las ruedas `nvidia-*` con `os.add_dll_directory`. El WAV se lee con `wave`/numpy y se pasa como arreglo, para no depender de la versión de PyAV;
3. guarda el `Transcript` y deja el trabajo en `candidate` (100 %) con `output_payload` (`transcript_id`, `device_used`, `language`, `segments_count`…). El WAV temporal se borra siempre (`finally`). Un audio sin voz deja el trabajo en `error`.

Un candado serializa las transcripciones dentro de cada proceso para no saturar la VRAM (8 GB en la RTX 4060).

### Clip Engine (etapa 2.4)

`POST /api/v1/clips/{id}/render` valida el clip, que la fuente tenga archivo (`422`) y el guardián de derechos y plataforma (`409`); crea un trabajo `clip_render` en `editing`, pone el clip en `rendering` y encola. Solo se re-renderizan clips en `candidate`, `review`, `rejected` o `error`. El worker (`job_runner.execute_clip_render`) revalida derechos al ejecutar y:

1. genera el `.srt` con `generate_clip_srt` (función pura: filtra los segmentos que se solapan con el clip, resta `start_sec` y recorta a la duración) o lo omite si no hay transcripción o segmentos en el rango (progreso 30);
2. renderiza con `clip_render_service.render_clip_video` (progreso 80): `scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920`, subtítulos quemados, `loudnorm=I=-14:TP=-1.5:LRA=11` y AAC 192 kbit/s a 48 kHz, MP4 con `+faststart`. Escribe en `storage/processing/{job_id}.mp4` y lo mueve de forma atómica a `storage/completed/{clip_id}.mp4`; el temporal se borra siempre. FFmpeg corre con `cwd=STORAGE_ROOT` y rutas **relativas con `/`**, lo que evita el problema de las rutas con unidad (`C:`) dentro del filtro `subtitles` en Windows;
3. codifica según `FFMPEG_VIDEO_ENCODER` (`auto`: NVENC y, si falla, `libx264 -preset fast -crf 20`);
4. deja el clip **y** el trabajo en `review` (100 %). **Nunca** pasa a `approved` ni `published`: la aprobación es humana (`PATCH /clips/{id}`) y vuelve a exigir permiso válido y plataforma permitida.

Si algo falla, el trabajo y el clip quedan en `error` con un mensaje sin rutas del sistema. `GET /api/v1/clips/{id}/media` sirve el MP4 (`FileResponse`, con `Range`) tras validar `output_path` con `storage.py`; responde `404` si aún no hay video.

### Servidor MCP (etapa 2.5)

`app/mcp_server.py` registra 11 herramientas con `MCPServer("clip-factory")` y las ejecuta siempre a través de `app/services/` con una sesión propia de SQLAlchemy:

| Tipo | Herramientas |
| --- | --- |
| Lectura (datos no sensibles) | `get_system_overview`, `list_channels`, `list_sources` (con autorización efectiva), `list_transcripts`, `get_transcript` (texto completo y segmentos), `list_clips`, `list_jobs`, `list_recent_logs` |
| Escritura controlada | `propose_clip_candidate` (siempre `candidate`; valida tiempos, la transcripción y su duración), `enqueue_transcription` y `enqueue_clip_render` (mismo servicio y mismo guardián de derechos/plataforma que `POST /sources/{id}/transcribe` y `POST /clips/{id}/render`) |

- **Auditoría:** las escrituras y los bloqueos quedan en `system_logs` con `component="mcp"` (`mcp.clip_proposed`, `mcp.transcription_enqueued`, `mcp.clip_render_enqueued`, `mcp.*_blocked` para `409` y `mcp.*_failed` para el resto). Las lecturas no se auditan, para no saturar el registro.
- **Errores:** los errores de negocio (`AppError`) y de validación se convierten en errores de herramienta con un mensaje claro; si faltan derechos o la plataforma no está permitida, no se encola nada.
- **Dispatcher:** el servidor exige `JOB_DISPATCHER_MODE=arq` (no tiene bucle de `BackgroundTasks`); en modo `background` rechaza las herramientas de encolado.
- **stdout reservado al protocolo:** en `stdio`, stdout es el canal JSON-RPC. El servidor configura el logging hacia `stderr` y no importa `app.main`; una prueba arranca el proceso real y comprueba que stdout queda vacío.

## 6. Seguridad y cumplimiento en v0.2

- **Red:** todo ligado a `127.0.0.1` (API, Vite, PostgreSQL y Redis en Docker). La API no se puede configurar para escuchar fuera de loopback.
- **CORS:** solo los orígenes de `CORS_ORIGINS`; sin credenciales.
- **Secretos:** ningún secreto real en el repositorio; `.env` está ignorado por Git y `.env.example` solo trae marcadores. `/api/v1/settings` y las respuestas de la API nunca incluyen contraseñas ni rutas absolutas del sistema.
- **Auditoría:** `record_log` sustituye por `[REDACTED]` el valor de cualquier clave que contenga `password`, `secret`, `token` o `key` antes de guardar.
- **Validación de entrada:** esquemas Pydantic estrictos (`extra="forbid"` en actualizaciones, plataformas permitidas validadas, fechas con zona, URLs `http(s)`).
- **Ejecución de herramientas externas:** FFmpeg y ffprobe se invocan solo con listas de argumentos y `shell=False`, con rutas validadas dentro de `STORAGE_ROOT`; la salida de error se resume sin rutas absolutas.
- **Servidor MCP:** transporte `stdio` (sin puertos), sin herramientas de aprobación, publicación, edición de `Rights`, borrado ni acceso a archivos arbitrarios; todo pasa por `app/services/` y se audita con `component="mcp"` (ADR-004). Sus respuestas solo incluyen datos no sensibles y rutas relativas a `storage/`.
- **Cumplimiento:** el sistema exige un `Rights` verificado y vigente para avanzar trabajos, transcribir, renderizar y aprobar clips, y no permite publicar. No sustituye la revisión legal de cada acuerdo.

## 7. Limitaciones conocidas

- **Sin autenticación ni autorización:** la API confía en el aislamiento por loopback, y el servidor MCP en que solo Claude Desktop (local) lo lanza. Debe resolverse antes de exponer cualquier integración remota (n8n, acceso desde otra máquina).
- **MCP:** las lecturas no se auditan; cada lista devuelve hasta 200 registros sin paginación; las herramientas de encolado exigen `JOB_DISPATCHER_MODE=arq` y el worker en marcha. Claude puede proponer clips candidatos pero no hay detección automática de momentos en el backend.
- **`commercial_use_allowed` es informativo.** Desde la etapa 2.1 el guardián **sí** valida `allowed_platforms`: si la lista no está vacía y la plataforma del canal no figura en ella, bloquea con `409` y registra un `warning` (`job.platform_blocked` / `clip.platform_blocked`). Una lista vacía significa «sin restricción».
- **Sin publicación ni selección automática de clips:** los candidatos se crean a mano; la publicación real sigue bloqueada por diseño.
- **Un único tipo de render:** vertical 9:16 con recorte central (`crop`) y un solo estilo de subtítulos; no hay reencuadre inteligente ni edición adicional.
- **Dependencias de la máquina:** FFmpeg debe estar instalado y en el `PATH` del worker; el modelo de Whisper se descarga la primera vez. La transcripción procesa un trabajo a la vez por proceso.
- **El worker ARQ debe estar en marcha** para que los trabajos encolados avancen (con `JOB_DISPATCHER_MODE=arq`). Si el worker se detiene en mitad de una ejecución, ese trabajo queda en `analyzing` hasta que se reintente a mano.
- **Sin `DELETE`:** solo archivado lógico; la limpieza de datos temporales requiere SQL.
- **Paginación básica:** `limit` (máx. 500) y `offset`, sin totales; el dashboard carga hasta 500 registros por lista. El dashboard muestra clips (`/clips`) pero aún no transcripciones ni el modo del dispatcher.
- **Sin máquina de estados completa para clips:** se protege el paso a `approved` (derechos y plataforma) y el render solo parte de ciertos estados; el resto de cambios vía `PATCH` es libre.
- **Dependencias del backend sin fijar** (`pyproject.toml` sin lockfile); ARQ obliga a `redis-py` 5.x. El dashboard sí fija versiones con `package-lock.json`.
- **Sin CI ni pruebas del dashboard:** la interfaz se verificó con `tsc`, el build y pruebas manuales; el backend tiene 193 pruebas automatizadas (FFmpeg y Whisper se simulan en ellas; la ejecución real se verificó a mano con NVENC y CUDA).
- **Sin política de retención** para `system_logs`.

## 8. Mapa de integración de la Fase 2 (resultado)

| Capacidad | Dónde se conecta | Enfoque |
| --- | --- | --- |
| **ARQ** ✅ *(etapa 2.2)* | `services/job_dispatcher.py` (`ArqJobDispatcher`), `app/worker.py`, `services/job_runner.py` | Hecho: encola solo el `job_id` en Redis y el worker abre su propia sesión y usa `job_service.transition_job`/`set_progress`, por lo que el control de derechos se mantiene. |
| **FFmpeg** ✅ *(etapas 2.3 y 2.4)* | `services/media_service.py`, `services/clip_render_service.py` | Hecho: extracción de audio y render 9:16 con NVENC, leyendo con `storage.resolve_in_storage`, escribiendo en `processing/` y publicando en `completed/`, con metadatos en `output_payload`. Proceso nativo de Windows (ADR-001). |
| **Whisper local (GPU RTX 4060)** ✅ *(etapa 2.3)* | `services/transcription_service.py` | Hecho: faster-whisper nativo en Windows con CUDA (`float16`) y respaldo a CPU. Con 8 GB de VRAM conviene `small` o `medium`; `large-v3` queda justo. Siguiente paso natural: selección automática de clips a partir de la transcripción. |
| **n8n** | Llamadas HTTP a `/api/v1` | Contenedor propio ligado a `127.0.0.1`. **Requiere antes** autenticación en la API (sección 7). Usaría los mismos endpoints, por lo que hereda las reglas de derechos. |
| **MCP** ✅ *(etapa 2.5)* | `app/mcp_server.py` | Hecho: 11 herramientas locales por `stdio` que invocan `backend/app/services/`, traducen `AppError` a errores de herramienta y auditan con `component="mcp"`. Es la razón de la ADR-003: las reglas no están en los routers. Límites duros en ADR-004. |
| **Publicación real** | `job_service.transition_job` | Hoy bloqueada por diseño. Habilitarla debe ser una decisión explícita (bandera de configuración, revisión humana previa y auditoría), nunca un efecto lateral de otra integración. |

## 9. Hoja de ruta (Fase 3)

Propuesta ordenada por dependencias; nada de esto está implementado en `v0.2.0`.

1. **Autenticación local de la API.** Prerrequisito de cualquier integración que salga del equipo (n8n, otra máquina). Opciones: token local por cabecera o usuarios con roles; el servidor MCP seguiría siendo local.
2. **Operación y calidad.** Fijar dependencias (lockfile del backend), CI (`ruff`, `pytest`, `tsc`, build), pruebas del dashboard, retención de `system_logs` y copias de seguridad de PostgreSQL.
3. **Dashboard completo del pipeline.** Ver y revisar transcripciones, editar el rango de un clip, aprobar por lote y mostrar la actividad `component="mcp"` y el modo del dispatcher.
4. **Selección asistida de clips.** Que Claude (vía MCP) o un servicio local puntúe momentos de la transcripción y proponga candidatos con `editorial_score`; siempre como `candidate`, sin saltarse la revisión humana.
5. **Render avanzado.** Reencuadre inteligente (seguimiento de rostro), estilos de subtítulos, subtítulos por palabra, otros formatos de aspecto y códecs; programación de GPU para varios trabajos a la vez.
6. **Reglas de derechos más finas.** Hacer cumplir también `commercial_use_allowed` y restricciones por canal; alertas de permisos próximos a vencer.
7. **n8n.** Automatizaciones locales sobre `/api/v1` (con autenticación), por ejemplo avisos cuando un clip llega a `review`.
8. **Publicación asistida (decisión explícita).** Solo con aprobación humana por clip, bandera de configuración, auditoría completa y revisión legal previa; hoy está bloqueada por diseño y nada la habilita de forma implícita.
