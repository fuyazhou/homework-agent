"""
Seed the SQLite database from all data files.
Run once before starting the application.
"""

import json
import yaml
import sqlite3
import sys
from pathlib import Path

# Add parent to path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from backend.db.database import get_connection, init_db

DATA_DIR = Path(__file__).parent.parent.parent / "data"
KB_DIR = DATA_DIR / "knowledge_base"


def seed_knowledge_base(conn: sqlite3.Connection):
    """Load Markdown KB files into SQLite FTS."""
    cur = conn.cursor()
    cur.execute("DELETE FROM knowledge_base")
    cur.execute("DELETE FROM kb_fts")

    # Map filenames to article IDs and categories
    articles = [
        ("okta_locked_account.md",   "kb-001", "Account / Login"),
        ("okta_password_reset.md",   "kb-002", "Account / Login"),
        ("okta_mfa_issues.md",       "kb-003", "Account / Login — MFA"),
        ("vpn_disconnect.md",        "kb-004", "Network / VPN"),
        ("vpn_chicago_regional.md",  "kb-005", "Network / VPN — Regional"),
        ("snowflake_access_policy.md","kb-006","Access / Permissions"),
        ("grafana_access_runbook.md","kb-007", "Access / Permissions"),
    ]

    for filename, article_id, category in articles:
        path = KB_DIR / filename
        if not path.exists():
            print(f"⚠️  KB file not found: {path}")
            continue
        content = path.read_text()
        # Extract title from first H1
        title = content.split("\n")[0].lstrip("# ").strip()
        cur.execute(
            "INSERT OR REPLACE INTO knowledge_base (article_id, title, category, content, file_path) VALUES (?,?,?,?,?)",
            (article_id, title, category, content, str(path))
        )
        cur.execute(
            "INSERT INTO kb_fts (article_id, title, category, content) VALUES (?,?,?,?)",
            (article_id, title, category, content)
        )

    conn.commit()
    print(f"✅ Seeded {len(articles)} KB articles.")


def seed_system_status(conn: sqlite3.Connection):
    """Load system_status.json into SQLite."""
    cur = conn.cursor()
    cur.execute("DELETE FROM system_status")
    cur.execute("DELETE FROM recent_changes")

    path = DATA_DIR / "system_status.json"
    data = json.loads(path.read_text())

    for svc in data["services"]:
        cur.execute("""
            INSERT INTO system_status
              (service_name, display_name, status, regions_healthy, regions_affected,
               incident_id, incident_summary, started_at, eta_resolution, workaround)
            VALUES (?,?,?,?,?,?,?,?,?,?)
        """, (
            svc["name"],
            svc.get("display_name", svc["name"]),
            svc["status"],
            json.dumps(svc.get("regions", svc.get("regions_healthy", []))),
            json.dumps(svc.get("regions_affected", [])),
            svc.get("incident_id"),
            svc.get("incident_summary"),
            svc.get("started_at"),
            svc.get("eta_resolution"),
            svc.get("workaround"),
        ))

    for chg in data.get("recent_changes", []):
        cur.execute("""
            INSERT INTO recent_changes
              (service_name, region, change_type, description, performed_at, performed_by, change_id)
            VALUES (?,?,?,?,?,?,?)
        """, (
            chg["service"], chg.get("region"), chg.get("change_type"),
            chg.get("description"), chg.get("performed_at"),
            chg.get("performed_by"), chg.get("change_id")
        ))

    conn.commit()
    print(f"✅ Seeded {len(data['services'])} services and {len(data.get('recent_changes', []))} changes.")


