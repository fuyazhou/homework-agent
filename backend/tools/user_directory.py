"""
Tool: lookup_user — retrieves employee profile from the user directory.
"""

import json
from typing import Optional
from backend.db.database import get_connection


def lookup_user(user_id: Optional[str] = None, email: Optional[str] = None) -> dict:
    """
    Look up an employee's profile in the user directory.

    Args:
        user_id: The user's unique ID (e.g., "u_001")
        email: The user's company email (e.g., "alice.chen@company.com")
        At least one of user_id or email must be provided.

    Returns:
        dict with full user profile including department, role, location,
        manager, Okta status, MFA enrollment, devices, and group memberships.
    """
    if not user_id and not email:
        return {"found": False, "error": "Must provide either user_id or email"}

    conn = get_connection()
    try:
        cur = conn.cursor()

        if user_id:
            cur.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
        else:
            cur.execute("SELECT * FROM users WHERE email = ? COLLATE NOCASE", (email,))

        row = cur.fetchone()
        if not row:
            return {
                "found": False,
                "error": f"User not found: {user_id or email}",
                "source": "user_directory",
            }

        user = dict(row)
        # Parse JSON fields
        user["mfa_methods"] = json.loads(user.get("mfa_methods") or "[]")
        user["devices"] = json.loads(user.get("devices") or "[]")
        user["groups"] = json.loads(user.get("groups") or "[]")
        user["mfa_enrolled"] = bool(user.get("mfa_enrolled"))
        user["probationary"] = bool(user.get("probationary"))

        # Add derived fields
        user["is_active"] = user.get("okta_status") == "ACTIVE"
        user["is_locked"] = user.get("okta_status") == "LOCKED_OUT"
        user["is_password_expired"] = user.get("okta_status") == "PASSWORD_EXPIRED"

        # Calculate employment duration
        if user.get("start_date"):
            from datetime import date
            start = date.fromisoformat(user["start_date"])
            today = date(2026, 4, 17)  # Demo date
            user["days_employed"] = (today - start).days

        return {
            "found": True,
            "user": user,
            "source": "user_directory",
        }

    except Exception as e:
        return {"found": False, "error": str(e), "source": "user_directory"}
    finally:
        conn.close()
