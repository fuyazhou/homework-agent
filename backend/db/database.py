"""
Database initialization and schema for IT Support Agent.
All data is stored in SQLite for local-first demo.
"""

import sqlite3
import os
from pathlib import Path

DB_PATH = Path(__file__).parent.parent.parent / "data" / "it_support.db"


def _column_exists(conn: sqlite3.Connection, table: str, column: str) -> bool:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return any(row[1] == column for row in rows)


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    """Create all tables and FTS5 virtual tables."""
    conn = get_connection()
    try:
        cur = conn.cursor()

        # ── Knowledge Base ────────────────────────────────────────────────────
        cur.execute("""
            CREATE TABLE IF NOT EXISTS knowledge_base (
                article_id   TEXT PRIMARY KEY,
                title        TEXT NOT NULL,
                category     TEXT NOT NULL,
                content      TEXT NOT NULL,
                file_path    TEXT,
                created_at   TEXT DEFAULT (datetime('now'))
            )
        """)
        # FTS5 for full-text search
        cur.execute("""
            CREATE VIRTUAL TABLE IF NOT EXISTS kb_fts USING fts5(
                article_id UNINDEXED,
                title,
                category,
                content,
                tokenize='porter unicode61'
            )
        """)

        # ── System Status ────────────────────────────────────────────────────
        cur.execute("""
            CREATE TABLE IF NOT EXISTS system_status (
                id               INTEGER PRIMARY KEY AUTOINCREMENT,
                service_name     TEXT NOT NULL,
                display_name     TEXT,
                status           TEXT NOT NULL,
                regions_healthy  TEXT,
                regions_affected TEXT,
                incident_id      TEXT,
                incident_summary TEXT,
                started_at       TEXT,
                eta_resolution   TEXT,
                workaround       TEXT,
                updated_at       TEXT DEFAULT (datetime('now'))
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS recent_changes (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                service_name    TEXT NOT NULL,
                region          TEXT,
                change_type     TEXT,
                description     TEXT,
                performed_at    TEXT,
                performed_by    TEXT,
                change_id       TEXT
            )
        """)

        # ── User Directory ───────────────────────────────────────────────────
        cur.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id          TEXT PRIMARY KEY,
                email            TEXT UNIQUE NOT NULL,
                full_name        TEXT NOT NULL,
                department       TEXT NOT NULL,
                role             TEXT NOT NULL,
                level            TEXT,
                location         TEXT,
                office           TEXT,
                manager_id       TEXT,
                manager_email    TEXT,
                employment_type  TEXT,
                start_date       TEXT,
                okta_status      TEXT,
                okta_username    TEXT,
                okta_failed_attempts INTEGER DEFAULT 0,
                okta_locked_at   TEXT,
                mfa_enrolled     INTEGER DEFAULT 0,
                mfa_methods      TEXT,
                devices          TEXT,
                groups           TEXT,
                probationary     INTEGER DEFAULT 0,
                probation_end_date TEXT
            )
        """)

        # ── Access Records ───────────────────────────────────────────────────
        cur.execute("""
            CREATE TABLE IF NOT EXISTS access_records (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id      TEXT NOT NULL,
                resource     TEXT NOT NULL,
                tier         TEXT NOT NULL,
                granted_at   TEXT,
                granted_by   TEXT,
                expires      TEXT,
                via_group    TEXT,
                status       TEXT DEFAULT 'active'
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS pending_access_requests (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id      TEXT NOT NULL,
                resource     TEXT NOT NULL,
                tier         TEXT NOT NULL,
                requested_at TEXT,
                status       TEXT DEFAULT 'pending',
                reason       TEXT
            )
        """)

        # ── Policy Rules ─────────────────────────────────────────────────────
        cur.execute("""
            CREATE TABLE IF NOT EXISTS policy_actions (
                action_type              TEXT PRIMARY KEY,
                description              TEXT,
                allowed_for_agent        INTEGER DEFAULT 0,
                requires_confirmation    INTEGER DEFAULT 0,
                requires_human           INTEGER DEFAULT 0,
                risk_level               TEXT DEFAULT 'low',
                config_json              TEXT
            )
        """)

        # ── Resolution History ───────────────────────────────────────────────
        cur.execute("""
            CREATE TABLE IF NOT EXISTS resolution_history (
                case_id             TEXT PRIMARY KEY,
                issue_type          TEXT NOT NULL,
                subtype             TEXT,
                user_department     TEXT,
                user_location       TEXT,
                symptoms            TEXT,
                root_cause          TEXT,
                resolution          TEXT,
                escalated           INTEGER DEFAULT 0,
                escalation_reason   TEXT,
                tools_used          TEXT,
                successful_actions  TEXT,
                time_to_resolution_minutes INTEGER,
                turns               INTEGER,
                created_at          TEXT
            )
        """)
        cur.execute("""
            CREATE VIRTUAL TABLE IF NOT EXISTS history_fts USING fts5(
                case_id UNINDEXED,
                issue_type,
                subtype,
                symptoms,
                root_cause,
                resolution,
                tokenize='porter unicode61'
            )
        """)

        # ── Case Store ───────────────────────────────────────────────────────
        cur.execute("""
            CREATE TABLE IF NOT EXISTS cases (
                case_id         TEXT PRIMARY KEY,
                session_id      TEXT NOT NULL,
                user_id         TEXT,
                issue_type      TEXT,
                subtype         TEXT,
                urgency         TEXT DEFAULT 'medium',
                status          TEXT DEFAULT 'open',
                slots           TEXT DEFAULT '{}',
                hypotheses      TEXT DEFAULT '[]',
                tools_tried     TEXT DEFAULT '[]',
                findings        TEXT DEFAULT '[]',
                actions_taken   TEXT DEFAULT '[]',
                turn_count      INTEGER DEFAULT 0,
                tool_call_count INTEGER DEFAULT 0,
                escalated       INTEGER DEFAULT 0,
                handoff_package TEXT,
                created_at      TEXT DEFAULT (datetime('now')),
                updated_at      TEXT DEFAULT (datetime('now'))
            )
        """)
        if not _column_exists(conn, "cases", "current_agent_name"):
            cur.execute("ALTER TABLE cases ADD COLUMN current_agent_name TEXT")

        cur.execute("""
            CREATE TABLE IF NOT EXISTS session_items (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id  TEXT NOT NULL,
                seq         INTEGER NOT NULL,
                item_json   TEXT NOT NULL,
                created_at  TEXT DEFAULT (datetime('now'))
            )
        """)
        cur.execute(
            "CREATE INDEX IF NOT EXISTS idx_session_items_session_seq "
            "ON session_items(session_id, seq)"
        )

        cur.execute("""
            CREATE TABLE IF NOT EXISTS tool_events (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                tool_call_id    TEXT NOT NULL UNIQUE,
                session_id      TEXT NOT NULL,
                case_id         TEXT NOT NULL,
                turn_index      INTEGER NOT NULL,
                sequence        INTEGER NOT NULL,
                agent_name      TEXT NOT NULL,
                tool_name       TEXT NOT NULL,
                input_preview   TEXT,
                output_preview  TEXT,
                status          TEXT NOT NULL DEFAULT 'started',
                started_at      TEXT NOT NULL,
                ended_at        TEXT,
                duration_ms     INTEGER,
                trace_id        TEXT,
                parent_span_id  TEXT,
                tool_span_id    TEXT,
                kind            TEXT,
                display_label   TEXT,
                parent_tool_call_id TEXT,
                scope_agent     TEXT,
                summary_json    TEXT,
                error_text      TEXT,
                created_at      TEXT DEFAULT (datetime('now'))
            )
        """)
        if not _column_exists(conn, "tool_events", "kind"):
            cur.execute("ALTER TABLE tool_events ADD COLUMN kind TEXT")
        if not _column_exists(conn, "tool_events", "display_label"):
            cur.execute("ALTER TABLE tool_events ADD COLUMN display_label TEXT")
        if not _column_exists(conn, "tool_events", "parent_tool_call_id"):
            cur.execute("ALTER TABLE tool_events ADD COLUMN parent_tool_call_id TEXT")
        if not _column_exists(conn, "tool_events", "scope_agent"):
            cur.execute("ALTER TABLE tool_events ADD COLUMN scope_agent TEXT")
        if not _column_exists(conn, "tool_events", "summary_json"):
            cur.execute("ALTER TABLE tool_events ADD COLUMN summary_json TEXT")
        cur.execute(
            "CREATE INDEX IF NOT EXISTS idx_tool_events_session_turn_seq "
            "ON tool_events(session_id, turn_index, sequence)"
        )

        # ── Audit Log ────────────────────────────────────────────────────────
        cur.execute("""
            CREATE TABLE IF NOT EXISTS audit_log (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                case_id      TEXT,
                session_id   TEXT,
                user_id      TEXT,
                action_type  TEXT NOT NULL,
                action_input TEXT,
                action_result TEXT,
                performed_at TEXT DEFAULT (datetime('now')),
                agent_name   TEXT
            )
        """)

        conn.commit()
        print("✅ Database schema initialized.")
    finally:
        conn.close()


if __name__ == "__main__":
    init_db()
