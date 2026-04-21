# GitHub Enterprise Access Issues — Runbook

## Article ID
`kb-010`

## Category
Access / Permissions — GitHub

## Overview
The company uses **GitHub Enterprise** (cloud-hosted, at `https://github.company.com`) for all source code repositories, CI/CD pipelines, and infrastructure-as-code. GitHub access is controlled via Okta SSO (SAML) and GitHub teams managed by repository owners.

**Critical dependency**: GitHub Enterprise uses Okta SAML for authentication. If Okta is locked or Okta SSO is misconfigured, GitHub will be completely inaccessible. **Always check Okta status first.**

**VPN dependency**: Some GitHub Enterprise features require VPN when off-campus:
- GitHub Actions self-hosted runners (internal network access)
- Webhook deliveries to internal systems
- GitHub Enterprise Admin console

## GitHub Access Tiers

| Access Level | Scope | Agent Can Grant? | Approval Required |
|-------------|-------|-----------------|-------------------|
| `github_read` | Clone/view any internal repo | ✅ Yes (auto) | None (post-probation) |
| `github_write` | Push to repos in assigned teams | ✅ Yes (auto) | Manager notification |
| `github_admin` | Repository admin (settings, branch protection) | ❌ No | Manager + IT |
| `github_org_owner` | Org-level admin | ❌ No | CTO approval |
| Team membership | Access specific team repos | ✅ Yes (auto, if team lead confirms) | Team lead notification |

## Symptoms

- "Sign in with SAML SSO" fails → redirects to Okta → Okta error
- GitHub shows 404 on organization URL (`https://github.company.com/company`)
- Can view repos but cannot push (read-only access)
- Pull request reviews not assignable (insufficient permissions on that repo)
- GitHub Actions failing with "Runner not available" (VPN-dependent self-hosted runner)
- CI/CD pipeline cannot authenticate to internal services (token issue, not VPN)
- "This organization has enabled SAML SSO" banner but user has not authenticated via SAML

## Diagnostic Steps

1. **Check Okta status** (GitHub uses Okta SAML):
   - `check_system_status(services=["okta"])`
   - If Okta is degraded → GitHub SAML auth will fail → fix Okta first

2. **Check GitHub service status**:
   - `check_system_status(services=["github"])`
   - If GitHub Enterprise itself is degraded → inform user, nothing to do but wait

3. **Lookup user profile and current access**:
   - `lookup_user` → check department, level, probationary status
   - `get_user_access(user_id, resource="github")` → check current GitHub access level

4. **Identify the specific problem**:
   - "Can't log in at all" → Okta SAML issue (resolve Okta first)
   - "Can view but not push" → Need `github_write` for their team/repo
   - "404 on org URL" → Not added to GitHub organization → provisioning issue
   - "Specific repo not accessible" → Team membership or repo permission issue

5. **Check VPN if Actions/runners are involved**:
   - `check_system_status(services=["vpn"])`
   - Self-hosted runners are on internal network; VPN required for remote trigger

## Resolution Paths

### Path 1: GitHub Login Fails (Okta SAML issue)
**Symptoms**: Clicking "Sign in with SAML" redirects to Okta, then fails or loops

**Steps**:
1. Is the user's Okta account healthy? `check_system_status(services=["okta"])` + `lookup_user`
2. If Okta `LOCKED_OUT` → resolve Okta lockout first (see `kb-001`)
3. If Okta healthy but GitHub SAML fails → likely stale browser session:
   - Clear cookies for `github.company.com` and `company.okta.com`
   - Try Incognito window
   - Re-authenticate to Okta first, then navigate to GitHub
4. If still failing → user may not have the GitHub app assigned in Okta → escalate to IT Ops

### Path 2: User Not in GitHub Organization (404 on org URL)
**Symptoms**: GitHub Enterprise URL returns 404 or "Organization not found"

**Steps**:
1. Check `get_user_access` — if `github_read` not in results → not yet added to organization
2. If not in probation → can auto-grant `github_read`:
   - Confirm with user, execute `submit_access_request` for `github_read`
   - User will receive Okta app assignment email
   - Must then authenticate via SAML once to activate GitHub account
3. If in probation → explain 30-day policy, log the request for post-probation

**Post-grant activation steps** (user must do this):
1. Go to `https://github.company.com`
2. Click "Sign in with SAML SSO"
3. Authenticate with Okta
4. Accept organization invitation (if shown)
5. All team-provisioned repos will appear within 5 minutes

### Path 3: Can View But Cannot Push (`github_read` → `github_write`)
**Symptoms**: User can clone and view repos but PRs fail or push is rejected

**Eligibility**:
- Department: Any engineering or technical (software_engineering, devops, data_engineering, data_science)
- Not probationary (must be past Day 30)
- Manager will be notified automatically

