# VPN Disconnection Issues — Troubleshooting Runbook

## Article ID
`kb-004`

## Category
Network / VPN

## Symptoms
- VPN (Cisco AnyConnect / Palo Alto GlobalProtect) disconnects every 10-15 minutes
- VPN connects successfully but drops during use
- Cannot maintain stable VPN tunnel while working remotely
- Internal tools (Jira, Confluence, internal APIs) become unreachable
- VPN reconnects automatically but disrupts active sessions

## Possible Causes
1. ISP or home router unstable connection (most common for remote workers)
2. VPN session idle timeout configured too aggressively (30 min default)
3. Router UDP port blocking (VPN traffic on UDP 4500 being throttled)
4. Split-tunnel misconfiguration causing local traffic to route through VPN
5. VPN gateway load balancing issue (server-side)
6. Regional VPN gateway degradation (check for incident)
7. VPN client version outdated
8. Local firewall/antivirus blocking VPN keepalive packets

## Prerequisites Before Resolving
- Check if multiple users in the same location/region are affected (system issue vs. local issue)
- Check VPN system status for regional incidents
- Get user's operating system and VPN client version

## Diagnostic Steps
1. Check `check_system_status` for VPN service health by region
2. Check if user's colleagues in the same office are affected (scope = multi_user vs. single)
3. Ask: What OS / VPN client version? 
4. Ask: Are you on home WiFi, office, or mobile hotspot?
5. Search resolution history for similar patterns in user's region

## Resolution Steps

### Case 1: Known regional outage (system status shows degraded)
1. Inform user of the active incident with incident ID and start time
2. Provide workaround: connect to backup VPN gateway (region-specific)
3. Provide ETA if available from incident record
4. Do NOT attempt to resolve — this is a service-side issue

### Case 2: Single user, home network
**Try in order:**
1. **Router restart**: Power off router for 30 seconds, reconnect
2. **Protocol switch**: Switch VPN from UDP to TCP (AnyConnect: Preferences → Use SSL)
3. **DNS flush**: `ipconfig /flushdns` (Windows) or `sudo dscacheutil -flushcache` (Mac)
4. **VPN client update**: Check if VPN client is on latest version
5. **Disable VPN split tunnel temporarily** for testing (IT can configure)

### Case 3: Office network issue (multiple users affected)
1. Escalate immediately as potential office network incident
2. IT Network team will investigate office switch/firewall

### Case 4: VPN client outdated
- Windows: Download update from internal IT portal `https://it.company.com/vpn`
- Mac: Download from IT portal, requires admin password to install
- Restart machine after update

## Escalation Criteria
- More than 3 users in same region/office affected → network incident
- User followed all steps but issue persists > 30 minutes
- VPN connects but specific services unreachable (routing issue, not tunnel)
- User on corporate network but VPN still required for some service

## Backup VPN Gateways
| Region | Primary | Backup |
|--------|---------|--------|
| US-West | vpn-usw1.company.com | vpn-usw2.company.com |
| US-East | vpn-use1.company.com | vpn-use2.company.com |
| Chicago | vpn-chi1.company.com | vpn-chi2.company.com |
| Europe | vpn-eu1.company.com | vpn-eu2.company.com |

## Expected Resolution Time
- Regional outage: dependent on incident ETA
- Home network issue: 10-20 minutes  
- Client update: 15-30 minutes with restart
- Human-assisted: 30-60 minutes

## Related Articles
- `kb-005`: Chicago Office VPN Specific Issues
