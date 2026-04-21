# IT Support Agent — AI-Powered IT Helpdesk

An **agentic AI system** that replaces the traditional IT ticket queue. Employees describe their IT problem in natural language and the agent investigates, diagnoses, and resolves — or escalates with full context — in minutes.

## Problem Scope

Three high-value, multi-source-reasoning IT problem domains:

| Domain | Examples |
|--------|---------|
| **Account / Login** | Okta lockout, password reset not working, MFA push failure |
| **VPN / Network** | VPN disconnects every 10 min, regional gateway outage, office network issue |
| **Access / Permissions** | Snowflake/Grafana/GitHub/Jira access requests, policy checking, auto-grant vs. escalation |

These domains were chosen because they represent the highest-volume, most time-sensitive IT tickets in a typical company — and they are exactly the cases where an agent delivers the most value over a ticket queue:

- **Account / Login** issues are urgent (employees are locked out right now), fully documented in runbooks, and resolvable without human judgment in most cases — making them ideal for agent-driven resolution with policy-backed guardrails.
- **VPN / Network** issues require correlating user-reported symptoms against real-time system status and regional health data — a natural multi-source reasoning task where a single-lookup FAQ system fails.
- **Access / Permissions** issues are policy-heavy: the agent must check department, role, seniority, and current access records against a structured policy matrix before deciding auto-grant vs. escalation. This exercises both tool orchestration and judgment under constraints.

All three domains naturally exercise every agentic capability the assignment asks for: multi-turn diagnosis, multi-source reasoning, tool use, clear resolution/escalation boundaries, and structured action execution with confirmation gates.

## Why Agentic (Not a Simple Chatbot)?

| Capability | Simple Chatbot | This System |
|------------|---------------|-------------|
| Single-turn response | ✅ | ✅ |
| Multi-turn context | ❌ | ✅ App-managed replay state + CaseState |
| Tool invocation | ❌ | ✅ 6 tools |
| Multi-source reasoning | ❌ | ✅ KB + Status + User Directory + Policy + History |
| Specialist routing | ❌ | ✅ Main Agent orchestrates 4 specialist agent-tools |
| Action execution | ❌ | ✅ Whitelisted with confirmation gates |
| Resolution vs. escalation judgment | ❌ | ✅ Policy engine + decision matrix |
| Audit trail | ❌ | ✅ Full audit log |
| Observability | ❌ | ✅ Arize Phoenix tracing |
| Evaluation | ❌ | ✅ ADK-style eval framework, 12/12 pass (100%) |

## Architecture

```
Employee Web Chat (React)
       │ SSE streaming
       ▼
FastAPI Gateway (main.py)
       │
       ▼
Conversation Service (SQLite session + CaseState)
       │
       ▼
Main Agent (manager)
  ├── tool: consult_account_agent ──► Account Agent
  ├── tool: consult_network_agent ──► Network Agent
  ├── tool: consult_permission_agent ──► Permission Agent
  └── tool: consult_escalation_agent ──► Escalation Agent
       │
       ▼ (all agents share)
Tool Layer
  search_kb | check_system_status | lookup_user
  get_user_access | search_resolution_history | execute_action
       │
       ▼
Data Layer (SQLite + Markdown)
  KB articles | System status | User directory
  Policy rules | Access records | Resolution history
       │
       ▼
Arize Phoenix (embedded tracing)
```

## Memory Architecture

| Layer | Storage | Contents |
|-------|---------|---------|
| **Turn memory** | SQLite transcript + replay-ready SDK items | Conversation history plus tool/agent continuity |
| **Case memory** | SQLite `cases` table | issue_type, urgency, tools_tried, findings, actions_taken |
| **Operational memory** | SQLite `resolution_history` | 20 historical cases searchable by FTS5 |

Case memory and conversation memory are **intentionally separate** to avoid context pollution, reduce cost, and enable structured auditing independent of LLM context.

## Session Behavior

- Session state is stored in-memory in the active browser tab only.
- Opening a new browser tab/window starts an empty conversation from zero context.
- Clicking `New Session` clears the current window state and starts a fresh backend session on the next message.

## Data Sources

