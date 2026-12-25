import copy
import hashlib
import json
from pathlib import Path
import unittest

from azs_bank_check import BankError, TABLES, compare_rows, project_course, require_source


def example_course():
    def section(sid, questions):
        return dict(id=sid, title=sid, description="", symbol="X", theme="sage", questions=questions)
    questions = []
    for i, kind in enumerate(("single", "multi", "text", "odd", "gap", "match")):
        options = {
            "single": ["a", "b"], "multi": ["a", "b", "c"], "text": [],
            "odd": ["a", "b"], "gap": [], "match": ["a", "b"],
        }[kind]
        answers = {
            "single": [0], "multi": [0, 1], "text": ["a"], "odd": [1],
            "gap": ["a"], "match": ["x", "y"],
        }[kind]
        questions.append(dict(
            id=f"q{i}", type=kind, question="Q ___" if kind == "gap" else "Q",
            options=options, answer=answers, explanation="Private feedback",
            level=(i % 3) + 1
        ))
    questions[0].update(also=["extra"], image="/api/images/" + "a" * 64, topic="test")
    return dict(modules=[section("primary", questions), section("extra", [])])


class QuestionBankTests(unittest.TestCase):
    def test_seed_projection(self):
        seed_path = Path(__file__).resolve().parents[1] / "seed.json"
        modules = json.loads(seed_path.read_text(encoding="utf-8"))
        rows = project_course({"modules": modules}, 0)
        self.assertEqual(len(rows["azs_sections"]), 12)
        self.assertEqual(len(rows["azs_questions"]), 36)
        self.assertEqual(len(rows["azs_question_keys"]), 36)
        self.assertTrue(all(row[3] == 1 for row in rows["azs_question_versions"]))

    def test_all_types_and_shared_sections(self):
        course = example_course()
        rows = project_course(course, 8)
        self.assertEqual(len(rows["azs_sections"]), 2)
        self.assertEqual(len(rows["azs_question_versions"]), 6)
        self.assertEqual(len(rows["azs_question_sections"]), 7)
        self.assertEqual({q[2] for q in rows["azs_question_versions"]},
                         {"single", "multi", "text", "odd", "gap", "match"})
        self.assertIn(("q0", "extra", 1), rows["azs_question_sections"])
        self.assertEqual(rows["azs_question_keys"][0][4], course["modules"][0]["questions"][0])
        public_columns = TABLES["azs_question_versions"][0]
        self.assertNotIn("answer", public_columns)
        self.assertNotIn("explanation", public_columns)

    def test_reject_duplicate_questions_and_bad_links(self):
        for update in ({"id": "q1"}, {"also": ["missing"]}, {"also": ["primary"]},
                       {"also": ["extra", "extra"]}, {"level": 4}):
            course = example_course()
            course["modules"][0]["questions"][0].update(update)
            with self.subTest(update=update), self.assertRaises(BankError):
                project_course(course, 8)

    def test_exact_comparison_does_not_depend_on_row_order(self):
        rows = project_course(example_course(), 8)
        reversed_rows = {name: list(reversed(data)) for name, data in rows.items()}
        compare_rows(rows, reversed_rows)

    def test_comparison_detects_change_in_private_key(self):
        rows = project_course(example_course(), 8)
        changed = copy.deepcopy(rows)
        old = changed["azs_question_keys"][0]
        changed["azs_question_keys"][0] = old[:2] + ([1],) + old[3:]
        with self.assertRaisesRegex(BankError, "azs_question_keys"):
            compare_rows(rows, changed)

    def test_stale_source_detected(self):
        content = json.dumps(example_course(), ensure_ascii=False)
        checksum = hashlib.sha256(content.encode("utf-8")).hexdigest()
        require_source(8, content, (8, checksum))
        with self.assertRaises(BankError):
            require_source(9, content, (8, checksum))
        with self.assertRaises(BankError):
            require_source(8, content + " ", (8, checksum))


if __name__ == "__main__":
    unittest.main()
