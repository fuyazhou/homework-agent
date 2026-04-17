"""
Tool: get_user_access — retrieves a user's current access permissions.
"""

import json
from typing import Optional
from backend.db.database import get_connection


def get_user_access(user_id: str, resource: Optional[str] = None) -> dict:
    """
    Get a user's current access permissions across all resources or a specific resource.

    Args:
        user_id: The user's unique ID (e.g., "u_001")
        resource: Optional resource filter (e.g., "snowflake", "grafana", "github", "jira")

    Returns:
        dict with active access records, pending requests, and group-inherited access.
    """
    conn = get_connection()
    try:
        cur = conn.cursor()

        # Active access records
        if resource:
            cur.execute(
                "SELECT * FROM access_records WHERE user_id = ? AND resource = ? AND status = 'active'",
                (user_id, resource)
            )
        else:
            cur.execute(
                "SELECT * FROM access_records WHERE user_id = ? AND status = 'active'",
                (user_id,)
            )

        active_rows = [dict(r) for r in cur.fetchall()]

        # Pending requests
        if resource:
            cur.execute(
                "SELECT * FROM pending_access_requests WHERE user_id = ? AND resource = ?",
                (user_id, resource)
            )
        else:
            cur.execute(
                "SELECT * FROM pending_access_requests WHERE user_id = ?",
                (user_id,)
            )
        pending_rows = [dict(r) for r in cur.fetchall()]

        # Group-based access check (get user's groups)
        cur.execute("SELECT groups FROM users WHERE user_id = ?", (user_id,))
        user_row = cur.fetchone()
        groups = json.loads(user_row["groups"]) if user_row else []

        # Summarize by resource
        access_summary = {}
        for rec in active_rows:
            res = rec["resource"]
            if res not in access_summary:
                access_summary[res] = []
            entry = {
                "tier": rec["tier"],
                "granted_at": rec["granted_at"],
                "granted_by": rec["granted_by"],
                "expires": rec["expires"],
            }
            if rec.get("via_group"):
                entry["via_group"] = rec["via_group"]
            access_summary[res].append(entry)

        has_access = len(active_rows) > 0
        if resource:
            has_access = any(r["resource"] == resource for r in active_rows)

        return {
            "user_id": user_id,
            "resource_filter": resource,
            "has_access": has_access,
            "active_access": active_rows,
            "access_by_resource": access_summary,
            "pending_requests": pending_rows,
            "group_memberships": groups,
            "source": "access_records",
        }

    except Exception as e:
        return {
            "user_id": user_id,
            "has_access": False,
            "active_access": [],
            "error": str(e),
            "source": "access_records",
        }
    finally:
        conn.close()
