# New Employee Onboarding — First-Day Access Issues Runbook

## Article ID
`kb-008`

## Category
Account / Login | Access / Permissions | Network / VPN

## Overview
New employee onboarding IT issues are **multi-domain** — a single new hire often needs help with Okta setup, VPN configuration, **and** tool access provisioning in the same conversation. This runbook covers the complete first-day checklist and common failure modes. Expect to engage **Account Agent, Network Agent, and Permission Agent** in the same support session.

## Symptoms
- New employee cannot log into anything on their first day
- "Account not found" when trying to sign into Okta
- VPN asks for credentials but new employee was never given them
- Slack / Jira / Confluence accessible but GitHub, Snowflake, or Grafana are not
- New hire's laptop was not pre-configured with VPN client
- Employee was provisioned with wrong department (affects auto-access rules)
- MFA enrollment never triggered (never received setup email)

## First-Day IT Checklist (Reference for Agent)

| System | Expected Status | Who Provisions | Timeline |
|--------|----------------|----------------|----------|
| Okta account | Active on Day 1 | IT Ops (auto) | T-1 day before start |
| MFA enrollment | Completed before first login | Employee (self-service) | First login |
| VPN client | Pre-installed on company laptop | IT / MDM | Day 1 morning |
| Slack | Active | HR / IT auto-sync | T-1 before start |
| Jira / Confluence | Active | HR / IT auto-sync | Day 1 |
| GitHub Enterprise | Active (basic read) | IT | Day 1-3 |
| Snowflake (dev) | Only for data roles, post-probation | Data Platform team | Day 31+ |
| Grafana (viewer) | Available on request | Self-service (agent can grant) | Any time post-probation |
| Email (Google Workspace) | Active | IT | Day 1 |

## Common Failure Scenarios and Resolutions

### Scenario 1: Okta Account Not Found / Provisioning Delayed
**Symptom**: Employee tries to log in but Okta says "user not found" or "no account associated with this email"

**Cause**: IT Ops provisioning job ran before HR finalized the employee record, or HR submitted the form late.

**Resolution**:
1. `lookup_user` by email → if not found, provisioning has not completed
2. Ask employee: "When did you receive your Okta welcome email?"
   - If no welcome email → provisioning not started → escalate to IT Ops (`it-ops@company.com`)
   - If email received → check email link for expiry (Okta activation links expire in **72 hours**)
3. If activation link expired: execute `create_human_handoff` with note "New hire activation link expired — needs fresh Okta activation link"
4. IT Ops typically resolves within 2-4 hours

### Scenario 2: MFA Not Configured / Setup Email Not Received
**Symptom**: Employee activated Okta password but cannot complete MFA (no phone configured)

**Cause**: MFA setup prompt was skipped or setup email went to spam

**Resolution**:
1. Agent CANNOT configure MFA remotely — this requires IT admin
2. Inform employee: "MFA setup can be completed by visiting [https://company.okta.com/enduser/settings](https://company.okta.com/enduser/settings) after IT admin sends a new enrollment link"
3. Execute `create_human_handoff` with details: new employee, MFA never configured
4. IT will send fresh MFA enrollment push notification within 1 hour

### Scenario 3: VPN Not Working / Never Installed
**Symptom**: Employee on personal machine or pre-imaged laptop without VPN

**Resolution**:
1. For company-issued laptop: VPN should be pre-installed. If missing → MDM policy did not apply → escalate to IT Ops
2. For BYOD (own device — approved for some roles):
   - AnyConnect: `https://it.company.com/vpn` → Windows installer
   - GlobalProtect: `https://it.company.com/vpn` → Mac installer
   - Employee needs company email + Okta credentials to authenticate download
3. VPN gateway for new users (first time): `vpn-onboarding.company.com` (lower latency, dedicated for new enrollments)
4. VPN configuration file download: Employee must be authenticated into Okta first (chicken-and-egg: solve Okta first)

**New Employee VPN Setup Steps (in order):**
1. Log into Okta web (`https://company.okta.com`) on browser first
2. Navigate to Okta App "VPN Client" → download for your OS
3. Install VPN client
4. Open VPN → enter gateway: `vpn-onboarding.company.com`
5. Auth with Okta credentials + MFA

### Scenario 4: Missing Tool Access (GitHub, Snowflake, Grafana Not Provisioned)
**Symptom**: Employee has Okta and VPN working but specific tools are not assigned

**Normal timing:**
- GitHub (basic read): Provisioned by Day 1-3 automatically by IT
- Snowflake (dev tier): Only for data roles, only after 30-day probation ends
- Grafana (viewer): Available on demand — agent can grant immediately

**Resolution by tool:**

| Tool | If Missing | Agent Can Fix? |
|------|------------|----------------|
| GitHub (read) | Escalate to IT Ops if >Day 3 | No — wait for auto-provision |
| GitHub (write) | Submit access request | Yes (see kb-010) |
| Snowflake (dev) | If probationary → explain policy; if not → grant | Yes if post-probation (see kb-006) |
| Grafana (viewer) | Grant immediately | Yes (see kb-007) |
| Jira / Confluence | Auto-provisioned; if missing → escalate | No — IT Ops ticket |
| Slack | Auto-provisioned; if missing → escalate | No — HR ticket |

### Scenario 5: Provisioned in Wrong Department (Affects Access)
**Symptom**: New hire is missing expected tool access; when checked, their department in directory is wrong

**Example**: Hired as Data Engineer but provisioned as "General Engineering" → no auto Snowflake access

**Resolution**:
1. `lookup_user` → check department field
2. If department is wrong → agent CANNOT update user records → escalate to IT Ops and HR
3. Execute `create_human_handoff`: "Employee [name] provisioned in wrong department. Expected: [correct dept]. Current: [wrong dept]. Affects: Snowflake, Grafana access entitlements."
4. After HR fixes → access will auto-provision within 4-8 hours

## Probationary Period Rules

| Access Type | Probationary? | Exception Possible? |
|-------------|--------------|---------------------|
| Okta, Email, Slack, Jira | ✅ Available Day 1 | N/A |
| VPN | ✅ Available Day 1 | N/A |
| GitHub (read) | ✅ Available by Day 3 | N/A |
| Snowflake (dev) | ❌ Wait until Day 31 | Yes — manager exception |
| Grafana (viewer) | ✅ Available immediately | N/A |
| Grafana (editor) | ❌ Wait until Day 31 | Yes — manager exception |
| GitHub (write) | ❌ Wait until Day 31 | Yes — manager exception |

## Escalation Criteria
- Okta account not found after Day 1 (8+ hours after start time) → IT Ops urgent ticket
- MFA cannot be set up (user never received setup email) → IT admin required
- Company laptop has no VPN installed → MDM failure → IT Ops
- Provisioned in wrong department → HR + IT Ops correction needed
- Any time new employee reports "I can't do anything" on Day 1 → create human handoff with full context

## Related Articles
- `kb-001`: Okta Account Locked Out (if Okta activated but then locked)
- `kb-003`: MFA Push Not Arriving (if MFA set up but not working)
- `kb-004`: VPN Disconnection
- `kb-006`: Snowflake Access Policy
- `kb-007`: Grafana Dashboard Access
- `kb-010`: GitHub Access Issues
