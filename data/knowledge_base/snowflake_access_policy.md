# Snowflake Access Policy — Runbook

## Article ID
`kb-006`

## Category
Access / Permissions — Snowflake

## Overview
Snowflake is the company's primary data warehouse. It contains datasets ranging from public business metrics to highly sensitive PII and financial records. Access is governed by strict data classification and role-based policies enforced jointly by the **Data Platform team** and **InfoSec**. All access, even read-only, must be justified.

Snowflake is accessible via:
- Web: `https://company.snowflakecomputing.com`
- Internal endpoint (requires VPN): `snowflake.company.internal`
- CLI / drivers: Use SSO auth (`snowsql --authenticator externalbrowser`)

**Important**: Snowflake access uses Okta SSO. If the user has an Okta lockout, resolve that first before troubleshooting Snowflake access. Also, VPN is required for the internal endpoint — check VPN status if Snowflake is unreachable.

## Access Tiers

| Tier | Description | Who Can Access | Agent Can Grant? | Approval Required |
|------|-------------|----------------|-----------------|-------------------|
| `snowflake_dev` | Dev environment, non-prod data | Data/Analytics/Engineering (FT, not probationary) | ✅ Yes (auto) | None |
| `snowflake_staging` | Staging data, near-prod | Data Engineering, Data Analytics | ✅ Yes (auto) | Manager notification |
| `snowflake_prod_read` | Production read-only | Senior DE/DA (L4+), Data Science, Principal Eng | ❌ No | Manager + Data Platform Owner |
| `snowflake_prod_write` | Production write | Principal+ Engineers, L6+ only | ❌ No | Manager + Data Platform Owner + CISO |
| `snowflake_pii_access` | Tables containing PII data | Any tier with data governance sign-off | ❌ No | DPO + Legal + Manager |
| `snowflake_financial` | Financial datasets | Finance team + authorized roles | ❌ No | CFO + Manager + Data Platform |

## Role-Based Eligibility Table

| Department | `snowflake_dev` | `snowflake_staging` | `snowflake_prod_read` | Notes |
|------------|----------------|--------------------|-----------------------|-------|
| data_engineering | ✅ | ✅ | L4+ only | Standard provisioning |
| data_analytics | ✅ | ✅ | L4+ only | Standard provisioning |
| data_science | ✅ | ✅ L3+ | L4+ only | Often needs prod for model training |
| software_engineering | ✅ | ❌ | ❌ | Dev access for query testing |
| devops | ✅ | L4+ | ❌ | Infrastructure scope only |
| finance | Limited | ❌ | ❌ | Separate `snowflake_financial` tier |
| sales | ❌ | ❌ | ❌ | No direct Snowflake access; use Salesforce reports |
| hr | ❌ | ❌ | ❌ | HR has separate anonymized data exports |
| security | Read-only audit | Read-only audit | ❌ | Security audit logs only |

## Prerequisite Checks Before Granting Access

**ALWAYS check these before any grant:**

1. **User identity**: `lookup_user` → confirm department, role, level, probationary status
2. **Current access**: `get_user_access(user_id, resource="snowflake")` — user may already have access via group inheritance
3. **Probationary period**: Users in first 30 days are ineligible (policy: `probationary == true`)
4. **Okta status**: If Okta is `LOCKED_OUT`, resolve Okta first — Snowflake uses Okta SSO
5. **VPN availability**: If user is remote, VPN must be working for the internal Snowflake endpoint
6. **Data classification check**: If user requests specific PII/financial tables, different approval chain applies

## Auto-Grantable: `snowflake_dev` Flow

```
Step 1: lookup_user → verify department ∈ [data_engineering, data_analytics, data_science, software_engineering, devops]
Step 2: Verify probationary == false (or probation_end_date has passed)
Step 3: get_user_access → check if already has snowflake_dev (via group or direct)
Step 4: If already has access → inform user + provide connection instructions
Step 5: If not yet granted → confirm with user, then execute submit_access_request
Step 6: Access provisioned within 5 minutes
Step 7: Confirmation email sent to company email
Step 8: Provide user with connection instructions (see below)
```

## Auto-Grantable: `snowflake_staging` Flow

```
Step 1: Same eligibility checks as snowflake_dev
Step 2: Verify department ∈ [data_engineering, data_analytics] (staging is narrower scope)
Step 3: Manager notification is sent automatically (not blocking — just informational)
Step 4: confirm with user, execute submit_access_request
Step 5: Access provisioned within 5 minutes
```

## Manual Approval Path: `snowflake_prod_read`

