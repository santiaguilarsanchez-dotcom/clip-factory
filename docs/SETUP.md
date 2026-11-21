# Configuración – CLIP FACTORY

## Prerrequisitos (Windows 11)

- Python 3.12 o superior
- Node.js 24 o superior
- Git
- Docker Desktop con WSL2 habilitado

## Variables de entorno

Copia `.env.example` a `.env` y ajusta los valores locales (por ejemplo, `POSTGRES_PASSWORD`). El archivo `.env` no se versiona.

## Infraestructura local (PostgreSQL 16 y Redis 7)

Los servicios corren en Docker Compose y solo escuchan en `127.0.0.1`. Ejecuta los comandos desde la raíz del repositorio.

### Arranque

```powershell
docker compose --env-file .env -f infrastructure/docker-compose.yml up -d
```

### Verificación de salud

```powershell
docker compose --env-file .env -f infrastructure/docker-compose.yml ps
```

Ambos servicios (`clip-factory-postgres` y `clip-factory-redis`) deben aparecer como `healthy` y publicados en `127.0.0.1`.

### Parada

```powershell
docker compose --env-file .env -f infrastructure/docker-compose.yml down
```

Los datos persisten en los volúmenes nombrados `clip_factory_pgdata` y `clip_factory_redisdata`. **No** uses `-v` salvo que quieras borrarlos.

## Backend (FastAPI)

Ejecuta desde `backend/` (con la infraestructura levantada y `.env` creado).

### Entorno e instalación

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[dev]"
```

### Migraciones

```powershell
.\.venv\Scripts\alembic upgrade head
```

### Datos semilla demo (idempotente)

Crea 3 canales, 2 acuerdos de derechos (uno vigente y uno vencido), 3 fuentes y 3 trabajos, todos con `is_demo=True` y prefijo `[DEMO]`. Se puede repetir sin duplicar datos.

```powershell
.\.venv\Scripts\python -m app.seed
```

### Arranque de la API

```powershell
.\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Documentación interactiva en <http://127.0.0.1:8000/docs> y salud en <http://127.0.0.1:8000/api/v1/health>.

### Pruebas y calidad

Las pruebas usan PostgreSQL y Redis locales; cada prueba corre en una transacción que se revierte, por lo que no ensucian la base de desarrollo.

```powershell
.\.venv\Scripts\python -m pytest
```

```powershell
.\.venv\Scripts\ruff check .
```

### Reglas de la Fase 1

- La publicación real está deshabilitada: pasar un trabajo a `published` devuelve `409 Conflict`.
- Un trabajo ligado a una fuente sin `Rights` verificado y vigente no puede pasar a `analyzing`, `editing`, `approved` ni `scheduled` (`409 Conflict` y `warning` en `system_logs`).

## Dashboard (React + TypeScript + Vite + Tailwind CSS)

Ejecuta desde `dashboard/`. Requiere Node.js 24+ y la API en marcha (`http://127.0.0.1:8000`) para mostrar datos.

### Instalación

```powershell
cd dashboard
npm install
```

Opcional: copia `dashboard/.env.example` a `dashboard/.env` si necesitas otra `VITE_API_BASE_URL` (por defecto `http://127.0.0.1:8000/api/v1`). El archivo `.env` no se versiona.

### Arranque en desarrollo

```powershell
npm run dev
```

Abre <http://127.0.0.1:5173>. Vite escucha únicamente en `127.0.0.1:5173` (`strictPort`: si el puerto está ocupado, falla en vez de cambiar de puerto, para respetar el CORS del backend).

### Verificación de tipos y build de producción

```powershell
npx tsc --noEmit
```

```powershell
npm run build
```

### Vistas

| Ruta | Vista |
| --- | --- |
| `/` | Overview: KPIs, servicios y últimos logs |
| `/channels` | Canales: búsqueda, filtros, crear/editar/archivar |
| `/sources` | Fuentes y Autorizaciones (Rights) |
| `/jobs` | Trabajos: detalle, simular y cambios de estado |
| `/settings` | Configuración pública e integraciones futuras |
| `/status` | Salud en vivo y `system_logs` |

### Flujo completo (tres terminales)

```powershell
docker compose --env-file .env -f infrastructure/docker-compose.yml up -d
```

```powershell
cd backend; .\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

```powershell
cd dashboard; npm run dev
```
