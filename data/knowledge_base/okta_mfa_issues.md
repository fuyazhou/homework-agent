# MFA Push Not Arriving / MFA Re-enrollment Runbook

## Article ID
`kb-003`

## Category
Account / Login — MFA

## Symptoms
- User does not receive Okta Verify push notification on their phone
- MFA push notification times out after 60 seconds
- User lost their phone or got a new device
- User reports 6-digit code from authenticator app is rejected
- Error: "Factor is not enrolled for the user"

## Possible Causes
1. Okta Verify app lost sync (common after phone OS update)
2. Device changed (new phone, replaced phone)
3. Time drift on device (TOTP codes require accurate device clock)
4. Network issue preventing push delivery to device
5. User is in a low-signal area blocking push notification
6. MFA factor was manually unenrolled by an admin

## Prerequisites Before Resolving
- Verify user identity thoroughly (this is a sensitive operation)
- Confirm which MFA method user is trying to use (Okta Verify push vs. TOTP vs. SMS)
- Check if Okta push notification service is healthy

## Diagnostic Steps
1. Check Okta system status for push notification service health
2. Ask user: Is this a new device or same device?
3. Ask user: Did the Okta Verify app get reinstalled recently?
4. Check user's enrolled MFA factors in directory

## Resolution Steps

### Case 1: Push delay (same device, app installed)
1. Ask user to open Okta Verify app manually
2. Check if a notification is waiting in the app (not in notification drawer)
3. Try SMS fallback if enrolled: send code via SMS instead
4. If still failing, force a new push attempt

### Case 2: New device or app reinstalled
⚠️ **This requires human approval — Agent CANNOT perform MFA reset**
1. Explain to user that MFA reset requires IT administrator verification
2. Escalate with user's identity confirmation and situation summary
3. IT will call/video-verify user identity before resetting

### Case 3: Time drift (TOTP codes rejected)
1. Ask user to check device date/time settings
2. Enable "automatic time" from network
3. Sync Okta Verify app (Settings → Accounts → Refresh)

### Case 4: Emergency access needed urgently
1. IT admin can generate a temporary bypass code (admin-only action)
2. Agent will escalate immediately with urgency flag

## Escalation Criteria (ALWAYS escalate MFA reset)
- **MFA reset is NOT agent-executable** — always requires human
- New device enrollment requires identity verification call
- User reports MFA codes being rejected for >24 hours
- Possible account compromise (MFA changed without user's knowledge)

## Expected Resolution Time
- Push delay fix: 2-5 minutes
- MFA re-enrollment (human): 15-30 minutes

## Related Articles
- `kb-001`: Okta Account Locked Out
- `kb-002`: Password Reset Still Not Working
