import unittest
from azs_levels import QUOTAS, TOTAL, LevelError, normalize_sections, has_quota, finalize_selection, level_statuses


class MasteryLevelTests(unittest.TestCase):
    def test_strict_quota_no_easy_fallback(self):
        self.assertEqual(TOTAL, 15)
        self.assertFalse(has_quota({1:36,2:0,3:0}))
        self.assertFalse(has_quota({1:10,2:3,3:1}))
        self.assertTrue(has_quota({1:10,2:3,3:2}))

    def test_exact_mix_and_no_duplicates(self):
        rows = [{"id":f"{difficulty}-{i}","difficulty":difficulty}
                for difficulty,n in QUOTAS.items() for i in range(n)]
        mixed = finalize_selection(rows)
        self.assertCountEqual([row["id"] for row in mixed], [row["id"] for row in rows])
        with self.assertRaises(LevelError):
            finalize_selection(rows[:-1])
        bad = [dict(row) for row in rows]
        bad[-1]["difficulty"] = 1
        with self.assertRaises(LevelError):
            finalize_selection(bad)
        bad = [dict(row) for row in rows]
        bad[-1]["id"] = bad[0]["id"]
        with self.assertRaises(LevelError):
            finalize_selection(bad)

    def test_sections(self):
        self.assertEqual(normalize_sections(None), [])
        self.assertEqual(normalize_sections(["b","a"]), ["a","b"])
        for bad in ([],["a","a"],["a?"] ,"a",[1]):
            with self.subTest(bad=bad), self.assertRaises(LevelError):
                normalize_sections(bad)

    def test_progression_and_content_readiness(self):
        rows = [{"level_number":n,"title":str(n),"enabled":True,"passed":False,"attempt_id":None}
                for n in (1,2,3)]
        statuses = level_statuses(rows, False)
        self.assertEqual([x["status"] for x in statuses], ["available","locked","locked"])
        self.assertFalse(statuses[0]["can_start"])
        self.assertTrue(level_statuses(rows, True)[0]["can_start"])
        rows[0].update(attempt_id="a")
        self.assertTrue(level_statuses(rows, True)[0]["can_resume"])
        self.assertEqual(level_statuses(rows, True)[1]["status"],"locked")
        rows[0].update(passed=True)
        self.assertEqual([x["status"] for x in level_statuses(rows,True)],["passed","available","locked"])
        self.assertFalse(level_statuses(rows,True)[0]["can_start"])

    def test_map_gap_and_disabled(self):
        rows = [
            {"level_number":2,"title":"2","enabled":True,"passed":False,"attempt_id":None},
            {"level_number":3,"title":"3","enabled":False,"passed":False,"attempt_id":None}
        ]
        self.assertEqual([x["status"] for x in level_statuses(rows,True)],["locked","disabled"])


if __name__ == "__main__":
    unittest.main()
