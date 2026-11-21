# Configuración – CLIP FACTORY v0.2.0

Guía reproducible para Windows 11 (PowerShell). Todos los comandos asumen que partes de la **raíz del repositorio** salvo que se indique otra carpeta.

## Prerrequisitos

| Herramienta | Versión | Comprobar con |
| --- | --- | --- |
| Python | 3.12 o superior | `python --version` |
| Node.js | 24 o superior | `node --version` |
| Git | cualquiera reciente | `git --version` |
| Docker Desktop (WSL2 habilitado) | cualquiera reciente | `docker --version` |

## 1. Variables de entorno

```powershell
Copy-Item .env.example .env
```

El `.env` de la raíz lo leen el backend y Docker Compose. **No se versiona.** Todos los valores de ejemplo son locales (`127.0.0.1`); `POSTGRES_PASSWORD=change_me_local_only` es solo un marcador: puedes cambiarlo, pero hazlo **antes** del primer arranque (ver *Contraseña de PostgreSQL rechazada* más abajo).

El backend falla al arrancar si faltan `POSTGRES_DB`, `POSTGRES_USER` o `POSTGRES_PASSWORD`, o si `API_HOST` o `REDIS_HOST` no son locales.

`JOB_DISPATCHER_MODE` elige cómo se ejecutan los trabajos:

- `arq` (valor de `.env.example`): cola real sobre Redis; requiere el **worker ARQ** en marcha (sección 3).
- `background`: `BackgroundTasks` dentro de la propia API, sin worker. Útil para pruebas rápidas.

Si actualizas desde una versión anterior, añade `JOB_DISPATCHER_MODE=arq` a tu `.env` (si falta, el valor por defecto también es `arq`).

Transcripción local y herramientas de medios (todas opcionales; los valores por defecto son los de `.env.example`):

| Variable | Valores | Para qué sirve |
| --- | --- | --- |
| `WHISPER_MODEL` | `tiny`, `base`, `small` (por defecto), `medium`, `large-v3`… | Modelo de faster-whisper. Se descarga la primera vez a la caché de Hugging Face del usuario. |
| `WHISPER_DEVICE` | `auto` (por defecto), `cuda`, `cpu` | `auto` intenta la GPU NVIDIA y cae a CPU si CUDA no está disponible. |
| `WHISPER_COMPUTE_TYPE` | `auto` (por defecto), `float16`, `int8_float16`, `int8`, `float32` | `auto` usa `float16` en CUDA e `int8` en CPU. |
| `FFMPEG_BIN` / `FFPROBE_BIN` | `ffmpeg` / `ffprobe` (por defecto) | Nombre o ruta completa de los binarios si no están en el `PATH`. |
| `FFMPEG_VIDEO_ENCODER` | `auto` (por defecto), `h264_nvenc`, `libx264` | Codificador del render de clips. `auto` usa la GPU NVIDIA (`h264_nvenc`) y, si falla, cae a CPU (`libx264`, `-preset fast -crf 20`). |

Opcional para el dashboard: `dashboard/.env.example` define `VITE_API_BASE_URL=http://127.0.0.1:8000/api/v1` (también es el valor por defecto). Cópialo a `dashboard/.env` solo si necesitas otra URL.

## 2. Infraestructura local (PostgreSQL 16 y Redis 7)

Los servicios corren en Docker Compose y solo escuchan en `127.0.0.1`.

Arranque:

```powershell
docker compose --env-file .env -f infrastructure/docker-compose.yml up -d
```

Verificación de salud (ambos `clip-factory-postgres` y `clip-factory-redis` deben estar `healthy` y publicados en `127.0.0.1`):

```powershell
docker compose --env-file .env -f infrastructure/docker-compose.yml ps
```

Parada **sin borrar datos**:

```powershell
docker compose --env-file .env -f infrastructure/docker-compose.yml down
```

Los datos persisten en los volúmenes nombrados `clip_factory_pgdata` y `clip_factory_redisdata`. Usa `down -v` solo para borrarlos (ver *Resetear la base de desarrollo*).

## 3. Backend (FastAPI)

Desde la raíz:

```powershell
cd backend
```

Entorno virtual e instalación (incluye dependencias de desarrollo: pytest, httpx, ruff):

```powershell
python -m venv .venv
```

```powershell
.\.venv\Scripts\python -m pip install -e ".[dev,cuda]"
```

