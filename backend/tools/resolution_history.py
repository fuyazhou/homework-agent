"""
Tool: search_resolution_history — searches past resolved IT cases.
"""

import json
from typing import Optional, List
from backend.db.database import get_connection
from backend.services.llm_client import chat_completion


def _expand_symptoms_with_llm(symptoms: List[str], issue_type: Optional[str] = None) -> List[str]:
    """
    Use an LLM to expand symptoms into more searchable terms.
    """
    system_prompt = """
    You are an IT support expert. Given a list of symptoms and an optional issue type, 
    generate a list of related technical keywords and phrases that would help search 
    a historical database of resolved cases.
    Return a JSON object with a 'terms' key containing a list of strings.
    """
    
    query = f"Symptoms: {', '.join(symptoms)}"
    if issue_type:
        query += f"\nIssue Type: {issue_type}"
        
    try:
        response_text = chat_completion([
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": query}
        ], response_format={"type": "json_object"})
        
        data = json.loads(response_text)
        return list(set(symptoms + data.get("terms", [])))
    except Exception as e:
        print(f"[TOOL: search_resolution_history] LLM symptom expansion failed: {e}")
        return symptoms


def search_resolution_history(
    symptoms: List[str],
    issue_type: Optional[str] = None,
    top_k: int = 3,
) -> dict:
    """
    Search historical IT support cases for similar problems and successful resolutions.
    """
    import os
    current_cwd = os.getcwd()
    print(f"[TOOL: search_resolution_history] Current location (CWD): {current_cwd}")
    print(f"[TOOL: search_resolution_history] Input: symptoms={symptoms}, issue_type='{issue_type}', top_k={top_k}")
    
    conn = get_connection()
    try:
        cur = conn.cursor()

        # Build FTS query from symptoms (expanded by LLM)
        expanded_symptoms = _expand_symptoms_with_llm(symptoms, issue_type)
        query_terms = " OR ".join([f'"{s}"' for s in expanded_symptoms if s])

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

        print(f"[TOOL: search_resolution_history] Found {len(similar_cases)} similar historical cases.")
        for idx, case in enumerate(similar_cases):
            print(f"  - Case {idx+1}: {case['case_id']} (Type: {case['issue_type']}, Escalated: {case['escalated']})")
            print(f"    Resolution: {case.get('resolution', 'N/A')[:100]}...")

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