**Steps**:
1. `lookup_user` → verify eligibility
2. `get_user_access` → confirm current access is `github_read`
3. Confirm with user they need write access for their current project
4. Execute `submit_access_request` for `github_write`
5. Manager notified automatically; access granted immediately if eligible
6. User may need to refresh their GitHub session (log out and back in)

### Path 4: Cannot Access Specific Team Repository
**Symptoms**: User has `github_write` globally but a specific repo returns "Access Denied"

**Cause**: Repository has restricted team membership. GitHub permissions are hierarchical — org-level write does not override repo-level restrictions.

**Steps**:
1. Ask user: "Which repository and which team owns it?"
2. `search_kb(query="github team repo access", issue_type="access_permission")`
3. Agent cannot auto-grant repo-level permissions — this requires the **repository owner or team lead** to add the user to the team
4. Execute `create_human_handoff` with details: user ID, target repo, requesting team
5. Team lead will receive notification and can add user via GitHub Teams UI

### Path 5: GitHub Actions / CI Failing (VPN Related)
**Symptoms**: GitHub Actions jobs fail with "connection refused" or "unable to reach internal service"

**Cause**: Self-hosted runners on internal network need VPN / internal routing. This is an infrastructure issue, not a user permission issue.

**Steps**:
1. `check_system_status(services=["vpn", "github"])` — check both
2. If this is a developer's local dev setup triggering remote runner → VPN might be needed on local machine for webhook testing
3. If this is a CI/CD pipeline issue → escalate to DevOps/Platform team
4. This is almost always a DevOps/infra issue, not an IT support issue → `create_human_handoff`

### Path 6: SAML Token Expired ("This organization requires SAML" banner)
**Symptoms**: User sees "To access this organization, you must authenticate with SAML SSO" banner on GitHub

**Cause**: GitHub SAML sessions expire every 24 hours. Standard behavior, not a bug.

**Steps**:
1. Inform user this is normal: SAML tokens expire daily
2. User needs to re-authenticate:
   - Go to `https://github.company.com` → click "Sign in with SAML SSO"
   - Or: GitHub Settings → Applications → Authorized OAuth Apps → Re-authorize
3. After re-auth, all access is restored immediately

## Probationary Rules for GitHub

| Access | Probationary (0-30 days) | Post-Probationary |
|--------|--------------------------|-------------------|
| `github_read` | ❌ Wait (provisioned by IT by Day 3, but write blocked) | ✅ Auto-grant |
| `github_write` | ❌ Not eligible | ✅ Auto-grant (eligible dept) |
| Team membership | ❌ Only with manager exception | ✅ With team lead confirmation |

> **Note**: New employees should receive `github_read` automatically by Day 3 via IT provisioning. If they don't have it by Day 5, escalate to IT Ops.

## Common Errors Reference

| Error Message | Likely Cause | Resolution |
|---------------|-------------|------------|
| "SAML SSO sign-in required" | Token expired | Re-authenticate via SAML |
| "Repository not found" or 404 | Not in org or team | Grant org access or team membership |
| "Protected branch update failed" | Insufficient permissions | Need `github_write` or specific branch permission |
| "Remote: Permission to X/Y.git denied to user" | Read-only access | Upgrade to `github_write` |
| "Actions job: Unable to connect to runner" | VPN issue, runner offline | Check VPN + escalate to DevOps |
| "Sign in with SAML" loops | Okta session issue or Okta SAML misconfigured | Clear cookies, check Okta status |

## Interconnections with Other Issues

GitHub access can be blocked by multiple layers simultaneously:

```
Cannot access GitHub?
├── Okta locked/down → fix Okta first (kb-001)
├── VPN disconnected (for some features) → fix VPN first (kb-004)
├── Not in GitHub organization → grant github_read
├── No write permission → grant github_write
└── Repo-level restriction → escalate to team lead
```

## Escalation Criteria

| Condition | Action |
|-----------|--------|
| GitHub SAML misconfigured at org level | Escalate to IT Ops immediately (affects all users) |
| User not added to org after Day 5 | Escalate to IT Ops (provisioning failure) |
| Team/repo permissions issue | Escalate to repository owner / team lead |
| GitHub Actions CI/CD failures | Escalate to DevOps/Platform team |
| GitHub account merged/suspended | Escalate to IT Ops + security |

## Expected Resolution Time

| Scenario | ETA |
|----------|-----|
| SAML re-authentication (user action) | 2 minutes |
| `github_read` grant | 5 minutes |
| `github_write` grant | 5-10 minutes |
| Team membership (team lead action) | 30 min - 4 hours |
| IT Ops provisioning fix | 2-8 hours |
| Infrastructure/CI issue | Hours to days |

## Related Articles
- `kb-001`: Okta Locked Out (resolve before GitHub SAML)
- `kb-004`: VPN Disconnection (VPN required for some GitHub Enterprise features)
- `kb-006`: Snowflake Access Policy (similar access tier model)
- `kb-008`: New Employee Onboarding (GitHub provisioning timeline)