Migraciones (crean las 5 tablas desde una base vacía):

```powershell
.\.venv\Scripts\alembic upgrade head
```

Datos semilla demo. Es **idempotente**: crea 3 canales, 2 acuerdos de derechos (uno verificado y vigente, uno vencido), 3 fuentes y 3 trabajos con `is_demo=True` y prefijo `[DEMO]`; repetirlo no duplica nada.

```powershell
.\.venv\Scripts\python -m app.seed
```

Arranque de la API:

```powershell
.\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Documentación interactiva: <http://127.0.0.1:8000/docs> · Salud: <http://127.0.0.1:8000/api/v1/health>. Detén la API con `Ctrl+C`.

### Worker ARQ (solo con `JOB_DISPATCHER_MODE=arq`)

El worker ejecuta los trabajos encolados en Redis. Arráncalo en **otra terminal**, desde `backend/` y con Docker (Redis) en marcha:

```powershell
.\.venv\Scripts\arq.exe app.worker.WorkerSettings
```

Debe mostrar `Starting worker for 3 functions: run_demo_simulation, run_transcribe_job, run_clip_render_job`. Detenlo con `Ctrl+C`.

- Si no hay worker, los trabajos simulados quedan en `analyzing`; los trabajos encolados se conservan en Redis y se procesan en cuanto el worker arranca.
- Configuración: `max_jobs=2`, `job_timeout=1800` s, `max_tries=2`. Solo se conecta a Redis en `127.0.0.1`.
- Para probar: crea un trabajo con una fuente con permiso vigente y pulsa **Simular** en `/jobs`; debe pasar por `analyzing` (10 → 25 → 60 %) hasta `candidate` (100 %).
- Los handlers `run_transcribe_job` y `run_clip_render_job` son reales (ver *FFmpeg y transcripción local con Whisper* y *Render de clips 9:16*). Necesitan FFmpeg instalado; el de transcripción, además, el modelo de Whisper.

### FFmpeg y transcripción local con Whisper

La transcripción extrae el audio con **FFmpeg** y transcribe con **faster-whisper**, todo en tu equipo.

**1. Instalar FFmpeg** (una vez; sin permisos de administrador):

```powershell
winget install --id Gyan.FFmpeg -e --scope user
```

Abre una terminal **nueva** (el `PATH` se actualiza al abrirla) y comprueba:

```powershell
ffmpeg -version
```

```powershell
ffprobe -version
```

Si prefieres no tocar el `PATH`, pon la ruta completa en `FFMPEG_BIN` y `FFPROBE_BIN` del `.env`. En `/settings` (y en `/api/v1/health`, campo informativo `tools`) verás si se detectan.

**2. GPU NVIDIA (opcional).** El extra `cuda` (`pip install -e ".[dev,cuda]"`, ya incluido arriba) instala `nvidia-cublas-cu12` y `nvidia-cudnn-cu12`, que traen las DLL de CUDA como paquetes de Python: **no hace falta instalar el CUDA Toolkit**, solo el controlador de NVIDIA. En Windows, el backend registra esas carpetas automáticamente antes de cargar el modelo. Con `WHISPER_DEVICE=auto`, si no hay GPU o CUDA falla, usa CPU (`int8`) sin errores.

**3. Primera ejecución.** El modelo se descarga una vez (`tiny` ≈ 75 MB, `small` ≈ 480 MB) a `%USERPROFILE%\.cache\huggingface`. Hace falta conexión a internet solo esa vez.

**4. Usarlo.** La fuente debe tener `file_path` (relativo a `storage/`, p. ej. `incoming/entrevista.mp4`) y un archivo existente, y un `Rights` verificado y vigente. Con la API, el worker y Redis en marcha:

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/sources/<SOURCE_ID>/transcribe -ContentType 'application/json' -Body '{"language":"es"}'
```

Sustituye `<SOURCE_ID>`. El cuerpo es opcional (`channel_id`, `language`, `priority`). Responde `202` con el trabajo; el worker lo lleva por `analyzing` (10 → 30 → 75 %) hasta `candidate` (100 %) y guarda el `Transcript` (`GET /api/v1/transcripts?source_id=...`). Con `channel_id` también se valida que la plataforma del canal esté permitida. El audio temporal (`storage/processing/<job_id>.wav`) se borra siempre. Errores: `422` si falta `file_path` o el archivo; `409` si no hay permiso válido o la plataforma no está permitida.

