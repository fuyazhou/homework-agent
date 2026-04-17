# Docker Production Startup Design

## Goal

Switch service startup and deployment to Docker-based production mode with:

- Frontend served by Nginx
- Backend served by Uvicorn
- Unified external entrypoint at port 80
- Internal API routing through Nginx reverse proxy

## Scope

In scope:

- Add Docker image builds for backend and frontend
- Add Nginx config to proxy `/api` to backend container
- Add `docker-compose.yml` for one-command startup/deploy
- Update README startup/deploy instructions to Docker flow

Out of scope:

- Kubernetes manifests
- CI/CD pipeline automation
- HTTPS certificate termination

## Architecture

Two containers in one Compose network:

1. `backend`
   - Built from repository root using `backend/Dockerfile`
   - Runs `uvicorn backend.main:app --host 0.0.0.0 --port 8000`
   - Reads environment from `.env`
   - Exposes internal port `8000` to other services

2. `frontend`
   - Built from `frontend/Dockerfile` (multi-stage)
   - Stage A: Node image builds Vite assets
   - Stage B: Nginx image serves built assets
   - Nginx routes:
     - `/` -> static app with SPA fallback
     - `/api/*` -> `http://backend:8000/api/*`
   - Exposes external port `80`

## Data Flow

1. Browser requests `http://<host>/`
2. Nginx returns frontend static assets
3. Browser requests `http://<host>/api/...`
4. Nginx proxies request to `backend:8000`
5. Backend returns API/SSE response through Nginx to browser

## Error Handling and Operational Behavior

- `depends_on` ensures backend starts before frontend container initialization.
- Backend health endpoint remains at `/api/health`.
- If backend is unavailable, Nginx returns upstream errors for `/api`.
- Existing app-level logging stays unchanged.

## Testing and Verification

Validation checklist:

1. `docker compose up --build -d`
2. `docker compose ps` shows both services running
3. `curl http://localhost/api/health` returns `status=ok`
4. Open `http://localhost/` and confirm UI loads
5. Send chat request through UI and confirm response streaming

## Trade-offs

- Chosen approach keeps code changes minimal and aligns with common production deployment topology.
- Nginx adds one config file but gives better static delivery and clean reverse proxy behavior.

