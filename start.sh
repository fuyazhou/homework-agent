#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────
# IT Support Agent — Start Script
# Usage: ./start.sh
# ─────────────────────────────────────────────────────────────────
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# Color helpers
RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'
BLUE='\033[0;34m'; BOLD='\033[1m'; NC='\033[0m'

info()    { echo -e "${BLUE}ℹ ${NC}$*"; }
success() { echo -e "${GREEN}✅ ${NC}$*"; }
warn()    { echo -e "${YELLOW}⚠️  ${NC}$*"; }
error()   { echo -e "${RED}❌ ${NC}$*"; exit 1; }

echo ""
echo -e "${BOLD}🛡️  IT Support Agent — Startup${NC}"
echo "─────────────────────────────────────"

# ── 1. Check .env ────────────────────────────────────────────────
if [ ! -f ".env" ]; then
    warn ".env not found. Copying from .env.example..."
    cp .env.example .env
    error "Please edit .env and set OPENAI_API_KEY, then re-run ./start.sh"
fi

source .env
if [ -z "$OPENAI_API_KEY" ] || [ "$OPENAI_API_KEY" = "sk-your-openai-api-key-here" ]; then
    error "OPENAI_API_KEY not set in .env. Please add your key."
fi
success "API key found."

# ── 2. Python venv ────────────────────────────────────────────────
PYTHON=python3
if [ -d "venv" ]; then
    PYTHON="venv/bin/python"
    info "Using existing virtualenv at venv/"
else
    info "Creating Python virtual environment..."
    python3 -m venv venv
    PYTHON="venv/bin/python"
    info "Installing Python dependencies (this may take a minute)..."
    venv/bin/pip install -q -r requirements.txt
    success "Python dependencies installed."
fi

# Check if packages are installed
if ! $PYTHON -c "import fastapi, agents" 2>/dev/null; then
    info "Installing Python dependencies..."
    venv/bin/pip install -q -r requirements.txt
    success "Dependencies installed."
fi

# ── 3. Node / npm ────────────────────────────────────────────────
if [ -d "frontend/node_modules" ]; then
    info "Frontend node_modules already installed."
else
    info "Installing frontend dependencies..."
    cd frontend
    npm install --cache /tmp/npm-cache --silent 2>/dev/null || npm install
    cd ..
    success "Frontend dependencies installed."
fi

# ── 4. Seed database ─────────────────────────────────────────────
info "Seeding database..."
$PYTHON -m backend.db.seed
success "Database seeded."

# ── 5. Start backend (background) ────────────────────────────────
BACKEND_PORT=${BACKEND_PORT:-8000}
info "Starting FastAPI backend on port $BACKEND_PORT..."
$PYTHON -m backend.main &
BACKEND_PID=$!
echo $BACKEND_PID > /tmp/it_agent_backend.pid

# Wait for backend to be ready
for i in {1..15}; do
    if curl -s "http://localhost:$BACKEND_PORT/api/health" >/dev/null 2>&1; then
        break
    fi
    sleep 1
done

if ! curl -s "http://localhost:$BACKEND_PORT/api/health" >/dev/null 2>&1; then
    error "Backend failed to start. Check output above."
fi
success "Backend running at http://localhost:$BACKEND_PORT"

# Show Phoenix URL if available
PHOENIX_URL=$(curl -s "http://localhost:$BACKEND_PORT/api/phoenix-url" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('phoenix_url',''))" 2>/dev/null || true)
if [ -n "$PHOENIX_URL" ]; then
    info "Phoenix tracing UI: $PHOENIX_URL"
fi

# ── 6. Start frontend ────────────────────────────────────────────
info "Starting React frontend..."
cd frontend
npm run dev -- --open &
FRONTEND_PID=$!
cd ..
echo $FRONTEND_PID >> /tmp/it_agent_backend.pid

echo ""
echo -e "${BOLD}${GREEN}🚀 IT Support Agent is running!${NC}"
echo "─────────────────────────────────────"
echo -e "  Chat UI:  ${BLUE}http://localhost:5173${NC}"
echo -e "  API:      ${BLUE}http://localhost:$BACKEND_PORT/docs${NC}"
[ -n "$PHOENIX_URL" ] && echo -e "  Traces:   ${BLUE}$PHOENIX_URL${NC}"
echo ""
echo "  Press Ctrl+C to stop all services."
echo ""

# Keep running until interrupted
trap "kill $BACKEND_PID $FRONTEND_PID 2>/dev/null; echo 'Stopped.'" INT TERM
wait