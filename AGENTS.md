# Repository Guidelines

## Project Structure & Module Organization
`backend/` contains the FastAPI service, agent orchestration, tool wrappers, SQLite access, and backend tests. Key areas are `backend/agents/`, `backend/tools/`, `backend/services/`, `backend/db/`, and `backend/tests/`. `frontend/` is a Vite + React app; keep UI code in `frontend/src/`, static files in `frontend/public/`, and container config in `frontend/Dockerfile` and `frontend/nginx.conf`. Seeded demo data lives in `data/`. Evaluation runners and regression checks live in `eval/`. Design notes and plans belong in `docs/`.

## Build, Test, and Development Commands
You must start the server stack by using Docker. Use `./start.sh up` or `docker compose up --build`; do not treat standalone local backend or frontend processes as the default integration workflow for this repository.

Use Docker for the full stack:

- `./start.sh up`: build and start Phoenix, backend, and frontend.
- `./start.sh logs`: follow combined container logs.
- `./start.sh health`: verify `http://localhost/api/health`.
- `docker compose down`: stop all services.

Useful local checks:

- `python -m unittest discover -s backend/tests`: run backend unit tests.
- `python -m unittest discover -s eval`: run evaluation helper tests.
- `python -m eval.run_eval --verbose`: execute the labeled scenario suite.
- `cd frontend && npm run dev`: start the Vite dev server.
- `cd frontend && npm run build`: build the production frontend bundle.

## Coding Style & Naming Conventions
Follow existing style before introducing new patterns. Python uses 4-space indentation, snake_case for functions/modules, and PascalCase for classes and Pydantic models. React components use PascalCase filenames such as `ToolActivityPanel.jsx`; helpers and utilities use camelCase. Keep modules focused: agent prompts in `backend/agents/prompts/`, tool logic in `backend/tools/`, and UI state helpers in `frontend/src/`. Frontend linting is centered on `frontend/eslint.config.js`; no repo-wide Python formatter is configured, so keep changes consistent with nearby files.

## Testing Guidelines
Backend and eval tests use the standard `unittest` library. Add tests alongside the relevant area using `test_*.py` names, and prefer targeted unit coverage for new tools, DB behavior, and streaming/session logic. When changing decision logic, also run `python -m eval.run_eval` to catch behavioral regressions.

## Commit & Pull Request Guidelines
Recent history follows Conventional Commit prefixes such as `feat:` and `refactor:`. Keep commit subjects imperative and scoped to one change. Pull requests should summarize user-visible behavior, mention any prompt, policy, or seed-data changes, link the issue when available, and include screenshots for frontend updates or tool-timeline UI changes.

## Security & Configuration Tips
Do not commit `.env` secrets. Start from `.env.example`, set `OPENAI_API_KEY`, and treat `data/` as demo fixtures unless the task explicitly requires reseeding or schema changes.
