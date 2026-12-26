from datetime import date, timedelta
import unittest
from unittest.mock import Mock

from azs_achievements import day_streaks, medal_progress, achievement_progress


class AchievementTests(unittest.TestCase):
    def setUp(self):
        self.today = date(2026, 12, 26)

    def test_empty(self):
        self.assertEqual(day_streaks([], self.today), {
            "current_day_streak":0,"best_day_streak":0,"active_days":0,"active_today":False
        })

    def test_today_and_yesterday(self):
        t = self.today
        self.assertEqual(day_streaks([t,t-timedelta(days=1)],t)["current_day_streak"], 2)
        yesterday = day_streaks([t-timedelta(days=1), t-timedelta(days=2)], t)
        self.assertEqual(yesterday["current_day_streak"], 2)
        self.assertFalse(yesterday["active_today"])

    def test_gap_duplicates_future_and_best(self):
        t = self.today
        days = [t-timedelta(days=n) for n in (4,3,2,0,0,-1)]
        self.assertEqual(day_streaks(days,t), {
            "current_day_streak":1,"best_day_streak":3,"active_days":4,"active_today":True
        })
        old = day_streaks([t-timedelta(days=3),t-timedelta(days=2)],t)
        self.assertEqual(old["current_day_streak"], 0)
        self.assertEqual(old["best_day_streak"], 2)

    def test_medal_thresholds(self):
        medals = medal_progress(4,6,3)
        self.assertEqual(medals["total"], 15)
        self.assertEqual(medals["earned_count"], 3)
        self.assertEqual({m["id"] for m in medals["items"] if m["earned"]},
                         {"lessons_1","correct_streak_5","day_streak_3"})
        self.assertEqual(medal_progress(0,0,0)["earned_count"], 0)
        self.assertEqual(medal_progress(100,100,100)["earned_count"], 15)
        self.assertEqual(len({m["id"] for m in medals["items"]}), 15)

    def test_progress_uses_verified_history(self):
        conn = Mock()
        conn.execute.return_value.fetchone.side_effect = [
            {"current_correct_streak":1,"best_correct_streak":6}, {"today":self.today}
        ]
        conn.execute.return_value.fetchall.return_value = [
            {"day":self.today-timedelta(days=4),"lessons":1},
            {"day":self.today-timedelta(days=3),"lessons":1},
            {"day":self.today-timedelta(days=2),"lessons":1},
            {"day":self.today,"lessons":2},
        ]
        result = achievement_progress(conn, "player", 5)
        self.assertEqual(result["streak_timezone"], "UTC")
        self.assertEqual(result["completed_today"], 2)
        self.assertEqual(result["medals"]["earned_count"], 3)
        self.assertIn("azs_xp_awards", conn.execute.call_args_list[0].args[0])
        self.assertIn("azs_xp_awards", conn.execute.call_args_list[2].args[0])


if __name__ == "__main__":
    unittest.main()
