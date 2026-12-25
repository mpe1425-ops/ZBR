import os
import unittest
from unittest.mock import patch
from fastapi import HTTPException
from fastapi.testclient import TestClient
from azs_attempts import (
    app, check_answer, InvalidAnswer, normalized, parse_create, shuffled_match_options
)


class ScoringTests(unittest.TestCase):
    def test_six_types(self):
        for kind, options, key, right, wrong in (
            ("single", ["a","b"], [0], [0], [1]),
            ("multi", ["a","b","c"], [0,2], [2,0], [0]),
            ("odd", ["a","b"], [1], [1], [0]),
            ("text", [], ["термин","понятие"], " ПОНЯТИЕ! ", "x"),
            ("gap", [], ["слово","другое"], ["Слово.","ДРУГОЕ"], ["другое","слово"]),
            ("match", ["a","b"], ["x","y"], ["x","y"], ["y","x"]),
        ):
            with self.subTest(kind=kind):
                matches = key if kind == "match" else []
                self.assertTrue(check_answer(kind, options, key, right, matches))
                self.assertFalse(check_answer(kind, options, key, wrong, matches))

    def test_invalid_shapes(self):
        for supplied in ([True], [-1], [2], [0,0], [], "0", [0,1]):
            with self.subTest(supplied=supplied), self.assertRaises(InvalidAnswer):
                check_answer("single", ["a","b"], [0], supplied)
        for supplied in (["x","x"], ["x","z"], ["x"]):
            with self.subTest(supplied=supplied), self.assertRaises(InvalidAnswer):
                check_answer("match", ["a","b"], ["x","y"], supplied, ["x","y"])
        with self.assertRaises(InvalidAnswer):
            check_answer("gap", [], ["a"], [123])

    def test_normalization(self):
        self.assertEqual(normalized("  Ёлка   ЗЕЛЁНАЯ!?  "), "елка зеленая")

    def test_matched_options_are_permutation(self):
        original = ["x","y","z"]
        self.assertCountEqual(shuffled_match_options(original), original)
        self.assertEqual(original, ["x","y","z"])

    def test_create_rejects_spoofed_fields(self):
        good = {"request_id": "f83d3f0b-3345-42ed-8a50-1575d7aeb679", "count": 3}
        self.assertEqual(parse_create(good)[1], 3)
        for data in ({**good, "correct_count": 15}, {**good, "count": True},
                     {**good, "section_id": "?"}, {**good, "request_id": "x"}):
            with self.assertRaises(HTTPException):
                parse_create(data)

    def test_api_disabled_and_no_legacy_route(self):
        with patch.dict(os.environ, {"AZS_PRACTICE_ENABLED": "0"}):
            client = TestClient(app)
            self.assertEqual(client.get("/health").status_code, 503)
            self.assertEqual(client.get("/questions.js").status_code, 404)


if __name__ == "__main__":
    unittest.main()
