import unittest
from unittest.mock import Mock
from datetime import datetime, timezone

from azs_rewards import calculate_xp, RewardError, award_completed_attempt, attempt_xp, verified_progress


class VerifiedXpTests(unittest.TestCase):
    def test_existing_formula(self):
        for correct, total, expected in ((0,3,5),(2,3,25),(15,15,155),(1,1,15)):
            self.assertEqual(calculate_xp(correct, total), expected)

    def test_invalid_counts(self):
        for correct, total in ((4,3),(-1,1),(0,0),(0,16),(True,1),(1.0,1)):
            with self.subTest(correct=correct,total=total), self.assertRaises(RewardError):
                calculate_xp(correct, total)

    def test_incomplete_attempt_rejected(self):
        conn = Mock()
        conn.execute.return_value.fetchone.return_value = {
            "completed_at": datetime.now(timezone.utc), "total_questions": 3,
            "answered": 2, "correct": 2, "first_ordinal": 1, "last_ordinal": 2,
        }
        with self.assertRaises(RewardError):
            award_completed_attempt(conn, "example")
        self.assertEqual(conn.execute.call_count, 1)

    def test_single_award_and_replay(self):
        now = datetime.now(timezone.utc)
        record = {"completed_at": now, "total_questions": 3, "answered": 3,
                  "correct": 2, "first_ordinal": 1, "last_ordinal": 3}
        stored = {"correct_count": 2, "total_questions": 3, "xp": 25, "awarded_at": now}
        for inserted in ({"attempt_id":"example"}, None):
            with self.subTest(inserted=inserted):
                conn = Mock()
                conn.execute.return_value.fetchone.side_effect = [record, inserted, stored]
                self.assertEqual(award_completed_attempt(conn, "example"), (25, bool(inserted)))
                self.assertIn("ON CONFLICT(attempt_id) DO NOTHING", conn.execute.call_args_list[1].args[0])

    def test_mismatch_and_missing_award_rejected(self):
        now = datetime.now(timezone.utc)
        record = {"completed_at":now,"total_questions":3,"answered":3,"correct":2,
                  "first_ordinal":1,"last_ordinal":3}
        conn = Mock()
        conn.execute.return_value.fetchone.side_effect = [
            record, None, {"correct_count":2,"total_questions":3,"xp":99,"awarded_at":now}
        ]
        with self.assertRaises(RewardError):
            award_completed_attempt(conn, "example")
        conn = Mock()
        conn.execute.return_value.fetchone.return_value = None
        self.assertEqual(attempt_xp(conn, "example", False), 0)
        with self.assertRaises(RewardError):
            attempt_xp(conn, "example", True)

    def test_progress_uses_verified_ledger_not_profile_json(self):
        conn = Mock()
        conn.execute.return_value.fetchone.return_value = {
            "verified_xp":25,"completed_attempts":1,"answered_questions":3,"correct_answers":2
        }
        self.assertEqual(verified_progress(conn, "test")["verified_xp"], 25)
        query = conn.execute.call_args.args[0]
        self.assertIn("azs_xp_awards", query)
        self.assertNotIn("profiles", query)


if __name__ == "__main__":
    unittest.main()
