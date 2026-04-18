# VPN Disconnection Issues — Troubleshooting Runbook

## Article ID
`kb-004`

## Category
Network / VPN

## Overview
The company uses **Cisco AnyConnect** (Windows) and **Palo Alto GlobalProtect** (Mac) as VPN clients. VPN is required to access all internal tools when working outside an office. This includes Grafana, internal APIs, some Jira plugins, Snowflake internal endpoints, and the internal IT portal. VPN instability is one of the top-3 reported issues and is frequently regional.

## Symptoms
- VPN (Cisco AnyConnect / Palo Alto GlobalProtect) disconnects every 10-15 minutes
- VPN connects successfully but drops during use (especially during video calls)
- Cannot maintain stable VPN tunnel while working remotely
- Internal tools (Jira, Confluence, internal APIs) become unreachable even though VPN appears "connected"
- VPN reconnects automatically but disrupts active sessions (video calls, SSH tunnels drop)
- "Connection attempt has timed out" on initial connect
- "VPN establishment capability from a remote desktop is disabled" error (Citrix/RDP scenario)
- Grafana at `https://grafana.company.com` unreachable (requires VPN)
- Snowflake internal endpoint unreachable (some tenants use internal routing)

## Possible Causes

| Cause | Likelihood | Scope |
|-------|------------|-------|
| ISP or home router unstable connection | Very High | Single user |
| VPN session idle timeout (30 min default) | High | Single user |
| Router UDP port blocking (UDP 4500 throttled) | High | Single user |
| VPN gateway load balancing issue | Medium | Regional multi-user |
| Regional VPN gateway degradation | Medium | Regional multi-user |
| VPN client version outdated (major incompatibility) | Medium | Single user |
| Split-tunnel misconfiguration | Low | Single user |
| Local firewall/antivirus blocking VPN keepalive packets | Low | Single user |
| Sunday maintenance window certificate change | Low | All users (day-after) |
| Public WiFi (coffee shop, hotel) blocking UDP | High | Single user (location-specific) |
| DNS cache staleness after reconnect | Medium | Single user |

## Prerequisites Before Resolving

1. **Determine scope**: Is this one user or multiple users? Ask: "Are your office colleagues or team members also affected?"
2. **Get location**: Office, home, hotel, coffee shop, airplane WiFi, etc.
3. **Get client details**: OS (Windows/Mac) and VPN client (AnyConnect vs GlobalProtect) and version
4. **Check system status**: Always check VPN service health before blaming the client
5. **Check if Okta is also down**: If Okta has issues, VPN auth will fail too — check both

## Diagnostic Decision Tree

```
VPN issue reported
│
├─ [Multiple users affected?] YES → Regional/infrastructure incident
│   ├─ Check check_system_status(services=["vpn"], region=<region>)
│   └─ If incident confirmed → Provide workaround gateway, escalate
│
└─ [Single user only] →
    ├─ [Public WiFi / coffee shop?] YES → UDP blocked → Switch to TCP/SSL
    ├─ [Home network?] →
    │   ├─ Router restart first
    │   ├─ DNS flush
    │   └─ Protocol switch (UDP→TCP)
    ├─ [After Sunday maintenance?] YES → Certificate issue → Escalate to network team
    ├─ [Client outdated?] YES → Update from IT portal
    └─ [VPN connected but tools unreachable?] YES → DNS staleness → Flush DNS
```

## Detailed Diagnostic Steps

1. **Check VPN status globally**: `check_system_status(services=["vpn"])`
2. **Check regional VPN status**: `check_system_status(services=["vpn"], region=<user_location>)`
3. **Check Okta health** (VPN uses Okta for auth since Q1 2026): `check_system_status(services=["okta"])`
4. **Search resolution history** for similar location/symptoms: `search_resolution_history(symptoms=["vpn disconnect", <location>])`
5. **Identify pattern**: Ask user:
   - "Are you connected to home WiFi, office network, public WiFi, or mobile hotspot?"
   - "What OS and VPN client/version are you using?"
   - "Did this start after any update or the Sunday maintenance?"
   - "Does the VPN show 'Connected' but tools don't work, or does it actually drop?"

## Resolution Steps

### Case 1: Known Regional Outage (System Status Shows Degraded)
1. Confirm incident from `check_system_status` output
2. Inform user: *"There's an active incident with the [region] VPN gateway (Incident: [ID]). ETA: [time]."*
3. Provide workaround backup gateway:

| Region | Primary | Backup |
|--------|---------|--------|
| US-West | vpn-usw1.company.com | vpn-usw2.company.com |
| US-East | vpn-use1.company.com | vpn-use2.company.com |
| Chicago | vpn-chi1.company.com | vpn-chi2.company.com |
| Europe | vpn-eu1.company.com | vpn-eu2.company.com |

4. **AnyConnect users**: Preferences → Servers → Add backup gateway manually
5. **GlobalProtect (Mac) users**: Change gateway in GlobalProtect Settings → Gateways

