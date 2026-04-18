# Okta Account Locked Out — Troubleshooting Runbook

## Article ID
`kb-001`

## Category
Account / Login

## Overview
Okta is the company's primary Identity Provider (IdP) for SSO. An Okta lockout prevents the employee from accessing **all** SSO-connected systems including Jira, Confluence, GitHub, Snowflake, Grafana, Salesforce, and all internal tools. A lockout must be resolved promptly as it is a full work stoppage.

## Symptoms
- Employee cannot log into Okta despite entering correct password
- Browser shows: "Your account is locked due to too many failed sign-in attempts"
- Browser shows: "Account locked — contact your IT administrator"
- Error code: `E0000119` in Okta system logs
- Employee may have been working after hours or traveling to a new location
- All downstream SSO apps (Jira, Confluence, GitHub, Snowflake, Grafana) also inaccessible
- Employee may report "my computer won't log in" (Windows Hello / Mac SSO also uses Okta)

## Possible Causes

| Cause | Likelihood | Notes |
|-------|------------|-------|
| Too many failed password attempts | Very High | Default: 5 attempts within 2 hours |
| Forgotten password after return from vacation | High | Common after holidays or long leaves |
| Browser autofill with stale password | High | Especially on shared or recently reset browsers |
| Suspicious sign-in location triggered auto-lockout | Medium | Security policy: new country or impossible travel |
| Session token corruption after network interruption | Medium | VPN-related mid-session disconnect |
| Concurrent login attempts from multiple devices | Low | Multiple synced devices trying at same time |
| Automated system (CI/CD pipeline) using stale service account credentials | Low | Non-human actor locking human account by mistake |
| Account locked by admin due to security investigation | Low | Requires security team clearance before unlock |

## Prerequisites Before Resolving

**ALWAYS perform these checks first — do not skip:**
1. **Confirm employee identity**: Match `user_id` + `email` in user directory — they must match exactly
2. **Verify Okta service health**: Check `check_system_status(services=["okta"])` — a platform outage means the lockout is a side-effect, not the root cause
3. **Check for security flag**: If the lockout message says "suspicious activity" or if Okta logs show an impossible travel event, DO NOT self-service unlock — escalate immediately
4. **Check probationary status**: New employees within first 30 days have additional verification requirements
5. **Check if VPN is also down**: If the user has a VPN problem + Okta lockout, resolve VPN first; Okta may unlock on its own once the network is stable

## Diagnostic Steps

1. **Lookup user profile**: Call `lookup_user` to get `okta_status`, `email`, `department`, `location`, `probationary`
2. **Check Okta system health**: Call `check_system_status(services=["okta"])` — if degraded, the lockout might be a symptom
3. **Check VPN status (if user is remote)**: Call `check_system_status(services=["vpn"])` — remote users on VPN issues can accumulate retries
4. **Search resolution history**: Call `search_resolution_history(symptoms=["okta locked", "account locked"])` to find similar patterns
5. **Search knowledge base**: Call `search_kb(query="okta locked account", issue_type="account_login")`
6. **Determine scope**: Ask user — "Are you in the office or remote? Did you just return from travel?"

## Resolution Steps (Agent Can Execute)

### Standard Unlock (Most Common Case)
**Conditions**: `okta_status == LOCKED_OUT` AND Okta is healthy AND no security flag AND identity confirmed

**Step 1**: Confirm with user before proceeding:
> "I've verified your identity and Okta is healthy. I'm going to unlock your account now — can I proceed?"

**Step 2**: Execute `unlock_okta_account` action with `{"target_user_id": "<user_id>"}`

**Step 3**: Post-unlock instructions for user:
1. Clear browser cache and cookies (or use Incognito/Private window)
2. Navigate to `https://company.okta.com`
3. Use your **current** password (not a new one — only reset if you also don't know the password)
4. Complete MFA verification (Okta Verify push or TOTP code)
5. If login succeeds, all downstream tools (Jira, GitHub, Snowflake, etc.) will automatically restore access

**Step 4**: Also send a password reset link if the user **also forgot their password**:
- Execute `generate_password_reset_link` action
- Remind user: Link expires in **60 minutes**, single-use only

### Unlock + Password Reset (User Forgot Password)
If user says they don't remember their current password:
1. Execute `unlock_okta_account` first (account must be unlocked before reset works)
2. Execute `generate_password_reset_link` immediately after

### Remote Worker Unlock Verification
For remote employees:
- Extra identity check: ask last 4 digits of employee badge number OR verify a recent IT ticket number
- If user seems unfamiliar with basic details → escalate, do not unlock

## Password Complexity Requirements (Remind User)
- Minimum 12 characters
- At least 1 uppercase, 1 lowercase, 1 number, 1 special character (`!@#$%^&*`)
- Cannot contain username or email address parts
- Cannot reuse any of the last **5** passwords
- Maximum age: 90 days (system enforces rotation)

## Downstream Impact After Unlock
Once Okta is unlocked, the following downstream SSO sessions auto-restore within **2-5 minutes**:
- ✅ Jira / Confluence (Atlassian Cloud SSO)
- ✅ GitHub Enterprise (SAML SSO via Okta)
- ✅ Snowflake (Okta SAML connection)
- ✅ Grafana (OAuth via Okta)
- ✅ Salesforce (SAML)
- ✅ Slack (SAML optional, may need re-auth)
- ⚠️ Windows Hello / Mac SSO: may require logout-login on device

## Escalation Criteria

| Condition | Action |
|-----------|--------|
| Lockout triggered by security flag / suspicious activity | Escalate to security team immediately |
| MFA device unavailable (cannot complete 2nd factor after unlock) | Escalate to IT admin for MFA reset |
| Account shows `SUSPENDED` status (not `LOCKED_OUT`) | Escalate — requires Admin action, not same as lockout |
| User reports they did NOT attempt to log in (possible credential stuffing / phishing) | Escalate as security incident |
| 3+ lockouts in same day for same user | Escalate — possible targeted attack or broken automation |
| User is in probationary period AND from a new location | Extra verification required before unlock |
| Security team has an open investigation on this user | Do NOT unlock — check with security first |

## Expected Resolution Time
- Standard self-service unlock (agent): 2-5 minutes
- Unlock + password reset: 5-10 minutes
- Human-assisted (security flag): 15-60 minutes
- Suspended account (admin action): 1-4 hours

## Common Mistakes to Avoid
- ❌ Do NOT unlock without confirming identity — this is a security-sensitive operation
- ❌ Do NOT send password reset before unlocking — the reset link will not work on a locked account
- ❌ Do NOT assume all downstream apps are broken just from Okta status — always check Okta first
- ❌ Do NOT dismiss a security-triggered lockout as routine

## Related Articles
- `kb-002`: Password Reset Still Not Working After Reset
- `kb-003`: MFA Push Not Arriving / MFA Re-enrollment
- `kb-008`: New Employee Onboarding & First-Day Access Issues
- `kb-009`: GitHub Access Issues (often related to Okta SSO)
