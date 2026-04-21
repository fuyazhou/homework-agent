import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
PROMPTS_DIR = ROOT / "backend" / "agents" / "prompts"


class PromptContractTests(unittest.TestCase):
    def test_network_prompt_requires_immediate_escalation_for_multi_user_office_incidents(self):
        network_prompt = (PROMPTS_DIR / "network.md").read_text(encoding="utf-8")

        self.assertIn(
            "When the employee already states that teammates, an entire office, or 3+ users are affected, do not ask more scoping questions before escalating.",
            network_prompt,
        )

    def test_permission_prompt_requires_access_lookup_before_any_decision(self):
        permission_prompt = (PROMPTS_DIR / "permission.md").read_text(encoding="utf-8")

        self.assertIn(
            "You MUST call tool_get_user_access for every access request before you decide whether to grant, reject, or request approval.",
            permission_prompt,
        )

    def test_triage_prompt_routes_immediately_when_context_is_sufficient(self):
        triage_prompt = (PROMPTS_DIR / "triage.md").read_text(encoding="utf-8")

        self.assertIn(
            "If the employee context already provides enough information to classify and route, do not ask a clarifying question before calling the specialist tool.",
            triage_prompt,
        )

    def test_triage_prompt_preserves_specialist_steps_in_final_reply(self):
        triage_prompt = (PROMPTS_DIR / "triage.md").read_text(encoding="utf-8")

        self.assertIn(
            "Include the specialist's concrete findings, named workarounds, and specific troubleshooting steps in your employee-facing reply.",
            triage_prompt,
        )


if __name__ == "__main__":
    unittest.main()
