# Grafana Dashboard Access Runbook

## Article ID
`kb-007`

## Category
Access / Permissions — Grafana

## Overview
Grafana is our internal metrics and observability platform. Access is organized by team dashboards and organization-wide dashboards.

## Access Tiers

| Role | Scope | Agent Can Grant? | Approval |
|------|-------|-----------------|----------|
| `grafana_viewer` | View org-wide dashboards | ✅ Yes (auto) | None |
| `grafana_editor` | Edit/create dashboards | ✅ Yes (auto) | Manager confirmation |
| `grafana_admin` | Admin all dashboards | ❌ No | IT Manager + Team Lead |
| Team-specific dashboards | View specific team folder | ✅ Yes (auto) | Team Lead confirmation |

## Auto-Grantable Access

**`grafana_viewer`** — Any full-time employee or contractor:
- No approval needed
- Agent can grant immediately
- Covers all general dashboards (business metrics, system health, team OKRs)

**`grafana_editor`** — Engineers, Data, DevOps, Analytics:
- Manager notification sent (not approval required)
- Agent can grant if user is in eligible department
- Covers creating personal/team dashboards

**Team-specific folder access**:
- User must be a member of the requesting team
- Agent verifies group membership in user directory
- Grant is immediate

## Request Steps (Auto-granted)

1. Agent checks user's current Grafana access via `get_user_access`
2. If user already has adequate access → inform them
3. If requesting viewer: grant immediately via `submit_access_request`
4. If requesting editor: notify manager via email, then grant
5. Access takes effect within 2-3 minutes

## Request Steps (Admin — Manual)

1. Agent explains admin requires IT Manager approval
2. Creates escalation with justification
3. Expected: 1-3 business days

## Common Issues

- **SSO not configured**: New employees may need SSO link first (Okta → Grafana app assignment). Agent can trigger this as part of access grant.
- **Dashboard not visible**: May be a specific team folder issue. Check team group membership.
- **Can view but not edit**: User has `viewer` role but needs `editor`. Agent can upgrade.

## Grafana URL
Internal: `https://grafana.company.com` (requires VPN or office network)

## Related Articles
- `kb-006`: Snowflake Access Policy
