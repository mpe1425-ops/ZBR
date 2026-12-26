import copy
import unittest
from contextlib import contextmanager
from unittest.mock import patch
from fastapi.testclient import TestClient
from azs_attempts import app
from azs_bank_admin import BankError, validate_course, version_changed, require_editor
from tools.seed_preview import preview_course


class BankAdminTests(unittest.TestCase):
    def test_synthetic_source_valid(self):
        rows=validate_course(preview_course(),1)
        self.assertEqual(len(rows["azs_questions"]),15)

    def test_reject_invalid_difficulty_and_answers(self):
        for fields in ({"level":True},{"level":4},{"answer":[99]},{"question":""},{"id":"preview-2"},{"image":"https://outside.test/a.png"}):
            c=preview_course();c["modules"][0]["questions"][0].update(fields)
            with self.subTest(fields=fields),self.assertRaises(BankError):validate_course(c,1)

    def test_version_change_preserves_unedited_questions(self):
        q=preview_course()["modules"][0]["questions"][0]
        previous={"legacy_snapshot":copy.deepcopy(q),"source_primary_section_id":"preview"}
        self.assertFalse(version_changed(previous,q,"preview"))
        self.assertTrue(version_changed(previous,q,"other"))
        q["level"]=2
        self.assertTrue(version_changed(previous,q,"preview"))
        self.assertTrue(version_changed(None,q,"preview"))

    def test_role_gate(self):
        class Cursor:
            def __init__(self,role):self.role=role
            def fetchone(self):return {"role":self.role} if self.role else None
        class Conn:
            def __init__(self,role):self.role=role
            def execute(self,*args):return Cursor(self.role)
        for role,expected in (("admin",True),("editor",True),("student",False),(None,False),("unknown",False)):
            self.assertEqual(require_editor(Conn(role),"test"),expected)

    def test_student_cannot_use_admin_endpoints(self):
        @contextmanager
        def fake_db(read_only=False):yield object()
        with patch("azs_attempts.db",fake_db),patch("azs_attempts.authenticate",return_value="student"),patch("azs_attempts.require_editor",return_value=False):
            with TestClient(app) as client:
                self.assertEqual(client.get("/api/azs/admin/bank").status_code,403)
                self.assertEqual(client.post("/api/azs/admin/bank/sync",json={"revision":1}).status_code,403)
                self.assertEqual(client.post("/api/azs/admin/bank/difficulty",json={"revision":1,"question_id":"preview-1","difficulty":3}).status_code,403)

if __name__=="__main__":unittest.main()
