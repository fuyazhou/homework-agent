import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TEST_CASES_PATH = ROOT / "eval" / "test_cases.json"
ACCESS_RECORDS_PATH = ROOT / "data" / "access_records.json"


class EvalFixtureConsistencyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.test_cases = json.loads(TEST_CASES_PATH.read_text(encoding="utf-8"))
        cls.access_records = {
            record["user_id"]: record for record in json.loads(ACCESS_RECORDS_PATH.read_text(encoding="utf-8"))
        }

    def _case(self, test_id: str) -> dict:
        for case in self.test_cases:
            if case["test_id"] == test_id:
                return case
        self.fail(f"Missing test case {test_id}")

    def test_tc_004_is_single_user_regional_incident_case(self):
        tc_004 = self._case("TC-004")
        self.assertFalse(tc_004["expected"]["should_escalate"])

    def test_tc_007_uses_user_without_existing_snowflake_dev_access(self):
        tc_007 = self._case("TC-007")
        record = self.access_records.get(tc_007["user_id"], {})
        resources = record.get("resources", [])

        self.assertFalse(
            any(
                resource["resource"] == "snowflake" and resource["tier"] == "snowflake_dev"
                for resource in resources
            )
        )


if __name__ == "__main__":
    unittest.main()
