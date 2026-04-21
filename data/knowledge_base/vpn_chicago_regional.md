# Chicago Office — VPN & Network Specific Runbook

## Article ID
`kb-005`

## Category
Network / VPN — Regional (Chicago)

## Affected Location
Chicago Office: 123 N. Wacker Dr, Floors 14-16

## Known Issues & History

### Recurring Issue: Chicago Gateway Instability (2025-2026)
The Chicago VPN gateway cluster (`vpn-chi1.company.com`) has experienced recurring instability due to aging hardware that is scheduled for replacement in Q3 2026.

**Symptoms of gateway instability:**
- VPN disconnects every 10-15 minutes specifically for Chicago office users
- Remote workers in Chicago area (IL zip codes) affected
- Issue worsens during peak hours (9am-11am, 2pm-4pm CT)

**Workaround for Chicago users:**
1. Disconnect from `vpn-chi1.company.com`
2. Manually connect to backup: `vpn-chi2.company.com` (East gateway, lower latency)
3. Or use `vpn-use1.company.com` (US-East, acceptable latency for most use cases)
4. For Palo Alto GlobalProtect users: change gateway in the GlobalProtect settings

### Office Network Maintenance Windows
- Every **third Sunday** of the month, 10pm - 2am CT: planned maintenance
- After maintenance windows, VPN reconnection issues often resolve within 1 hour

### Chicago-Specific Application Performance
- **Salesforce**: Chicago users route through a Chicago-based proxy. If proxy is down, Salesforce loads extremely slowly. Check `chi-proxy-01.company.com` status.
- **Internal data tools**: Chicago office has local caching for Snowflake queries; cache refresh happens every 2 hours.

## Standard Resolution for Chicago VPN Issues

### Step 1: Check active incidents
Agent should call `check_system_status(services=["vpn"], region="chicago")`

### Step 2: If active incident found
- Inform user of incident + ETA
- Provide Chicago-specific workaround: `vpn-chi2.company.com`
- Note: "Our Chicago gateway is experiencing degraded performance. The backup gateway (vpn-chi2.company.com) is fully operational."

### Step 3: If no active incident
- Follow standard VPN troubleshooting (kb-004)
- If > 2 Chicago users report same issue → declare potential incident and escalate

## Network Team Contact
For persistent Chicago office issues: `network-chicago@company.com` or Slack `#chicago-it-support`

## Hardware Upgrade Timeline
Chicago gateway replacement planned: Q3 2026. Until then, backup gateway usage is the standard workaround.

## Related Articles
- `kb-004`: VPN Disconnection General Troubleshooting