### Case 2: Single User — Home Network
**Try in this order (each step takes 2-3 minutes):**

**Step 1: Router restart**
- Power off router for 30 seconds, wait for full restart (lights stable)
- Reconnect WiFi, then retry VPN

**Step 2: Protocol switch (UDP → TCP/SSL)**
- AnyConnect (Windows): Preferences → "Use SSL" checkbox
- GlobalProtect (Mac): Settings → Protocol → "Prefer SSL"
- *Why: Some routers throttle UDP 4500, but TCP 443 is rarely blocked*

**Step 3: DNS flush**
- Windows: `ipconfig /flushdns` (run as Administrator)
- Mac: `sudo dscacheutil -flushcache && sudo killall -HUP mDNSResponder`
- Then reconnect VPN

**Step 4: VPN client update**
- Download latest from internal IT portal: `https://it.company.com/vpn`
- Mac: Requires admin password (user may need to contact IT for admin rights)
- Windows: Download and run installer, no special permissions needed
- Restart required after update

**Step 5: Disable local firewall temporarily (testing only)**
- Windows: Control Panel → Windows Defender Firewall → Turn Off (temporarily)
- Mac: System Settings → Network → Firewall → Off (temporarily)
- Only for diagnosis — re-enable after testing

### Case 3: Public WiFi / Coffee Shop / Hotel
UDP traffic is commonly blocked on public networks.

1. Switch VPN to TCP/SSL mode immediately (see Case 2 Step 2)
2. If TCP/SSL fails, try mobile hotspot as a test
3. If hotspot works but WiFi doesn't → confirm network blocking, not a VPN issue
4. Some coffee shops/hotels block port 443 after certain data thresholds → switch to mobile hotspot

### Case 4: VPN Connects But Tools Unreachable (DNS Issue)
Symptoms: VPN shows "Connected" but Jira/Confluence/Grafana/internal APIs don't load.

1. Flush DNS (see Case 2 Step 3)
2. Check if specific tools are down: `check_system_status(services=["jira", "grafana"])`
3. Try accessing by IP instead of hostname (internal IT can provide these)
4. If only *some* tools unreachable → split-tunnel misconfiguration

### Case 5: After Sunday Maintenance Window
New gateway certificates may not match cached client certificates.

1. This requires network team action — agent cannot fix certificate issues
2. Execute `create_human_handoff` immediately with details
3. Network team will push certificate update via MDM (Mobile Device Management)
4. ETA: 30-90 minutes after network team is paged

### Case 6: Multiple Users in Same Office/Region
1. Confirm scope: Ask "Are others on your team in the same location also affected?"
2. If 3+ users → declare potential incident immediately
3. Escalate to network team (`network-ops@company.com` or Slack `#it-incidents`)
4. Execute `create_human_handoff` with scope = multi-user, region = [location]

### Case 7: VPN Client Outdated
- Symptom: Connects briefly then drops within 5 minutes, error in client log
- Windows minimum: AnyConnect 4.10.x or higher
- Mac minimum: GlobalProtect 6.0.x or higher
- Download: `https://it.company.com/vpn`
- Mac users needing admin: escalate for IT-assisted update

## Tools & Internal Resources Quick Reference
- IT Portal (VPN downloads): `https://it.company.com/vpn`
- Network status page: `https://status.company.com`
- Network team Slack: `#it-network-ops`
- Chicago-specific: `network-chicago@company.com`

## Tools That Require VPN (Remote Access)
The following tools are **only accessible via VPN** when working remotely:
- Grafana: `https://grafana.company.com`
- Internal API gateway: `https://api.company.internal`
- IT Portal: `https://it.company.com`
- Snowflake (internal endpoint): `snowflake.company.internal`
- Jenkins / CI pipelines: `https://ci.company.internal`
- Some GitHub Enterprise features (webhooks, internal Actions runners)

## Escalation Criteria

| Condition | Action |
|-----------|--------|
| 3+ users in same region/office affected | Declare incident, escalate to network team |
| User followed all steps, issue persists >30 min | Human escalation |
| VPN connects but specific services unreachable (routing issue) | Check DNS first; escalate if persists |
| After Sunday maintenance window | Network team certificate update needed |
| Certificate / security trust errors | Network team required |
| Mobile hotspot also fails | Possible client/device issue, not network |

## Expected Resolution Time
| Scenario | ETA |
|----------|-----|
| Regional outage — backup gateway | 5-10 min |
| Home network — router restart | 5-10 min |
| Protocol switch (UDP→TCP) | 2-3 min |
| DNS flush | 3-5 min |
| Client update | 15-30 min + restart |
| Post-maintenance certificate | 30-90 min (network team) |
| Multi-user incident escalation | 30-120 min |

## Related Articles
- `kb-005`: Chicago Office VPN Specific Issues
- `kb-008`: New Employee Onboarding — VPN Setup
- `kb-010`: GitHub Access Issues (GitHub Enterprise requires VPN for some operations)