### Render de clips 9:16 (FFmpeg + NVENC)

Convierte un tramo de una fuente en un MP4 vertical de **1080×1920**, con audio normalizado (`loudnorm`, AAC 192 kbit/s a 48 kHz) y subtítulos quemados si el clip tiene transcripción. Requiere FFmpeg (sección anterior), la API, el worker y Redis en marcha.

1. La fuente necesita `file_path` (relativo a `storage/`) con un archivo existente y un `Rights` verificado y vigente.
2. Crea un clip candidato (vista **Clips** del dashboard, o `POST /api/v1/clips`) con `source_id`, `start_sec`, `end_sec` y, opcionalmente, `channel_id` y `transcript_id`. Con `transcript_id`, los segmentos que caen dentro del rango se convierten en un `.srt` relativo al inicio del clip; sin transcripción o sin segmentos en el rango, el clip se renderiza sin subtítulos.
3. Renderiza desde el dashboard (**Renderizar**) o con la API:

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/clips/<CLIP_ID>/render
```

Responde `202` con el trabajo (`clip_render`). El worker lo lleva por `editing` (10 → 30 → 80 %) hasta `review` (100 %) y deja en `storage/completed/<clip_id>.mp4` (y `<clip_id>.srt`). El render se hace primero en `storage/processing/<job_id>.mp4` y se mueve al terminar; el temporal se borra siempre.

- **Revisión humana obligatoria:** el clip y el trabajo terminan siempre en `review`, nunca en `approved` ni `published`. Aprobar (`PATCH /api/v1/clips/<CLIP_ID>` con `{"status":"approved"}`, o el botón **Aprobar** de la vista previa) exige permiso verificado y vigente y que la plataforma del canal esté permitida (`409` si no). La publicación sigue deshabilitada.
- **Errores:** `422` si falta `file_path` o el archivo; `409` si no hay permiso válido, la plataforma no está permitida o el clip ya se está renderizando (o está aprobado). Si el render falla, el trabajo y el clip quedan en `error` con el motivo, y se puede reintentar.
- **Vista previa:** `GET /api/v1/clips/<CLIP_ID>/media` sirve el MP4 (con soporte de `Range`) y responde `404` si el clip aún no tiene video.
- **Codificador:** con `FFMPEG_VIDEO_ENCODER=auto` se usa NVENC y se cae a `libx264` si falla; el codificador usado queda en `output_payload.encoder_used` del trabajo.

### Pruebas y calidad del backend

Requieren PostgreSQL y Redis en marcha y la migración aplicada. Cada prueba corre en una transacción que se revierte, por lo que no ensucian la base de desarrollo.

```powershell
.\.venv\Scripts\python -m pytest
```

```powershell
.\.venv\Scripts\ruff check .
```

### Reglas de la Fase 1

- La publicación real está deshabilitada: pasar un trabajo a `published` devuelve `409 Conflict`.
- Un trabajo ligado a una fuente sin `Rights` verificado y vigente no puede pasar a `analyzing`, `editing`, `approved` ni `scheduled`: `409 Conflict` y un `warning` en `system_logs`.

## 4. Dashboard (React + TypeScript + Vite + Tailwind CSS)

Desde la raíz:

```powershell
cd dashboard
```

```powershell
npm install
```

Arranque en desarrollo (la API debe estar en marcha para ver datos):

```powershell
npm run dev
```

Abre <http://127.0.0.1:5173>. Vite escucha únicamente en `127.0.0.1:5173` con `strictPort`: si el puerto está ocupado, falla en vez de moverse a otro, porque el CORS del backend solo permite `5173`. Detén con `Ctrl+C`.

Verificación de tipos y build de producción:

```powershell
npx tsc --noEmit
```

```powershell
npm run build
```

| Ruta | Vista |
| --- | --- |
| `/` | Overview: KPIs, servicios y últimos logs |
| `/channels` | Canales: búsqueda, filtros, crear/editar/archivar |
| `/sources` | Fuentes y Autorizaciones (Rights) |
| `/clips` | Clips: crear candidatos, renderizar, vista previa 9:16 y aprobar/rechazar |
| `/jobs` | Trabajos: detalle, simular y cambios de estado |
| `/settings` | Configuración pública e integraciones futuras |
| `/status` | Salud en vivo y `system_logs` |

## 5. Flujo diario (cuatro terminales con `arq`; tres con `background`)

```powershell
docker compose --env-file .env -f infrastructure/docker-compose.yml up -d
```

```powershell
cd backend; .\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

