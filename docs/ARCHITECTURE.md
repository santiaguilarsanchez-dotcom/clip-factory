# Arquitectura – CLIP FACTORY (Fase 1 – `v0.1.0` + Fase 2 en curso)

Este documento describe lo que **realmente está construido**: la base `v0.1.0` (Fase 1) y las etapas de la Fase 2 ya integradas (2.1: transcripciones y clips; 2.2: worker ARQ sobre Redis), sus decisiones, sus límites conocidos y los puntos donde se conectará el resto de la Fase 2.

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

Backend, worker y dashboard corren **nativos en Windows 11**; solo PostgreSQL y Redis corren en Docker Compose, ligados a `127.0.0.1`.

## 2. Stack

| Capa | Tecnología |
| --- | --- |
| API | Python 3.12, FastAPI, Pydantic v2, pydantic-settings |
| Datos | SQLAlchemy 2.0, psycopg 3, Alembic, PostgreSQL 16 |
| Cola de trabajos | ARQ 0.28 sobre Redis 7 (también usado por el health check). ARQ exige `redis-py` 5.x |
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
  - Los handlers (`run_demo_simulation`, `run_transcribe_job`, `run_clip_render_job`) delegan en `services/job_runner.py`, que abre su **propia sesión** de PostgreSQL, registra inicio/fin/error en `system_logs` y nunca propaga excepciones. La simulación avanza 25 → 60 → 100 y deja el trabajo en `candidate`; no llama a FFmpeg, Whisper ni a servicios externos. Los stubs de transcripción y render dejan el trabajo en `error` con el mensaje `Handler not implemented yet (scheduled for Stage 2.3/2.4)`.
  - Los trabajos encolados mientras el worker está apagado quedan en Redis y se procesan al arrancarlo.
- **Consecuencias:** cambiar de ejecutor no afecta a `job_service`. Con `arq`, sin worker en marcha los trabajos simulados se quedan en `analyzing`.

### ADR-003: Lógica de negocio centralizada

- **Decisión:** toda la lógica vive en `backend/app/services/` y se expone bajo `/api/v1`, para reutilizarla en futuras integraciones MCP. `Rights` se relaciona 1:N con `Source`, y la auditoría queda indexada en `SystemLog`.
- **Aplicación real:** los routers son delgados (validan entrada y delegan). Los servicios reciben una `Session` y esquemas Pydantic, y lanzan errores de negocio (`NotFoundError` 404, `ConflictError` 409, `BusinessValidationError` 422) que un único manejador convierte en HTTP.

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

## 6. Seguridad y cumplimiento en v0.1

- **Red:** todo ligado a `127.0.0.1` (API, Vite, PostgreSQL y Redis en Docker). La API no se puede configurar para escuchar fuera de loopback.
- **CORS:** solo los orígenes de `CORS_ORIGINS`; sin credenciales.
- **Secretos:** ningún secreto real en el repositorio; `.env` está ignorado por Git y `.env.example` solo trae marcadores. `/api/v1/settings` y las respuestas de la API nunca incluyen contraseñas ni rutas absolutas del sistema.
- **Auditoría:** `record_log` sustituye por `[REDACTED]` el valor de cualquier clave que contenga `password`, `secret`, `token` o `key` antes de guardar.
- **Validación de entrada:** esquemas Pydantic estrictos (`extra="forbid"` en actualizaciones, plataformas permitidas validadas, fechas con zona, URLs `http(s)`).
- **Cumplimiento:** el sistema exige un `Rights` verificado y vigente para avanzar trabajos y no permite publicar. No sustituye la revisión legal de cada acuerdo.

## 7. Limitaciones conocidas

- **Sin autenticación ni autorización:** la API confía en el aislamiento por loopback. Debe resolverse antes de exponer cualquier integración (n8n, MCP, acceso remoto).
- **`commercial_use_allowed` es informativo.** Desde la etapa 2.1 el guardián **sí** valida `allowed_platforms`: si la lista no está vacía y la plataforma del canal no figura en ella, bloquea con `409` y registra un `warning` (`job.platform_blocked` / `clip.platform_blocked`). Una lista vacía significa «sin restricción».
- **Sin procesamiento real:** no hay FFmpeg, Whisper ni publicación. La simulación solo mueve estados; los handlers de transcripción y render son stubs que terminan en `error`.
- **El worker ARQ debe estar en marcha** para que los trabajos encolados avancen (con `JOB_DISPATCHER_MODE=arq`). Si el worker se detiene en mitad de una ejecución, ese trabajo queda en `analyzing` hasta que se reintente a mano.
- **Sin `DELETE`:** solo archivado lógico; la limpieza de datos temporales requiere SQL.
- **Paginación básica:** `limit` (máx. 500) y `offset`, sin totales; el dashboard carga hasta 500 registros por lista. El dashboard aún no muestra transcripciones, clips ni el modo del dispatcher.
- **Sin máquina de estados para clips:** solo se protege el paso a `approved` (derechos y plataforma).
- **Dependencias del backend sin fijar** (`pyproject.toml` sin lockfile); ARQ obliga a `redis-py` 5.x. El dashboard sí fija versiones con `package-lock.json`.
- **Sin CI ni pruebas del dashboard:** la interfaz se verificó con `tsc`, el build y pruebas manuales; el backend tiene 87 pruebas automatizadas.
- **Sin política de retención** para `system_logs`.

## 8. Mapa de integración para la Fase 2

| Capacidad | Dónde se conecta | Enfoque |
| --- | --- | --- |
| **ARQ** ✅ *(etapa 2.2)* | `services/job_dispatcher.py` (`ArqJobDispatcher`), `app/worker.py`, `services/job_runner.py` | Hecho: encola solo el `job_id` en Redis y el worker abre su propia sesión y usa `job_service.transition_job`/`set_progress`, por lo que el control de derechos se mantiene. Pendiente: handlers reales de transcripción y render (stubs en `run_transcribe_job` y `run_clip_render_job`). |
| **FFmpeg** | Nuevo servicio en `services/` + `job_type="clip_render"` (ya existe en el enum) | Lee entradas con `storage.resolve_in_storage`, escribe en `processing/` y publica el resultado en `completed/`; guarda metadatos en `output_payload`. Se ejecuta como proceso nativo de Windows (ADR-001). |
| **Whisper local (GPU RTX 4060)** | Nuevo servicio + `job_type="transcribe"` (ya existe) | Ejecución nativa en Windows para aprovechar CUDA (la RTX 4060 suele traer 8 GB de VRAM, lo que condiciona el tamaño de modelo y la precisión). Transcripción como paso previo a la selección de clips; resultado en `output_payload`. |
| **n8n** | Llamadas HTTP a `/api/v1` | Contenedor propio ligado a `127.0.0.1`. **Requiere antes** autenticación en la API (sección 7). Usaría los mismos endpoints, por lo que hereda las reglas de derechos. |
| **MCP** | Herramientas que invocan directamente `backend/app/services/` | Cada herramienta envuelve una función de servicio (`create_job`, `transition_job`, etc.) y traduce `AppError` a respuestas de herramienta. Es la razón de la ADR-003: las reglas no están en los routers. |
| **Publicación real** | `job_service.transition_job` | Hoy bloqueada por diseño. Habilitarla debe ser una decisión explícita (bandera de configuración, revisión humana previa y auditoría), nunca un efecto lateral de otra integración. |
