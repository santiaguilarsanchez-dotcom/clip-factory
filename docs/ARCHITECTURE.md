# Arquitectura – CLIP FACTORY v0.1.0 (Fase 1 – Core System)

Este documento describe lo que **realmente se construyó** en `v0.1.0`, las decisiones que lo sustentan, sus límites conocidos y los puntos donde se conectará la Fase 2.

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
   (Docker,       (Docker,   incoming/        (BackgroundTasks
   127.0.0.1)     solo       processing/       en Fase 1)
                  health)    completed/
                             archive/
```

Backend y dashboard corren **nativos en Windows 11**; solo PostgreSQL y Redis corren en Docker Compose, ligados a `127.0.0.1`.

## 2. Stack

| Capa | Tecnología |
| --- | --- |
| API | Python 3.12, FastAPI, Pydantic v2, pydantic-settings |
| Datos | SQLAlchemy 2.0, psycopg 3, Alembic, PostgreSQL 16 |
| Cola / caché | Redis 7 (en v0.1 solo para el health check) |
| Dashboard | React 19, TypeScript, Vite, Tailwind CSS 4, react-router-dom, lucide-react |
| Calidad | pytest, httpx, ruff, `tsc --noEmit` |
| Infraestructura | Docker Compose (solo PostgreSQL y Redis) |

## 3. Decisiones de arquitectura (ADR)

### ADR-001: Entorno de ejecución

- **Decisión:** Backend (Python 3.12 + FastAPI) y frontend (React + TS + Vite) nativos en Windows 11. Docker Compose solo para PostgreSQL 16 y Redis 7 en `127.0.0.1`.
- **Consecuencias:** depuración simple, acceso directo al sistema de archivos local y —en la Fase 2— acceso nativo a la GPU y a herramientas de video sin atravesar contenedores. La infraestructura de datos queda aislada y reproducible.

### ADR-002: Despacho de trabajos desacoplado

- **Decisión:** `JobDispatcher` es una interfaz abstracta (`services/job_dispatcher.py`). En Fase 1 se implementa con `BackgroundTaskJobDispatcher` sobre `BackgroundTasks` de FastAPI; ARQ o Celery lo reemplazarán en la Fase 2.
- **Aplicación real:** la implementación solo ejecuta una **simulación segura** (avanza el progreso y deja el trabajo en `candidate`); no llama a FFmpeg, Whisper ni a servicios externos. Se obtiene por la dependencia `get_job_dispatcher`, que las pruebas sustituyen sin tocar la lógica.
- **Consecuencias:** cambiar de ejecutor no afecta a `job_service`.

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

Cinco tablas, con UUID como clave primaria y timestamps con zona horaria. Migración inicial: `backend/alembic/versions/0001_initial_schema.py`.

```
rights 1 ────< N sources 1 ────< N processing_jobs >──── N 1 channels
                                                         system_logs (auditoría, sin FK)
```

| Tabla | Propósito | Campos clave |
| --- | --- | --- |
| `channels` | Canales de destino | `slug` (único), `platform` (`youtube_shorts`, `tiktok`, `instagram_reels`, `other`), `status` (`active`, `paused`, `archived`), `editorial_config` (JSONB), `is_demo`, `archived_at` |
| `rights` | Autorizaciones de uso | `holder_name`, `evidence_ref`, `scope`, `allowed_platforms` (JSONB), `commercial_use_allowed`, `valid_from`/`valid_until`, `verification_status` (`pending`, `verified`, `expired`, `revoked`, `ambiguous`) |
| `sources` | Material de origen | `source_type` (`local_file`, `creator_delivery`, `authorized_url`, `demo`), `file_path`, `sha256_checksum` (índice), `file_size_bytes`, `status` (`registered`, `verified`, `blocked`, `archived`), `rights_id` → `rights.id` (nullable, índice) |
| `processing_jobs` | Trabajos de procesamiento | `job_type`, `status` (10 estados), `priority`, `channel_id`, `source_id` (ambos nullable e indexados), `input_payload`/`output_payload` (JSONB), `progress` (CHECK 0–100), `error_message`, `started_at`, `completed_at` |
| `system_logs` | Auditoría | `level`, `event`, `component`, `entity_type`, `entity_id`, `message`, `metadata_json` (JSONB), `created_at`; índices en nivel, evento, componente, entidad y fecha |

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

## 7. Limitaciones conocidas de v0.1

- **Sin autenticación ni autorización:** la API confía en el aislamiento por loopback. Debe resolverse antes de exponer cualquier integración (n8n, MCP, acceso remoto).
- **`allowed_platforms` y `commercial_use_allowed` son informativos:** el guardián solo valida estado y vigencia; no los compara con la plataforma del canal.
- **Sin procesamiento real:** no hay FFmpeg, Whisper ni publicación. La simulación solo mueve estados.
- **`BackgroundTasks` no es duradero:** una simulación en curso se pierde si la API se reinicia (el trabajo queda en `analyzing`).
- **Redis solo se usa en el health check.**
- **Sin `DELETE`:** solo archivado lógico; la limpieza de datos temporales requiere SQL.
- **Paginación básica:** `limit` (máx. 500) y `offset`, sin totales; el dashboard carga hasta 500 registros por lista.
- **Dependencias del backend sin fijar** (`pyproject.toml` sin lockfile); el dashboard sí fija versiones con `package-lock.json`.
- **Sin CI ni pruebas del dashboard:** la interfaz se verificó con `tsc`, el build y pruebas manuales; la API tiene 52 pruebas automatizadas.
- **Una sola migración** (`0001`) y **sin política de retención** para `system_logs`.

## 8. Mapa de integración para la Fase 2

| Capacidad | Dónde se conecta | Enfoque |
| --- | --- | --- |
| **ARQ o Celery** | `services/job_dispatcher.py`; dependencia `get_job_dispatcher` | Nueva subclase de `JobDispatcher` que encola solo el `job_id` en Redis (ya presente en Compose). El worker abre su propia sesión con `SessionLocal` y usa `job_service.transition_job`/`set_progress`, de modo que el control de derechos se mantiene. Resuelve la pérdida de trabajos al reiniciar. |
| **FFmpeg** | Nuevo servicio en `services/` + `job_type="clip_render"` (ya existe en el enum) | Lee entradas con `storage.resolve_in_storage`, escribe en `processing/` y publica el resultado en `completed/`; guarda metadatos en `output_payload`. Se ejecuta como proceso nativo de Windows (ADR-001). |
| **Whisper local (GPU RTX 4060)** | Nuevo servicio + `job_type="transcribe"` (ya existe) | Ejecución nativa en Windows para aprovechar CUDA (la RTX 4060 suele traer 8 GB de VRAM, lo que condiciona el tamaño de modelo y la precisión). Transcripción como paso previo a la selección de clips; resultado en `output_payload`. |
| **n8n** | Llamadas HTTP a `/api/v1` | Contenedor propio ligado a `127.0.0.1`. **Requiere antes** autenticación en la API (sección 7). Usaría los mismos endpoints, por lo que hereda las reglas de derechos. |
| **MCP** | Herramientas que invocan directamente `backend/app/services/` | Cada herramienta envuelve una función de servicio (`create_job`, `transition_job`, etc.) y traduce `AppError` a respuestas de herramienta. Es la razón de la ADR-003: las reglas no están en los routers. |
| **Publicación real** | `job_service.transition_job` | Hoy bloqueada por diseño. Habilitarla debe ser una decisión explícita (bandera de configuración, revisión humana previa y auditoría), nunca un efecto lateral de otra integración. |
