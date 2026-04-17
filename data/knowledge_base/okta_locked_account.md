# Okta Account Locked Out — Troubleshooting Runbook

## Article ID
`kb-001`

## Category
Account / Login

## Symptoms
- Employee cannot log into Okta despite entering correct password
- Browser shows: "Your account is locked due to too many failed sign-in attempts"
- Error code: `E0000119` in Okta system logs
- Employee may have been working after hours or traveling to a new location

## Possible Causes
1. Too many failed login attempts (default threshold: 5 attempts within 2 hours)
2. Suspicious sign-in location triggered automatic lockout
3. Session token corruption after network interruption
4. Concurrent login attempts from multiple devices/locations

## Prerequisites Before Resolving
- Confirm employee identity (user_id + email match in directory)
- Verify Okta service is healthy (not a platform outage)
- Check if lockout was triggered by suspicious activity (security flag)

## Diagnostic Steps
1. Check user account status via User Directory (`status` field should be `LOCKED_OUT`)
2. Check Okta system status for any ongoing incidents
3. Review recent failed login attempts count in resolution history
4. Check if user's location changed recently (travel / VPN)

## Resolution Steps (Agent Can Execute)
If `status == LOCKED_OUT` AND Okta is healthy AND no security flag:
1. **Confirm with user** before proceeding
2. Execute `unlock_okta_account` action
3. Instruct user to:
   - Clear browser Cache & Cookies
   - Open Incognito/Private window
   - Navigate to `https://company.okta.com`
   - Use new password (cannot reuse last 5 passwords)
   - Complete MFA verification

## Escalation Criteria
- Lockout was triggered by a security flag (possible account compromise)
- MFA device is also unavailable (cannot complete second factor)
- Account shows `SUSPENDED` status (requires Admin action)
- User reports they did NOT attempt to log in (possible credential stuffing)

## Expected Resolution Time
- Self-service unlock: 2-5 minutes
- Human-assisted: 15-30 minutes

## Related Articles
- `kb-002`: Password Reset Still Not Working After Reset
- `kb-003`: MFA Push Not Arriving / MFA Re-enrollment
