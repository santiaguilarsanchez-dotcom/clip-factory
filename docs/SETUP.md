# Configuración – CLIP FACTORY v0.1.0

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

El backend falla al arrancar si faltan `POSTGRES_DB`, `POSTGRES_USER` o `POSTGRES_PASSWORD`, o si `API_HOST` no es local.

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
.\.venv\Scripts\python -m pip install -e ".[dev]"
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
| `/jobs` | Trabajos: detalle, simular y cambios de estado |
| `/settings` | Configuración pública e integraciones futuras |
| `/status` | Salud en vivo y `system_logs` |

## 5. Flujo diario (tres terminales)

```powershell
docker compose --env-file .env -f infrastructure/docker-compose.yml up -d
```

```powershell
cd backend; .\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

```powershell
cd dashboard; npm run dev
```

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

### Avisos LF/CRLF de Git

`warning: in the working copy of '...', LF will be replaced by CRLF` es normal en Windows: Git convierte los saltos de línea al trabajar con archivos. No afecta al funcionamiento ni indica un error. Si prefieres no verlos, puedes activar `git config --global core.autocrlf true`.
