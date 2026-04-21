# IT Support Agent — AI-Powered IT Helpdesk

An **agentic AI system** that replaces the traditional IT ticket queue. Employees describe their IT problem in natural language and the agent investigates, diagnoses, and resolves — or escalates with full context — in minutes.

## Problem Scope

Three high-value, multi-source-reasoning IT problem domains:

| Domain | Examples |
|--------|---------|
| **Account / Login** | Okta lockout, password reset not working, MFA push failure |
| **VPN / Network** | VPN disconnects every 10 min, regional gateway outage, office network issue |
| **Access / Permissions** | Snowflake/Grafana/GitHub/Jira access requests, policy checking, auto-grant vs. escalation |

These domains were intentionally chosen because they **require multi-source reasoning** — not a single lookup — and they naturally exercise every agentic behavior the assignment asks for.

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

### 1. Clone and Configure Environment

```bash
git clone <repo>
cd homework-agent
cp .env.example .env
# Edit .env and set OPENAI_API_KEY=sk-...
```

### 2. Build and Start with Docker

```bash
docker compose up --build -d
```

This starts:
- Frontend + reverse proxy on `http://localhost`
- Backend API (internal) at `backend:8000`, reachable externally via `http://localhost/api`

### 3. Verify Services

```bash
docker compose ps
curl http://localhost/api/health
```

### 4. Open the App

Visit **http://localhost** — select a demo employee from the sidebar, then type your IT problem.

### 5. Useful Docker Commands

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

The project ships two complementary evaluation systems.

### 1. Deterministic Eval (`run_eval`)

Boolean pass/fail checks: required tools called, escalation decision, action offered, keyword presence.

```bash
# Run all 12 test cases
python -m eval.run_eval

# Run a specific test
python -m eval.run_eval --test-id TC-001

# Verbose output
python -m eval.run_eval --verbose
```

Expected: **9+/12 pass rate** (some cases require good LLM reasoning so ±1 is normal variance).

### 2. ADK-Style Scored Eval (`adk_eval`)

Inspired by [Google ADK's evaluation framework](https://google.github.io/adk-docs/evaluate/), this runner scores three continuous criteria per eval case and compares them against configurable thresholds:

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

**Key difference from `run_eval`:** `run_eval` gives a hard PASS/FAIL based on boolean checks (tool called or not). `adk_eval` gives a scored, graded assessment that can catch partial correctness — e.g. the agent used the right tools but gave a response that only partially matched the expected resolution.

### Phoenix SDK Experiments

```bash
# Sync the labeled local test cases into Phoenix as a dataset
python -m eval.phoenix_experiment --sync-dataset

# Run a Phoenix experiment against the full dataset
python -m eval.phoenix_experiment --run

# Dry-run a small Phoenix sample locally before sending the full experiment
python -m eval.phoenix_experiment --run --dry-run 3

# Run a single Phoenix test case
python -m eval.phoenix_experiment --run --test-id TC-008
```

Phoenix experiment runner uses the local `eval/test_cases.json` dataset, uploads it to Phoenix, and scores runs with a mix of deterministic checks plus Phoenix LLM evaluators for tool selection, tool invocation, final outcome quality, and escalation correctness.

## Observability

Phoenix tracing automatically captures:
- OpenAI Agents SDK runs, tool calls, and model calls via OpenInference instrumentation
- Direct OpenAI client calls used outside the agents runner
- Session/user metadata and project grouping for each chat run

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




然后搜索知识的工具，可以参考 claude code 里面相关的东西，用 grep 关键字做搜索,  这样可以吗？ 你可以网上 search 一下如何做。
然后 Prompt 可以单独做一个文件夹存放Prompt
tracing 使用  phoenix ：https://github.com/Arize-ai/phoenix