Required approvals (must happen in sequence):
1. **Manager approval**: Manager receives email, approves within 2 business days
2. **Data Platform Owner review**: Justification reviewed for necessity and appropriateness
3. **Access granted with 90-day expiry**: Renewable by same process
4. **Audit log created**: All prod access is logged for compliance

**Agent steps:**
1. Verify user level (L4+) and department eligibility
2. Explain the manual approval process to the user
3. Execute `submit_access_request` (this creates the approval workflow ticket)
4. Provide user with ticket number and expected timeline (2 business days)
5. User will receive email notification at each approval stage

## Connection Instructions (Post-Grant, for `snowflake_dev` / `snowflake_staging`)

**Web browser:**
1. Navigate to `https://company.snowflakecomputing.com`
2. Click "Sign in with SSO"
3. Enter company email → redirects to Okta → complete MFA
4. Select warehouse: `COMPUTE_WH_DEV` (dev) or `COMPUTE_WH_STAGING` (staging)

**SnowSQL CLI:**
```bash
snowsql -a company -u <email> --authenticator externalbrowser
```

**Python connector:**
```python
import snowflake.connector
conn = snowflake.connector.connect(
    account="company",
    authenticator="externalbrowser",  # Uses Okta SSO
    warehouse="COMPUTE_WH_DEV",
    database="DEV"
)
```

**Internal endpoint (VPN required):**
- Host: `snowflake.company.internal`
- Requires VPN to be connected first

## Common Issues & Resolutions

### Issue: "I can log into Snowflake but can't see my team's database"
- **Cause**: Wrong database/schema selected, or role not assigned
- **Resolution**: Check `get_user_access` → verify specific database roles, not just general access
- Agent may need to grant specific schema-level access as a second request

### Issue: "Snowflake page loaded but shows Access Denied on all queries"
- **Cause**: Access was granted but wrong default role active in session
- **Resolution**: Run `USE ROLE SNOWFLAKE_DEV;` in Snowflake worksheet
- If that fails → access was not properly provisioned, re-check `get_user_access`

### Issue: "Snowflake website won't load at all"
- **Cause 1**: VPN is required for internal endpoint and user is remote without VPN → fix VPN first
- **Cause 2**: Okta is down → Snowflake SSO fails → check `check_system_status(services=["okta", "snowflake"])`
- **Cause 3**: Snowflake service itself is degraded → check system status

### Issue: "I'm a data scientist and I need prod access for model training"
- Likely `snowflake_prod_read` or `snowflake_staging` depending on level
- Must follow manual approval path for prod
- Agent should check current access level, then initiate appropriate request

### Issue: "Contractor asking for Snowflake access"
- Contractors require **explicit** manager approval even for `snowflake_dev` tier
- Agent should NOT auto-grant to contractors — verify employment type first
- `lookup_user` → check `employment_type` field — if `contractor` → manual approval required

### Issue: "New employee (in probation) needs access for their work"
- Standard policy: wait until probation ends (day 31)
- Exception: Manager can request early access waiver → agent must escalate
- Explain the policy, capture the exception request, execute `create_human_handoff`

## Data Classification Notes

| Data Type | Classification | Special Requirements |
|-----------|----------------|---------------------|
| Business KPIs, dashboards | Public (internal) | Standard access |
| Customer names, emails | PII | DPO + Legal sign-off |
| Credit card, payments | PCI-DSS | PCI compliance training required |
| Healthcare data | HIPAA | HIPAA training completion (checked via HR system) |
| Employee salary/HR data | Confidential | HR + Legal only |
| Financial statements | Restricted | CFO approval + Finance manager |

## Escalation Criteria

| Condition | Action |
|-----------|--------|
| `snowflake_prod_read` or higher request | Manual approval workflow — escalate |
| Contractor requesting any access | Manual approval required |
| PII/financial/HIPAA data access | Escalate with data classification justification |
| User on probation, manager requests exception | Escalate for manager exception process |
| 3+ failed Snowflake login attempts (may lock Okta session) | Check Okta status, resolve first |
| Sales/HR/non-technical departments requesting prod write | Likely policy violation — escalate and document |

## Expected Resolution Time

| Access Type | Time |
|-------------|------|
| `snowflake_dev` auto-grant | 5 minutes |
| `snowflake_staging` auto-grant | 5 minutes |
| `snowflake_prod_read` manual | 1-2 business days |
| `snowflake_prod_write` manual | 3-5 business days |
| PII/HIPAA exception | 5-10 business days |

## Related Articles
- `kb-001`: Okta Locked Out (resolve first if Snowflake SSO fails)
- `kb-004`: VPN Disconnection (required for internal Snowflake endpoint)
- `kb-007`: Grafana Dashboard Access (similar access tier model)
- `kb-010`: GitHub Access Issues
