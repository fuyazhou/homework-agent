# Password Reset Still Not Working — Troubleshooting Runbook

## Article ID
`kb-002`

## Category
Account / Login

## Symptoms
- Employee reset their password but still cannot log in
- Okta shows "Invalid password" error despite using the new password
- Password reset email was received and link was used
- Error may occur immediately after reset or on first login attempt

## Possible Causes
1. Password reset link was already used (single-use tokens expire after 1 hour)
2. Browser cached the old password and is auto-filling it
3. Account is in `LOCKED_OUT` state even after reset (must also unlock)
4. New password does not meet complexity requirements (silently rejected by some browsers)
5. Multiple reset emails sent — only the latest link is valid
6. MFA enrollment required but not completed

## Prerequisites Before Resolving
- Confirm user received the reset email (check spam/junk)
- Confirm user clicked the most recent reset link (not an older one)
- Verify Okta service is healthy

## Diagnostic Steps
1. Check user `account_status` — may be `LOCKED_OUT` in addition to needing password reset
2. Check if a reset link was recently generated (within last 60 minutes)
3. Verify Okta system health
4. Check resolution history for similar patterns

## Resolution Steps (Agent Can Execute)
If issue is browser cache + old auto-fill:
1. Instruct user to clear browser cache and cookies
2. Open a new Incognito window
3. Try logging in again with the new password

If issue is expired/used reset link:
1. **Confirm with user** before generating new link
2. Execute `generate_password_reset_link` action
3. Ask user to check email (including spam folder) within 5 minutes
4. Remind user: link expires in 60 minutes, single use only

If account is also `LOCKED_OUT`:
1. Execute `unlock_okta_account` first
2. Then send new password reset link

Password complexity requirements:
- Minimum 12 characters
- At least 1 uppercase, 1 lowercase, 1 number, 1 special character
- Cannot contain username or email address
- Cannot reuse last 5 passwords

## Escalation Criteria
- Account has been reset 3+ times today without success
- User reports never receiving reset emails (mail delivery issue)
- MFA device unavailable (cannot complete enrollment after reset)
- Account shows `SUSPENDED` status

## Expected Resolution Time
- Browser cache issue: 2-3 minutes
- New reset link: 5-10 minutes
- Human-assisted: 20-30 minutes

## Related Articles
- `kb-001`: Okta Account Locked Out
- `kb-003`: MFA Push Not Arriving