| Source | Format | Contents |
|--------|--------|---------|
| Knowledge Base | 7 Markdown runbooks | Okta lockout, password reset, MFA, VPN, Chicago VPN, Snowflake policy, Grafana policy |
| System Status | SQLite (from JSON) | 8 services with health status; Chicago VPN + Salesforce proxy currently degraded |
| User Directory | SQLite (from JSON) | 15 mock employees with Okta status, groups, devices, probationary flags |
| Policy Rules | SQLite (from YAML) | 4 agent-executable actions; auto-grant matrix; escalation triggers; guardrails |
| Access Records | SQLite (from JSON) | Current permissions per user, pending requests, via-group inheritance |
| Resolution History | SQLite FTS5 (from JSONL) | 20 historical cases for pattern matching |

## Resolution vs. Escalation Boundary

### Agent CAN resolve:
- Okta account unlocked (LOCKED_OUT + Okta healthy + no security flag + user confirms)
- Password reset link generated (PASSWORD_EXPIRED + user confirms)  
- Regional VPN outage → inform + provide backup gateway
- Single-user VPN → stepwise troubleshooting guide
- Access auto-grant (eligible dept + tier + not probationary + user confirms)

### Agent MUST escalate:
- MFA reset (always requires human identity verification)
- Security-triggered lockout (credential stuffing / suspicious activity)
- Prod DB access (needs manager + data platform owner approval)
- Multi-user office outage (office/field network incident)
- Tool budget exceeded (>5 calls without resolution)
- Conflicting tool results / unknown root cause
- User explicitly requests human

## Safety & Guardrails

- **Whitelist**: Only 4 action types allowed: `unlock_okta_account`, `generate_password_reset_link`, `submit_access_request`, `create_human_handoff`
- **Confirmation gate**: `execute_action(confirmed=False)` first, then `confirmed=True` only after user explicitly agrees
- **Tool budget**: Max 5 tool calls per turn (configurable in policy_rules.yaml)
- **Policy engine**: Every action checked against YAML rules before execution
- **No hallucination**: Agent instructions require citing which tool returned each piece of evidence
- **Audit log**: Every action written to SQLite `audit_log` table

## Setup & Running

### Prerequisites
- Docker
- Docker Compose
- OpenAI API key

### 1. Build and Start with Docker

```bash
docker compose up --build -d
```

This starts:
- Frontend + reverse proxy on `http://localhost`
- Backend API (internal) at `backend:8000`, reachable externally via `http://localhost/api`

### 2. Verify Services

```bash
docker compose ps
curl http://localhost/api/health
```

### 3. Open the App

Visit **http://localhost** — select a demo employee from the sidebar, then type your IT problem.

### 4. Useful Docker Commands

```bash
# View logs
docker compose logs -f

# Restart services
docker compose restart

# Stop and remove containers
docker compose down
```

### Demo Scenarios to Try

| Scenario | Employee | Message |
|----------|----------|---------|
| Okta lockout → auto-unlock | Bob Martinez | "I can't log into Okta, my account is locked" |
| Chicago VPN outage | Alice Chen | "My VPN keeps dropping, I'm in Chicago office" |
| Password reset not working | Emily Watson | "I reset my password but still can't log in" |
| MFA on new phone (escalate) | Any user | "Got a new phone, can't get MFA push" |
| Snowflake access (eligible) | Grace Kim | "I need access to Snowflake production for ML" |
| Policy violation (reject) | Emily Watson | "I need write access to Snowflake production" |

## Running Evaluations

