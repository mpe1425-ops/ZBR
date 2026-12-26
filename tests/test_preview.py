import os
import unittest
from collections import Counter
from unittest.mock import patch
from fastapi.testclient import TestClient
from azs_attempts import app, check_answer
from azs_bank_check import project_course
from tools.seed_preview import preview_course


class PreviewTests(unittest.TestCase):
    def test_preview_disabled_by_default(self):
        with patch.dict(os.environ,{"AZS_PRACTICE_ENABLED":"1","AZS_PREVIEW_ENABLED":"0"}):
            with TestClient(app) as client:
                self.assertEqual(client.get("/azs-preview/").status_code,404)
                self.assertEqual(client.get("/azs-preview/app.js").status_code,404)

    def test_preview_only_allowlisted_assets(self):
        with patch.dict(os.environ,{"AZS_PRACTICE_ENABLED":"1","AZS_PREVIEW_ENABLED":"1"}):
            with TestClient(app) as client:
                for name in ("","style.css","app.js"):
                    response=client.get("/azs-preview/"+name)
                    self.assertEqual(response.status_code,200)
                    self.assertEqual(response.headers["cache-control"],"no-store")
                    self.assertIn("frame-ancestors 'none'",response.headers["content-security-policy"])
                for name in ("seed.json","questions.js","server.py","../web/questions.js"):
                    self.assertEqual(client.get("/azs-preview/"+name).status_code,404)

    def test_synthetic_course_uses_all_six_types_and_balanced_mix(self):
        course=preview_course()
        rows=project_course(course,1)
        self.assertEqual(len(rows["azs_questions"]),15)
        questions=course["modules"][0]["questions"]
        self.assertEqual(Counter(q["level"] for q in questions),{1:10,2:3,3:2})
        self.assertEqual({q["type"] for q in questions},{"single","multi","odd","gap","text","match"})
        for q in questions:
            answer=q["answer"][0] if q["type"]=="text" else q["answer"]
            self.assertTrue(check_answer(q["type"],q["options"],q["answer"],answer,q["answer"]))

if __name__=="__main__":
    unittest.main()