def seed_users(conn: sqlite3.Connection):
    """Load users.json into SQLite."""
    cur = conn.cursor()
    cur.execute("DELETE FROM users")

    path = DATA_DIR / "users.json"
    users = json.loads(path.read_text())

    for u in users:
        cur.execute("""
            INSERT INTO users
              (user_id, email, full_name, department, role, level, location, office,
               manager_id, manager_email, employment_type, start_date,
               okta_status, okta_username, okta_failed_attempts, okta_locked_at,
               mfa_enrolled, mfa_methods, devices, groups, probationary, probation_end_date)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            u["user_id"], u["email"], u["full_name"], u["department"],
            u["role"], u.get("level"), u.get("location"), u.get("office"),
            u.get("manager_id"), u.get("manager_email"), u.get("employment_type"),
            u.get("start_date"), u.get("okta_status"), u.get("okta_username"),
            u.get("okta_failed_attempts", 0), u.get("okta_locked_at"),
            1 if u.get("mfa_enrolled") else 0,
            json.dumps(u.get("mfa_methods", [])),
            json.dumps(u.get("devices", [])),
            json.dumps(u.get("groups", [])),
            1 if u.get("probationary") else 0,
            u.get("probation_end_date"),
        ))

    conn.commit()
    print(f"✅ Seeded {len(users)} users.")


def seed_access_records(conn: sqlite3.Connection):
    """Load access_records.json into SQLite."""
    cur = conn.cursor()
    cur.execute("DELETE FROM access_records")
    cur.execute("DELETE FROM pending_access_requests")

    path = DATA_DIR / "access_records.json"
    records = json.loads(path.read_text())

    total = 0
    for rec in records:
        user_id = rec["user_id"]
        for r in rec.get("resources", []):
            cur.execute("""
                INSERT INTO access_records
                  (user_id, resource, tier, granted_at, granted_by, expires, via_group)
                VALUES (?,?,?,?,?,?,?)
            """, (
                user_id, r["resource"], r["tier"],
                r.get("granted_at"), r.get("granted_by"),
                r.get("expires"), r.get("via_group")
            ))
            total += 1
        for pr in rec.get("pending_requests", []):
            cur.execute("""
                INSERT INTO pending_access_requests
                  (user_id, resource, tier, requested_at, status, reason)
                VALUES (?,?,?,?,?,?)
            """, (
                user_id, pr["resource"], pr["tier"],
                pr.get("requested_at"), pr.get("status"), pr.get("reason")
            ))

    conn.commit()
    print(f"✅ Seeded {total} access records.")


def seed_policy_rules(conn: sqlite3.Connection):
    """Load policy_rules.yaml into SQLite."""
    import yaml
    cur = conn.cursor()
    cur.execute("DELETE FROM policy_actions")

    path = DATA_DIR / "policy_rules.yaml"
    policy = yaml.safe_load(path.read_text())

    for action_type, config in policy.get("actions", {}).items():
        cur.execute("""
            INSERT OR REPLACE INTO policy_actions
              (action_type, description, allowed_for_agent, requires_confirmation,
               requires_human, risk_level, config_json)
            VALUES (?,?,?,?,?,?,?)
        """, (
            action_type,
            config.get("description", ""),
            1 if config.get("allowed_for_agent") else 0,
            1 if config.get("requires_confirmation") else 0,
            1 if config.get("requires_human") else 0,
            config.get("risk_level", "low"),
            json.dumps(config),
        ))

    conn.commit()
    print(f"✅ Seeded {len(policy.get('actions', {}))} policy actions.")


def seed_resolution_history(conn: sqlite3.Connection):
    """Load resolution_history.jsonl into SQLite FTS."""
    cur = conn.cursor()
    cur.execute("DELETE FROM resolution_history")
    cur.execute("DELETE FROM history_fts")

    path = DATA_DIR / "resolution_history.jsonl"
    count = 0
    for line in path.read_text().strip().split("\n"):
        if not line.strip():
            continue
        h = json.loads(line)
        cur.execute("""
            INSERT OR REPLACE INTO resolution_history
              (case_id, issue_type, subtype, user_department, user_location,
               symptoms, root_cause, resolution, escalated, escalation_reason,
               tools_used, successful_actions, time_to_resolution_minutes, turns, created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            h["case_id"], h["issue_type"], h.get("subtype"),
            h.get("user_department"), h.get("user_location"),
            json.dumps(h.get("symptoms", [])),
            h.get("root_cause"), h.get("resolution"),
            1 if h.get("escalated") else 0,
            h.get("escalation_reason"),
            json.dumps(h.get("tools_used", [])),
            json.dumps(h.get("successful_actions", [])),
            h.get("time_to_resolution_minutes"),
            h.get("turns"),
            h.get("created_at"),
        ))
        # Seed FTS
        symptoms_str = " ".join(h.get("symptoms", []))
        cur.execute("""
            INSERT INTO history_fts (case_id, issue_type, subtype, symptoms, root_cause, resolution)
            VALUES (?,?,?,?,?,?)
        """, (
            h["case_id"], h["issue_type"], h.get("subtype", ""),
            symptoms_str, h.get("root_cause", ""), h.get("resolution", "")
        ))
        count += 1

    conn.commit()
    print(f"✅ Seeded {count} resolution history cases.")


def seed_all():
    """Run all seed functions."""
    print("🌱 Seeding IT Support Agent database...")
    init_db()
    conn = get_connection()
    try:
        seed_knowledge_base(conn)
        seed_system_status(conn)
        seed_users(conn)
        seed_access_records(conn)
        seed_policy_rules(conn)
        seed_resolution_history(conn)
        print("\n✅ All data seeded successfully!")
    finally:
        conn.close()


if __name__ == "__main__":
    seed_all()
