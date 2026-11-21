# Arquitectura – CLIP FACTORY (Fase 1)

Decisiones congeladas para Fase 1 – Core System v0.1.

## ADR-001: Entorno de ejecución

- **Estado:** Aceptada
- **Decisión:** Backend (Python 3.12 + FastAPI) y frontend (React + TypeScript + Vite) corren **nativos en Windows 11**. Docker Compose se usa **solo** para PostgreSQL 16 y Redis 7, publicados únicamente en `127.0.0.1`.
- **Consecuencias:** Desarrollo y depuración más simples, acceso directo al sistema de archivos local y a herramientas de video; la infraestructura de datos queda aislada y reproducible.

## ADR-002: Despacho de trabajos

- **Estado:** Aceptada
- **Decisión:** Un `JobDispatcher` desacoplado detrás de una interfaz. En Fase 1 se implementa con `BackgroundTasks` de FastAPI; Redis se usa únicamente para el health check. En Fase 2 se migrará a ARQ o Celery.
- **Consecuencias:** Menor complejidad inicial; cambiar de ejecutor no afecta a la lógica de negocio.

## ADR-003: Lógica de negocio centralizada

- **Estado:** Aceptada
- **Decisión:** Toda la lógica de negocio vive en `backend/app/services/` y se expone bajo `/api/v1`, de modo que pueda reutilizarse en futuras integraciones MCP. Modelo de datos: `Rights` con relación 1:N hacia `Source`, y auditoría indexada en `SystemLog`.
- **Consecuencias:** Los endpoints son capas delgadas; los permisos y derechos del contenido son verificables y auditables.