```powershell
cd backend; .\.venv\Scripts\arq.exe app.worker.WorkerSettings
```

```powershell
cd dashboard; npm run dev
```

## Conectar CLIP FACTORY con Claude Desktop (MCP)

El servidor MCP local (`app/mcp_server.py`) permite que Claude Desktop consulte CLIP FACTORY y proponga clips. Usa el transporte `stdio`: **Claude Desktop lo lanza como proceso hijo y no abre ningún puerto**. Esta guía no modifica tu configuración de Claude Desktop: tú copias el bloque.

### Requisitos

- Docker en marcha (PostgreSQL y Redis) y el `.env` creado (secciones 1 y 2).
- El backend instalado con `pip install -e ".[dev,cuda]"` (sección 3). Incluye el SDK `mcp` y deja el paquete `app` importable desde cualquier carpeta, por lo que no hace falta `cwd`.
- `JOB_DISPATCHER_MODE=arq` y el **worker ARQ** en marcha para que `enqueue_transcription` y `enqueue_clip_render` avancen. Con `background` esas dos herramientas se rechazan.
- Las migraciones aplicadas (`alembic upgrade head`).

### Bloque JSON

Abre el archivo de configuración de Claude Desktop (*Ajustes → Desarrollador → Editar configuración*, o directamente `%APPDATA%\Claude\claude_desktop_config.json`) y añade `clip-factory` dentro de `mcpServers`. Sustituye `<RUTA_AL_PROYECTO>` por la carpeta del repositorio, con las barras invertidas **dobles** que exige JSON:

```json
{
  "mcpServers": {
    "clip-factory": {
      "command": "<RUTA_AL_PROYECTO>\\backend\\.venv\\Scripts\\python.exe",
      "args": ["-m", "app.mcp_server"]
    }
  }
}
```

Ejemplo con la ruta `C:\Users\<your-user>\Projects\CLIP-FACTORY`:

```json
{
  "mcpServers": {
    "clip-factory": {
      "command": "C:\\Users\\<your-user>\\Projects\\CLIP-FACTORY\\backend\\.venv\\Scripts\\python.exe",
      "args": ["-m", "app.mcp_server"]
    }
  }
}
```

Si el archivo ya tiene otros servidores, añade solo la entrada `"clip-factory": { ... }` dentro de `mcpServers`, sin borrar las demás. Para obtener la ruta exacta del intérprete, desde la raíz del repositorio:

```powershell
(Resolve-Path .\backend\.venv\Scripts\python.exe).Path
```

Cierra Claude Desktop **por completo** (también desde la bandeja del sistema) y vuelve a abrirlo. Debería aparecer el servidor `clip-factory` con sus 11 herramientas. Para probarlo, pídele: «Usa `get_system_overview` y dime cómo está el sistema».

### Herramientas disponibles

| Herramienta | Tipo | Qué hace |
| --- | --- | --- |
| `get_system_overview` | lectura | Salud, canales, fuentes, trabajos, clips y últimos logs |
| `list_channels(status, platform)` | lectura | Canales, con filtros opcionales |
| `list_sources(status)` | lectura | Fuentes con su estado efectivo de autorización (Rights) |
| `list_transcripts(source_id)` | lectura | Resumen de transcripciones (sin el texto completo) |
| `get_transcript(transcript_id)` | lectura | Texto completo y segmentos `{start, end, text}` para que Claude detecte momentos |
| `list_clips(status, source_id, channel_id)` | lectura | Clips, con filtros opcionales |
| `list_jobs(status)` | lectura | Trabajos de procesamiento |
| `list_recent_logs(limit, level)` | lectura | Últimos registros de auditoría (máx. 100) |
| `propose_clip_candidate(...)` | escritura | Crea un clip **siempre en `candidate`**; valida tiempos y la relación con la transcripción |
| `enqueue_transcription(source_id, channel_id, language)` | escritura | Encola la transcripción local (mismo guardián de derechos que la API) |
| `enqueue_clip_render(clip_id)` | escritura | Encola el render 9:16; el clip termina siempre en `review` |

