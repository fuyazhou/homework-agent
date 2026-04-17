# Docker Production Startup Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Switch project startup/deployment to production-oriented Docker Compose with Nginx frontend proxying `/api` to FastAPI backend.

**Architecture:** Build backend and frontend as separate images. Serve frontend static assets from Nginx, and route API traffic internally to backend over Docker Compose service networking.

**Tech Stack:** Docker, Docker Compose, Python 3.11 (FastAPI/Uvicorn), Node 20 + Vite, Nginx Alpine.

---

### Task 1: Add backend container image

**Files:**
- Create: `backend/Dockerfile`
- Modify: `.dockerignore`
- Test: `docker compose build backend`

- [ ] **Step 1: Add backend Dockerfile with runtime dependencies**
- [ ] **Step 2: Set backend container command to uvicorn on port 8000**
- [ ] **Step 3: Build backend image and verify success**

### Task 2: Add frontend production image and reverse proxy

**Files:**
- Create: `frontend/Dockerfile`
- Create: `frontend/nginx.conf`
- Test: `docker compose build frontend`

- [ ] **Step 1: Add multi-stage frontend Dockerfile (Node build -> Nginx runtime)**
- [ ] **Step 2: Add Nginx config for SPA fallback and `/api` reverse proxy**
- [ ] **Step 3: Build frontend image and verify success**

### Task 3: Add compose orchestration

**Files:**
- Create: `docker-compose.yml`
- Test: `docker compose up --build -d` and `docker compose ps`

- [ ] **Step 1: Define `backend` service with `.env` and internal `8000` exposure**
- [ ] **Step 2: Define `frontend` service exposing `80:80` and depending on backend**
- [ ] **Step 3: Start stack and verify both services are running**

### Task 4: Update docs for Docker startup/deployment

**Files:**
- Modify: `README.md`
- Test: `curl http://localhost/api/health`

- [ ] **Step 1: Replace manual local startup/deploy section with Docker Compose flow**
- [ ] **Step 2: Add stop, logs, and rebuild commands**
- [ ] **Step 3: Verify documented commands match working behavior**

