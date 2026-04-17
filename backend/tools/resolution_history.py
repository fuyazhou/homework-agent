"""
Tool: search_resolution_history — searches past resolved IT cases.
"""

import json
from typing import Optional, List
from backend.db.database import get_connection


def search_resolution_history(
    symptoms: List[str],
    issue_type: Optional[str] = None,
    top_k: int = 3,
) -> dict:
    """
    Search historical IT support cases for similar problems and successful resolutions.

    Args:
        symptoms: List of symptom descriptions (e.g., ["VPN disconnects", "Chicago", "every 10 minutes"])
        issue_type: Optional filter - "account_login", "vpn_network", or "access_permission"
        top_k: Number of similar cases to return

    Returns:
        dict with similar_cases list, each having root_cause, resolution,
        escalation_likelihood, and time_to_resolution.
    """
    conn = get_connection()
    try:
        cur = conn.cursor()

        # Build FTS query from symptoms
        query_terms = " ".join(symptoms) if symptoms else ""

        rows = []
        if query_terms.strip():
            if issue_type:
                cur.execute("""
                    SELECT rh.*, rank AS match_score
                    FROM history_fts
                    JOIN resolution_history rh ON rh.case_id = history_fts.case_id
                    WHERE history_fts MATCH ? AND rh.issue_type = ?
                    ORDER BY rank
                    LIMIT ?
                """, (query_terms, issue_type, top_k))
            else:
                cur.execute("""
                    SELECT rh.*, rank AS match_score
                    FROM history_fts
                    JOIN resolution_history rh ON rh.case_id = history_fts.case_id
                    WHERE history_fts MATCH ?
                    ORDER BY rank
                    LIMIT ?
                """, (query_terms, top_k))
            rows = cur.fetchall()

        # Fallback: get recent cases of the same type
        if not rows and issue_type:
            cur.execute("""
                SELECT *, 0 AS match_score FROM resolution_history
                WHERE issue_type = ?
                ORDER BY created_at DESC
                LIMIT ?
            """, (issue_type, top_k))
            rows = cur.fetchall()

        similar_cases = []
        escalation_count = 0
        for row in rows:
            r = dict(row)
            escalated = bool(r.get("escalated"))
            if escalated:
                escalation_count += 1

            similar_cases.append({
                "case_id": r["case_id"],
                "issue_type": r["issue_type"],
                "subtype": r.get("subtype"),
                "root_cause": r.get("root_cause"),
                "resolution": r.get("resolution"),
                "escalated": escalated,
                "escalation_reason": r.get("escalation_reason"),
                "symptoms": json.loads(r.get("symptoms") or "[]"),
                "successful_actions": json.loads(r.get("successful_actions") or "[]"),
                "time_to_resolution_minutes": r.get("time_to_resolution_minutes"),
            })

        # Compute escalation likelihood
        escalation_likelihood = (
            escalation_count / len(similar_cases) if similar_cases else 0.0
        )

        return {
            "query_symptoms": symptoms,
            "issue_type_filter": issue_type,
            "similar_cases_found": len(similar_cases),
            "similar_cases": similar_cases,
            "escalation_likelihood": round(escalation_likelihood, 2),
            "source": "resolution_history",
        }

    except Exception as e:
        return {
            "query_symptoms": symptoms,
            "similar_cases_found": 0,
            "similar_cases": [],
            "escalation_likelihood": 0.5,
            "error": str(e),
            "source": "resolution_history",
        }
    finally:
        conn.close()