### Límites de seguridad (no configurables)

El servidor MCP **no ofrece** herramientas para aprobar clips, publicar, crear/editar/revocar `Rights`, borrar registros ni leer o escribir archivos arbitrarios. Aprobar y gestionar derechos son decisiones humanas, en el Dashboard. Además:

- Cada operación pasa por `backend/app/services/` (mismas validaciones y mismo guardián de derechos y plataforma que la API): si faltan derechos o la plataforma no está permitida, la herramienta devuelve un error claro y **no encola nada**.
- Las escrituras y los bloqueos se registran en `system_logs` con `component="mcp"` (eventos `mcp.clip_proposed`, `mcp.transcription_enqueued`, `mcp.clip_render_enqueued`, `mcp.*_blocked` y `mcp.*_failed`). Las lecturas no se auditan. Consúltalos en el dashboard (`/status`, filtro de componente `mcp`) o en `http://127.0.0.1:8000/api/v1/logs?component=mcp`.
- Las respuestas solo contienen datos no sensibles: rutas relativas a `storage/`, sin contraseñas ni rutas del sistema.

### Solución de problemas del MCP

- **Claude Desktop muestra el servidor como desconectado:** revisa el log `%APPDATA%\Claude\logs\mcp-server-clip-factory.log`. Lo habitual es una ruta mal escrita en `command` (barras sin duplicar) o un `.env` ausente.
- **Las herramientas devuelven errores de conexión:** Docker (PostgreSQL y Redis) no está en marcha, o faltan las migraciones.
- **`enqueue_*` dice que requiere `JOB_DISPATCHER_MODE=arq`:** cámbialo en `.env` y reinicia Claude Desktop (el servidor lee la configuración al arrancar).
- **Un trabajo encolado no avanza:** el worker ARQ no está en marcha (sección 3).
- **Probar el servidor a mano:** `.\.venv\Scripts\python -m app.mcp_server` (desde `backend/`) arranca y queda esperando mensajes por la entrada estándar; solo escribe en `stderr`. Salir con `Ctrl+C`.

## Resetear la base de desarrollo desde cero

Borra **todos los datos** de PostgreSQL y Redis (los volúmenes) y deja el sistema como recién instalado, con los datos demo. Desde la raíz:

```powershell
docker compose --env-file .env -f infrastructure/docker-compose.yml down -v
```

```powershell
docker compose --env-file .env -f infrastructure/docker-compose.yml up -d
```

Espera a que ambos servicios estén `healthy` (`ps`) y entonces, desde `backend/`:

```powershell
.\.venv\Scripts\alembic upgrade head
```

```powershell
.\.venv\Scripts\python -m app.seed
```

## Solución de problemas comunes en Windows 11

### Docker Desktop apagado o WSL2 sin iniciar

Síntoma: `docker compose` falla con un error como `failed to connect to the docker API` o `The system cannot find the file specified (dockerDesktopLinuxEngine)`.

1. Abre **Docker Desktop** y espera a que indique *Engine running*.
2. Comprueba que el motor responde:

```powershell
docker info
```

3. Si WSL2 no arranca, actualízalo y reinícialo, y vuelve a abrir Docker Desktop:

```powershell
wsl --update
```

```powershell
wsl --shutdown
```

Si `wsl --status` indica que WSL2 no está habilitado, actívalo desde *Activar o desactivar las características de Windows* (Plataforma de máquina virtual y Subsistema de Windows para Linux) y reinicia el equipo.

### `python` abre la Microsoft Store o no se encuentra

Windows trae alias que redirigen `python` a la Store. Desactívalos en *Configuración → Aplicaciones → Configuración avanzada de aplicaciones → Alias de ejecución de aplicaciones* (apaga `python.exe` y `python3.exe`), o usa el lanzador `py` con la versión explícita:

```powershell
py -3.12 -m venv .venv
```

Comprueba con `python --version` (debe ser 3.12 o superior). El resto de comandos de esta guía usan `.\.venv\Scripts\python` directamente, así que **no** necesitas activar el entorno virtual ni cambiar la política de ejecución de PowerShell.

### Puerto 5173 u 8000 ocupado

Vite (`5173`) usa `strictPort` y fallará con `Port 5173 is already in use` en lugar de cambiar de puerto; uvicorn muestra un error de `bind` en `8000`. Identifica el proceso y ciérralo:

