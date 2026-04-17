"""
Tool: check_system_status — queries current service health and incidents.
"""

import json
from typing import Optional, List
from backend.db.database import get_connection


def check_system_status(
    services: Optional[List[str]] = None,
    region: Optional[str] = None
) -> dict:
    """
    Check the current health status of company IT services.

    Args:
        services: List of service names to check (e.g., ["okta", "vpn", "snowflake"]).
                  If None, returns all services.
        region: Specific region to check (e.g., "chicago", "us-west").

    Returns:
        dict with service statuses, active incidents, and recent changes.
    """
    conn = get_connection()
    try:
        cur = conn.cursor()

        # Query services
        if services:
            placeholders = ",".join("?" * len(services))
            cur.execute(
                f"SELECT * FROM system_status WHERE service_name IN ({placeholders})",
                services
            )
        else:
            cur.execute("SELECT * FROM system_status")

        rows = cur.fetchall()
        service_statuses = []
        incidents = []

        for row in rows:
            svc = dict(row)
            regions_affected = json.loads(svc.get("regions_affected") or "[]")
            regions_healthy = json.loads(svc.get("regions_healthy") or "[]")

            # Determine effective status given region filter
            effective_status = svc["status"]
            if region and regions_affected:
                region_lower = region.lower()
                is_affected = any(r.lower() == region_lower or region_lower in r.lower()
                                  for r in regions_affected)
                effective_status = "degraded" if is_affected else "healthy"

            service_entry = {
                "service": svc["service_name"],
                "display_name": svc.get("display_name", svc["service_name"]),
                "status": effective_status,
                "overall_status": svc["status"],
                "regions_healthy": regions_healthy,
                "regions_affected": regions_affected,
            }

            if svc.get("incident_id"):
                incident = {
                    "incident_id": svc["incident_id"],
                    "service": svc["service_name"],
                    "summary": svc.get("incident_summary"),
                    "started_at": svc.get("started_at"),
                    "eta_resolution": svc.get("eta_resolution"),
                    "workaround": svc.get("workaround"),
                    "regions_affected": regions_affected,
                }
                service_entry["active_incident"] = incident
                incidents.append(incident)

            service_statuses.append(service_entry)

        # Query recent changes
        if services:
            placeholders = ",".join("?" * len(services))
            cur.execute(
                f"SELECT * FROM recent_changes WHERE service_name IN ({placeholders}) ORDER BY performed_at DESC LIMIT 5",
                services
            )
        else:
            cur.execute("SELECT * FROM recent_changes ORDER BY performed_at DESC LIMIT 10")

        changes = [dict(r) for r in cur.fetchall()]

        # Summary
        degraded_services = [s["service"] for s in service_statuses if s["overall_status"] != "healthy"]
        all_healthy = len(degraded_services) == 0

        return {
            "timestamp": "2026-04-17T06:00:00Z",
            "services_checked": len(service_statuses),
            "all_healthy": all_healthy,
            "degraded_services": degraded_services,
            "services": service_statuses,
            "active_incidents": incidents,
            "recent_changes": changes,
            "source": "system_status",
        }

    except Exception as e:
        return {
            "services_checked": 0,
            "all_healthy": False,
            "services": [],
            "active_incidents": [],
            "recent_changes": [],
            "error": str(e),
            "source": "system_status",
        }
    finally:
        conn.close()
