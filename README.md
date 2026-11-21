# CLIP FACTORY

Plataforma **local-first** de clipping para contenido propio o autorizado. Todo corre en tu máquina; los servicios locales solo escuchan en `127.0.0.1`.

## Estado actual

**Fase 1 – Core System v0.1: en progreso.** Actualmente se encuentra la Etapa 2 (esqueleto del repositorio). Aún no hay endpoints ni interfaz.

## Estructura del repositorio

```
backend/          API (Python 3.12 + FastAPI): app/{api,core,models,schemas,services}, tests/
dashboard/        Frontend (React + TypeScript + Vite) — pendiente
infrastructure/   Docker Compose para PostgreSQL y Redis — pendiente
storage/          Archivos locales: incoming, processing, completed, archive
docs/             Documentación del proyecto
.env.example      Variables de entorno de ejemplo (sin secretos reales)
```

## Documentación

- [Arquitectura y decisiones (ADR)](docs/ARCHITECTURE.md)
- [Guía de configuración](docs/SETUP.md)
