import unittest
from unittest.mock import AsyncMock


class PhoenixExperimentTests(unittest.TestCase):
    def test_case_to_example_maps_input_expected_and_metadata(self):
        from eval.phoenix_experiment import case_to_example

        case = {
            "test_id": "TC-001",
            "name": "Okta Lockout",
            "description": "demo",
            "user_id": "u_001",
            "user_email": "alice@example.com",
            "conversation": [{"role": "user", "content": "help"}],
            "expected": {"issue_type": "account_login"},
        }

        example = case_to_example(case)

        self.assertEqual(example["input"]["test_id"], "TC-001")
        self.assertEqual(example["input"]["user_id"], "u_001")
        self.assertEqual(example["input"]["conversation"][0]["content"], "help")
        self.assertEqual(example["expected"]["issue_type"], "account_login")
        self.assertEqual(example["metadata"]["description"], "demo")

    def test_resolve_phoenix_base_url_prefers_explicit_base_url(self):
        from eval.phoenix_experiment import resolve_phoenix_base_url

        env = {
            "PHOENIX_BASE_URL": "http://phoenix:6006",
            "PHOENIX_UI_BASE_URL": "http://localhost:6006",
        }

        self.assertEqual(resolve_phoenix_base_url(env), "http://phoenix:6006")

    def test_normalize_openrouter_model_prefixes_non_openrouter_model(self):
        from eval.phoenix_experiment import normalize_openrouter_model

        self.assertEqual(
            normalize_openrouter_model("openai/gpt-oss-120b:free"),
            "openrouter/openai/gpt-oss-120b:free",
        )
        self.assertEqual(
            normalize_openrouter_model("openrouter/openai/gpt-oss-120b:free"),
            "openrouter/openai/gpt-oss-120b:free",
        )

    def test_issue_type_evaluator_scores_matching_output(self):
        from eval.phoenix_experiment import issue_type_match

        output = {"issue_type": "account_login"}
        expected = {"issue_type": "account_login"}

        score = issue_type_match(output=output, expected=expected)

        self.assertTrue(score)

    def test_action_offer_evaluator_reads_structured_and_text_fallbacks(self):
        from eval.phoenix_experiment import action_offer_match

        expected = {"should_offer_action": "unlock_okta_account"}

        structured_output = {
            "action_calls": [{"action_type": "unlock_okta_account", "confirmed": False}],
            "response_text": "",
        }
        prose_output = {
            "action_calls": [],
            "response_text": "I can unlock your Okta account now. Shall I proceed?",
        }

        self.assertTrue(action_offer_match(output=structured_output, expected=expected))
        self.assertTrue(action_offer_match(output=prose_output, expected=expected))

    def test_build_task_output_normalizes_router_tools_and_escalation_reason(self):
        from eval.phoenix_experiment import build_task_output

        runtime_result = {
            "response_text": "Escalation ticket created.",
            "issue_type": "access_permission",
            "agents_used": ["Main Agent"],
            "tools_called": [
                "consult_permission_agent",
                "tool_consult_permission_agent",
                "tool_execute_action",
            ],
            "action_calls": [
                {
                    "action_type": "create_human_handoff",
                    "confirmed": True,
                    "payload": {"why_escalated": "Manager approval required"},
                }
            ],
            "escalated": True,
        }

        output = build_task_output(runtime_result)

        self.assertEqual(output["selected_router_tools"], ["consult_permission_agent"])
        self.assertEqual(output["escalation_reason"], "Manager approval required")
        self.assertEqual(output["response_text"], "Escalation ticket created.")

    def test_run_phoenix_task_uses_executor_and_normalizes_output(self):
        from eval.phoenix_experiment import run_phoenix_task

        executor = AsyncMock(
            return_value={
                "response_text": "I can unlock your account. Shall I proceed?",
                "issue_type": "account_login",
                "agents_used": ["Main Agent"],
                "tools_called": ["consult_account_agent", "tool_lookup_user"],
                "action_calls": [],
                "escalated": False,
            }
        )

        output = run_phoenix_task(
            {
                "test_id": "TC-001",
                "conversation": [{"role": "user", "content": "locked out"}],
                "user_id": "u_001",
                "user_email": "alice@example.com",
            },
            executor=executor,
        )

        self.assertEqual(output["issue_type"], "account_login")
        self.assertEqual(output["selected_router_tools"], ["consult_account_agent"])
        executor.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
