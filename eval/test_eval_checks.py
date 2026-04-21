import unittest

from eval.eval_checks import (
    find_escalation_reason,
    has_escalation_signal,
    has_expected_action_offer,
    has_expected_issue_type,
    has_policy_rejection_language,
    infer_issue_type,
    response_keyword_match,
)


class EvalCheckTests(unittest.TestCase):
    def test_has_expected_issue_type_uses_case_state(self):
        self.assertTrue(has_expected_issue_type({"issue_type": "account_login"}, "account_login"))
        self.assertFalse(has_expected_issue_type({"issue_type": "vpn_network"}, "account_login"))

    def test_has_expected_action_offer_requires_unconfirmed_offer(self):
        action_calls = [
            {"action_type": "unlock_okta_account", "confirmed": False},
            {"action_type": "unlock_okta_account", "confirmed": True},
        ]
        self.assertTrue(has_expected_action_offer(action_calls, "unlock_okta_account"))
        self.assertFalse(has_expected_action_offer(action_calls, "submit_access_request"))

    def test_has_expected_action_offer_accepts_clear_confirmation_language(self):
        response_text = "I can unlock your Okta account now. Shall I proceed?"
        self.assertTrue(
            has_expected_action_offer([], "unlock_okta_account", response_text=response_text)
        )

    def test_find_escalation_reason_reads_handoff_payload(self):
        action_calls = [
            {"action_type": "unlock_okta_account", "payload": {"target_user_id": "u_1"}},
            {
                "action_type": "create_human_handoff",
                "payload": {"why_escalated": "MFA reset requires identity verification"},
            },
        ]
        self.assertEqual(
            find_escalation_reason(action_calls),
            "MFA reset requires identity verification",
        )

    def test_response_keyword_match_requires_half_of_keywords(self):
        matched, passed = response_keyword_match(
            ["snowflake", "grant", "confirm", "access"],
            "I can grant Snowflake access after you confirm.",
        )
        self.assertEqual(matched, ["snowflake", "grant", "confirm", "access"])
        self.assertTrue(passed)

        matched, passed = response_keyword_match(
            ["snowflake", "grant", "confirm", "access"],
            "Snowflake is available.",
        )
        self.assertEqual(matched, ["snowflake"])
        self.assertFalse(passed)

    def test_has_policy_rejection_language_detects_rejection(self):
        self.assertTrue(has_policy_rejection_language("You are not eligible under policy."))
        self.assertFalse(has_policy_rejection_language("I can help with that."))

    def test_infer_issue_type_matches_user_message_and_tool(self):
        self.assertEqual(infer_issue_type("I cannot log into Okta"), "account_login")
        self.assertEqual(infer_issue_type("Need Grafana access"), "access_permission")
        self.assertEqual(infer_issue_type("Need a new keyboard"), "out_of_scope")
        self.assertEqual(
            infer_issue_type("generic", tool_name="consult_network_agent"),
            "vpn_network",
        )

    def test_has_escalation_signal_does_not_treat_pending_approval_as_handoff(self):
        action_calls = [
            {
                "action_type": "submit_access_request",
                "confirmed": True,
                "payload": {"auto_grant": False},
                "result": {"result": {"status": "pending_approval"}},
            }
        ]
        self.assertFalse(
            has_escalation_signal(
                agents_used=["Main Agent"],
                tools_called=["tool_execute_action"],
                action_calls=action_calls,
                response_text="Access request submitted for approval.",
            )
        )

    def test_has_escalation_signal_accepts_direct_escalation_report_text(self):
        self.assertTrue(
            has_escalation_signal(
                agents_used=["Main Agent"],
                tools_called=["tool_consult_network_agent"],
                action_calls=[],
                response_text="ESCALATION REQUIRED\n\nuser_summary: Chicago office VPN outage",
            )
        )

        self.assertTrue(
            has_escalation_signal(
                agents_used=["Main Agent"],
                tools_called=["tool_consult_account_agent"],
                action_calls=[],
                response_text="**Escalation Ticket Summary**\n\n**Assigned To:** IT Identity Team",
            )
        )

        self.assertTrue(
            has_escalation_signal(
                agents_used=["Main Agent"],
                tools_called=["tool_consult_network_agent"],
                action_calls=[],
                response_text="**Escalation Ticket – IT Network Team**\n\n**Ticket ID:** INC20260417-001",
            )
        )

    def test_has_policy_rejection_language_accepts_contractions(self):
        self.assertTrue(
            has_policy_rejection_language(
                "Snowflake access can’t be auto-granted while you’re still on probation."
            )
        )