```powershell
netstat -ano | findstr :5173
```

```powershell
Stop-Process -Id <PID>
```

Sustituye `<PID>` por el número de la última columna. Repite con `:8000` si hace falta. **No cambies el puerto del dashboard**: el CORS del backend solo admite `http://127.0.0.1:5173` y `http://localhost:5173` (se configura en `CORS_ORIGINS` del `.env`).

Si el conflicto es con `5432` (PostgreSQL) o `6379` (Redis) de otra instalación local, cambia `POSTGRES_PORT` o `REDIS_PORT` en `.env` y reinicia los contenedores y la API.

### Contraseña de PostgreSQL rechazada

PostgreSQL fija la contraseña al crear el volumen por primera vez. Si cambias `POSTGRES_PASSWORD` en `.env` después, la API fallará con `password authentication failed`. Restaura el valor anterior o resetea la base (sección anterior).

### El trabajo se queda en `analyzing` o Simular responde `503`

- **Se queda en `analyzing`:** el modo es `arq` y el worker no está en marcha. Arráncalo (sección 3); el trabajo encolado se procesa en cuanto conecta.
- **`503 Service Unavailable` al simular:** la API no pudo encolar porque Redis no responde (suele ser Docker apagado). El trabajo queda en `error`; arranca los contenedores y repítelo pasándolo de `error` a `received` en `/jobs`.
- **Para ejecutar sin worker**, pon `JOB_DISPATCHER_MODE=background` en `.env` y reinicia la API.

### La transcripción falla: FFmpeg, CUDA o modelo

- **`ffmpeg no está instalado o no se encuentra en el PATH`:** instálalo (sección de FFmpeg) y **reinicia el worker desde una terminal nueva**: un proceso ya abierto conserva el `PATH` antiguo. O fija `FFMPEG_BIN`/`FFPROBE_BIN` con la ruta completa.
- **Usa CPU aunque tienes GPU:** comprueba que instalaste el extra `cuda` y que `nvidia-smi` funciona. Ejecuta la transcripción y revisa en el log del worker la línea `transcription attempt failed device=cuda`. Con `WHISPER_DEVICE=cuda` (en vez de `auto`) el error de CUDA se muestra en lugar de caer a CPU.
- **`No se detectó voz en el audio`:** el archivo no tiene voz (o está en silencio); el trabajo queda en `error`.
- **Descarga del modelo lenta o aviso de *symlinks*:** es normal la primera vez; el aviso de Hugging Face sobre enlaces simbólicos en Windows es inofensivo (el backend ya lo silencia).
- **VRAM:** `large-v3` necesita más memoria de la que suele haber en GPUs de 8 GB; usa `small` o `medium`.

### El render de un clip falla o el video no se reproduce

- **El clip queda en `error`:** abre el trabajo en `/jobs` y lee `error_message`. Causas típicas: FFmpeg no está en el `PATH` del worker (reinícialo desde una terminal nueva), el inicio o el fin del clip superan la duración del video, o la fuente no tiene pista de video.
- **No usa la GPU:** con `FFMPEG_VIDEO_ENCODER=auto` cae a `libx264` si NVENC falla (por ejemplo, sin controlador NVIDIA). Revisa `encoder_used` en el trabajo. Con `h264_nvenc` explícito, el error de NVENC se muestra en lugar de caer a CPU.
- **Los subtítulos no se ven:** el clip necesita un `transcript_id` de la misma fuente con segmentos dentro de su rango.
- **La vista previa no carga:** comprueba que la API esté en marcha y abre `/api/v1/clips/<CLIP_ID>/media` directamente; `404` significa que el clip aún no se renderizó.

### Mensajes `Logging error` o caracteres `?` en el worker

ARQ escribe flechas Unicode en sus logs; con la salida redirigida a un archivo, Windows (cp1252) no puede codificarlas. `app/worker.py` ya sustituye esos caracteres por `?` para evitar el error. Si ves el aviso en una consola propia, define `$env:PYTHONUTF8 = "1"` antes de arrancar el worker.

### Avisos LF/CRLF de Git

`warning: in the working copy of '...', LF will be replaced by CRLF` es normal en Windows: Git convierte los saltos de línea al trabajar con archivos. No afecta al funcionamiento ni indica un error. Si prefieres no verlos, puedes activar `git config --global core.autocrlf true`.