Inspired by [Google ADK's evaluation framework](https://google.github.io/adk-docs/evaluate/), the eval runner scores three continuous criteria per case and compares them against configurable thresholds:

| Criterion | Method | What it measures |
|---|---|---|
| `tool_trajectory_avg_score` | Deterministic | Did the agent call the expected tools? (`EXACT` / `IN_ORDER` / `ANY_ORDER` matching) |
| `response_match_score` | ROUGE-1 F1 | Unigram overlap of agent response vs. golden reference answer |
| `final_response_match_v2` | LLM-as-judge | Semantic correctness scored 0–1 by an OpenAI model acting as evaluator |

The evalset lives in `eval/evalset.test.json` (ADK `.test.json` format) and thresholds are in `eval/test_config.json`.

```bash
# Run all eval cases with default config (ANY_ORDER tool matching, LLM judge enabled)
python -m eval.adk_eval

# Run a single eval case
python -m eval.adk_eval --eval-id TC-001

# Use EXACT tool trajectory matching and skip the LLM judge (faster, no extra API calls)
python -m eval.adk_eval --match-type EXACT --no-llm-judge

# Verbose output (shows tool list, agents used, response preview per case)
python -m eval.adk_eval --verbose

# Custom evalset and config paths
python -m eval.adk_eval --evalset eval/evalset.test.json --config eval/test_config.json
```

Results are saved to `eval/adk_eval_results_YYYYMMDD_HHMMSS.json` with per-case scores, per-criterion pass/fail, LLM judge reasoning, and aggregate averages.

### Latest Eval Results

Evalset: [`eval/evalset.test.json`](eval/evalset.test.json) — 12 test cases covering all three IT support domains.

```
══════════════════════════════════════════════════════════════════
  EVAL RUN SUMMARY
══════════════════════════════════════════════════════════════════
  Evalset ID : it_support_agent_eval
  Total      : 12
  ✅ Pass    : 12
  ❌ Fail    : 0
  ⚠️  Error   : 0
  Pass rate  : 12/12  (100%)

  Average criterion scores:
    Tool Trajectory   : 1.000  (threshold 0.70) ✅
    Response Match    : 0.310  (threshold 0.10) ✅
    LLM Judge         : 0.917  (threshold 0.60) ✅
══════════════════════════════════════════════════════════════════
```

## Observability

Phoenix tracing automatically captures:
- OpenAI Agents SDK runs, tool calls, and model calls via OpenInference instrumentation
- Direct OpenAI client calls used outside the agents runner
- Session/user metadata and project grouping for each chat run

**Trace detail** — a full agent run for a Chicago VPN incident, showing the Main Agent delegating to the Network Agent, tool calls, token counts, and latency at each step:

![Phoenix trace detail — Chicago VPN incident](docs/phoenix-trace-detail.png)

**Project metrics** — aggregate latency percentiles, cost breakdown by model, and token usage across 204 traces:

![Phoenix metrics dashboard](docs/phoenix-metrics.png)


The app's tool timeline in the UI is a separate local audit view backed by SQLite. Phoenix is the trace viewer; the in-app timeline is the operational activity log.

Open the Phoenix UI link printed at startup (default: `http://localhost:6006`).

## Assumptions & Tradeoffs

| Decision | Rationale |
|----------|-----------|
| SQLite for all data | Local-first for demo; PostgreSQL swap is trivial |
| OpenAI Agents SDK agents-as-tools | Main-agent manager orchestration keeps user interaction centralized |
| App-managed replay state | Keeps tool/agent continuity local while preserving a separate transcript and case audit trail |
| Hybrid KB search + FTS5 history search | KB uses SQLite FTS5 plus query normalization, synonym expansion, and lexical reranking; embeddings remain optional future work |
| Streaming over SSE | Better UX for demo; reveals agent reasoning in real time |
| Separate CaseState from conversation | Structured data shouldn't live only in LLM context; enables auditing and guardrails |
| Mock user identity in UI | SSO unavailable in local demo; Okta OIDC trivially maps user_id in production |

## What I Would Improve With More Time

1. **Embedding-backed KB retrieval**: Layer semantic embeddings on top of the current local hybrid search for stronger recall on larger corpora
2. **Multi-turn eval**: Test full 5-turn conversations, not just first-turn triage
3. **Real-time system status**: Poll a mock REST endpoint instead of seeded SQLite
4. **Slack/Teams channel**: Add a Bolt-based Slack app as an alternative to web chat
5. **ServiceNow integration**: Map `create_human_handoff` to actual ServiceNow incident via Table API
6. **Confidence thresholds**: Agent should express explicit confidence level and only act if above threshold
7. **Cost tracking**: Log token usage per case to optimize long-running sessions
8. **Streaming tool result summaries**: Show users what each tool found, not just that it was called

## Production Architecture Notes

For production deployment:
- **Auth**: Replace mock user selector with Okta OIDC (user identity from JWT)
- **Storage**: PostgreSQL for case store + audit log; Redis for session cache
- **Channels**: Slack Bolt app + Teams bot + web chat all hit the same Conversation Service
- **ITSM**: Escalation creates ServiceNow incidents via REST API
- **Observability**: Phoenix → production Phoenix Cloud or self-hosted
- **Deployment**: Containerized FastAPI on Cloud Run / ECS; Vite build on CDN
