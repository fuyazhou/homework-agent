#!/usr/bin/env bash
# Docker-based control script for IT Support Agent.
# Usage:
#   ./start.sh            -> build + start (detached)
#   ./start.sh up         -> build + start (detached)
#   ./start.sh down       -> stop and remove containers
#   ./start.sh restart    -> restart services
#   ./start.sh logs       -> follow compose logs
#   ./start.sh ps         -> show service status
#   ./start.sh health     -> check API health endpoint
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'
BLUE='\033[0;34m'; BOLD='\033[1m'; NC='\033[0m'

info()    { echo -e "${BLUE}[INFO]${NC} $*"; }
success() { echo -e "${GREEN}[OK]${NC}   $*"; }
warn()    { echo -e "${YELLOW}[WARN]${NC} $*"; }
error()   { echo -e "${RED}[ERR]${NC}  $*"; exit 1; }

ensure_env() {
  if [ ! -f ".env" ]; then
    cp .env.example .env
    warn ".env did not exist, created from .env.example"
    error "Please edit .env and set OPENAI_API_KEY, then rerun ./start.sh up"
  fi

  if ! grep -q "^OPENAI_API_KEY=" ".env" >/dev/null 2>&1; then
    error ".env is missing OPENAI_API_KEY"
  fi
}

compose_up() {
  ensure_env
  info "Building and starting containers..."
  docker compose up --build -d
  success "Services started."
  echo "App URL: http://localhost"
  echo "API URL: http://localhost/api/health"
  echo "Phoenix UI: http://localhost:6006"
}

compose_down() {
  info "Stopping services..."
  docker compose down
  success "Services stopped."
}

compose_restart() {
  info "Restarting services..."
  docker compose restart
  success "Services restarted."
}

compose_logs() {
  docker compose logs -f
}

compose_ps() {
  docker compose ps
}

compose_health() {
  curl -sS "http://localhost/api/health"
  echo
  echo "Phoenix UI: http://localhost:6006"
}

COMMAND="${1:-up}"
case "$COMMAND" in
  up|start)
    compose_up
    ;;
  down|stop)
    compose_down
    ;;
  restart)
    compose_restart
    ;;
  logs)
    compose_logs
    ;;
  ps|status)
    compose_ps
    ;;
  health)
    compose_health
    ;;
  *)
    cat <<EOF
Unknown command: $COMMAND

Usage:
  ./start.sh [up|down|restart|logs|ps|health]
EOF
    exit 1
    ;;
esac
