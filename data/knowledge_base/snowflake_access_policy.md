# Snowflake Access Policy — Runbook

## Article ID
`kb-006`

## Category
Access / Permissions — Snowflake

## Overview
Snowflake is our primary data warehouse. Access is governed by data classification and role-based policies enforced by the Data Platform team.

## Access Tiers

| Tier | Who Can Access | Agent Can Grant? | Approval Required |
|------|---------------|-----------------|-------------------|
| `snowflake_dev` | All Data/Analytics/Engineering employees | ✅ Yes (auto) | None for standard roles |
| `snowflake_staging` | Data Engineering, Data Analytics | ✅ Yes (auto) | Manager confirmation |
| `snowflake_prod_read` | Senior DE/DA (L4+), Data Science | ❌ No | Manager + Data Platform Owner |
| `snowflake_prod_write` | Principal+ Engineers only | ❌ No | Manager + Data Platform Owner + CISO |

## Role-Based Eligibility Check

**Auto-grantable (`snowflake_dev`, `snowflake_staging`)**:
- Employee must be in: `data_engineering`, `data_analytics`, `data_science`, `software_engineering`, `devops`
- Employment type: full-time or contractor with data provisions
- Must NOT be in probationary period (first 30 days)

**Requires approval (`snowflake_prod_*`)**:
- Request submitted as ticket to Data Platform team
- Manager must approve within 2 business days
- Data Platform Owner reviews access justification
- Access granted with 90-day expiry (renewable)

## Request Steps (Auto-granted tiers)

1. Agent verifies user's department and role eligibility
2. Agent checks if user already has this access (from `get_user_access`)
3. Agent checks user is not in probationary period
4. If eligible: execute `submit_access_request` for auto-processing
5. Access typically provisioned within 5 minutes
6. Confirmation email sent to user's company email

## Request Steps (Manual approval tiers)

1. Agent verifies user's eligibility for the role level
2. Agent explains that manual approval is required
3. Agent creates a handoff request with justification details
4. User gets ticket number and expected timeline (2 business days)

## Common Issues

- **Already has access**: Check `get_user_access` — user may have inherited access via group membership (e.g., `data-engineering` group already has `snowflake_dev`)
- **Probationary period**: New employees in first 30 days must wait or get manager exception
- **Contractor access**: Requires explicit approval even for dev tier

## Data Classification Notes
- PII data in Snowflake: only accessible with data governance sign-off
- HIPAA datasets: requires security training completion (checked via HR system)
- Financial data: CFO approval required

## Related Articles
- `kb-007`: Grafana Dashboard Access Runbook
