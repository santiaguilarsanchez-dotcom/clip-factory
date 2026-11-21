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

## Backend y dashboard

> Las instrucciones de arranque del backend y el dashboard se completarán en las **Etapas 4 y 5**.
