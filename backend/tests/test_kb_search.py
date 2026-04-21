import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.db import database
from backend.db.seed import seed_knowledge_base
from backend.tools.kb_search import search_kb


class KnowledgeBaseSearchTests(unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.tempdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tempdir.name) / "it_support.db"
        self.db_patch = patch.object(database, "DB_PATH", self.db_path)
        self.db_patch.start()
        database.init_db()
        conn = database.get_connection()
        try:
            seed_knowledge_base(conn)
        finally:
            conn.close()

    def tearDown(self):
        self.db_patch.stop()
        self.tempdir.cleanup()
        super().tearDown()

    def test_search_kb_matches_mfa_new_phone_queries(self):
        result = search_kb(
            query="Okta MFA push new phone re-enroll",
            issue_type="account_login",
            top_k=3,
        )

        self.assertGreaterEqual(result["articles_found"], 1)
        self.assertEqual(result["articles"][0]["article_id"], "kb-003")
        self.assertEqual(result["articles"][0]["title"], "MFA Push Not Arriving / MFA Re-enrollment Runbook")
        self.assertIn("content", result["articles"][0])
        self.assertIn("MFA", result["articles"][0]["content"])

    def test_search_kb_matches_okta_verify_new_device_queries(self):
        result = search_kb(
            query="Okta Verify push new device",
            issue_type="account_login",
            top_k=3,
        )

        self.assertGreaterEqual(result["articles_found"], 1)
        self.assertEqual(result["articles"][0]["article_id"], "kb-003")

    def test_search_kb_returns_hybrid_search_metadata(self):
        result = search_kb(
            query="okta password reset",
            issue_type="account_login",
            top_k=3,
        )

        self.assertEqual(result["source"], "sqlite_kb_hybrid_search")
        self.assertIn("meta", result)
        self.assertEqual(result["meta"]["normalized_query"], "okta password reset")
        self.assertIn("search_strategy", result["meta"])
        self.assertIn("matched_terms", result["articles"][0])

    def test_search_kb_handles_fts_special_characters(self):
        result = search_kb(
            query='Okta MFA push new phone re-enroll / "verify"',
            issue_type="account_login",
            top_k=3,
        )

        self.assertNotIn("error", result)
        self.assertGreaterEqual(result["articles_found"], 1)

    def test_search_kb_defaults_to_top_three_articles(self):
        result = search_kb(
            query="okta account login password mfa",
            issue_type="account_login",
        )

        self.assertLessEqual(result["articles_found"], 3)
        self.assertLessEqual(len(result["articles"]), 3)
