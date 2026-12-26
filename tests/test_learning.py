import os
import re
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch, Mock
from fastapi import HTTPException
from fastapi.testclient import TestClient
from azs_attempts import app
from azs_learning import accuracy, with_accuracy, public_review, role_of, require_role, group_access, change_role
from azs_migrate import load_migrations


@contextmanager
def fake_db(read_only=False):
    yield Mock()


class LearningTests(unittest.TestCase):
    def test_accuracy(self):
        self.assertIsNone(accuracy(0,0))
        self.assertEqual(accuracy(2,3),66.7)
        self.assertEqual(with_accuracy(dict(first_correct=0,first_total=1))["first_accuracy"],0)

    def test_review_public_no_keys(self):
        row=dict(question_id="q",question_version=1,kind="single",options=["A","B"],
                 question_text="Q",difficulty=1,answer_key=[1],explanation="secret")
        self.assertNotIn("answer_key",public_review(row))
        self.assertNotIn("explanation",public_review(row))
        row.update(kind="match",answer_key=["one","two"])
        self.assertCountEqual(public_review(row)["match_options"],["one","two"])

    def test_unknown_role_is_student(self):
        conn=Mock()
        conn.execute.return_value.fetchone.return_value={"role":"unknown"}
        self.assertEqual(role_of(conn,"someone"),"student")
        conn.execute.return_value.fetchone.return_value=None
        self.assertEqual(role_of(conn,"someone"),"student")

    def test_denied_role(self):
        for role in ("student","editor"):
            with self.assertRaises(HTTPException) as ctx:
                require_role(role,("admin","teacher"))
            self.assertEqual(ctx.exception.status_code,403)
        require_role("teacher",("admin","teacher"))

    def test_teacher_scope_sql(self):
        conn=Mock(); conn.execute.return_value.fetchone.return_value=None
        with self.assertRaises(HTTPException) as ctx:
            group_access(conn,"t","teacher","id")
        self.assertEqual(ctx.exception.status_code,404)
        sql,params=conn.execute.call_args.args
        self.assertIn("teacher_login=%s AND active",sql)
        self.assertEqual(params,("id","teacher","t"))

    def test_admin_guard(self):
        conn=Mock()
        with patch("azs_learning.profile_lock"),patch("azs_learning.role_of",return_value="admin"):
            with self.assertRaises(HTTPException) as ctx:
                change_role(conn,"root",{"login":"another","role":"student"})
            self.assertEqual(ctx.exception.status_code,403)
        with self.assertRaises(HTTPException) as ctx:
            change_role(conn,"root",{"login":"another","role":"admin"})
        self.assertEqual(ctx.exception.status_code,400)

    def test_students_cannot_read_or_manage_groups(self):
        with patch("azs_attempts.db",fake_db),patch("azs_attempts.authenticate",return_value="student"),patch("azs_learning.role_of",return_value="student"):
            with TestClient(app) as c:
                self.assertEqual(c.get("/api/azs/teaching").status_code,403)
                self.assertEqual(c.get("/api/azs/manage/accounts").status_code,403)
                for path in ("group","member","role"):
                    self.assertEqual(c.post("/api/azs/manage/"+path,json={}).status_code,403)

    def test_teacher_cannot_manage(self):
        with patch("azs_attempts.db",fake_db),patch("azs_attempts.authenticate",return_value="teacher"),patch("azs_learning.role_of",return_value="teacher"):
            with TestClient(app) as c:
                self.assertEqual(c.get("/api/azs/manage/accounts").status_code,403)
                self.assertEqual(c.post("/api/azs/manage/group",json={}).status_code,403)

    def test_learner_endpoints_use_session_login(self):
        with patch("azs_attempts.db",fake_db),patch("azs_attempts.authenticate",return_value="owner"),patch("azs_learning.role_of",return_value="student"),patch("azs_learning.dashboard",return_value={"login":"owner"}) as dash,patch("azs_learning.review_queue",return_value={"total":0,"items":[]}) as queue:
            with TestClient(app) as c:
                self.assertEqual(c.get("/api/azs/me?login=other").json(),{"login":"owner"})
                self.assertEqual(c.get("/api/azs/review?login=other").json()["total"],0)
            self.assertEqual(dash.call_args.args[1:],("owner","student"))
            self.assertEqual(queue.call_args.args[1],"owner")

    def test_all_new_migrations_and_deferred_guard(self):
        migrations=load_migrations()
        self.assertEqual([m.version for m in migrations],list(range(1,13)))
        self.assertIn("SET CONSTRAINTS ALL IMMEDIATE;",migrations[6].sql)
        self.assertIn("UNION ALL",migrations[8].sql)
        self.assertIn("a.mode='level'",migrations[8].sql)
        self.assertIn("PRIMARY KEY (login,submission_id)",migrations[9].sql)

    def test_frontend_ids_are_present_and_unique(self):
        root=Path(__file__).resolve().parents[1]/"azs_preview"
        html=(root/"index.html").read_text(encoding="utf-8")
        js=(root/"app.js").read_text(encoding="utf-8")
        ids=re.findall(r'\bid="([^"]+)"',html)
        self.assertEqual(len(ids),len(set(ids)))
        self.assertFalse(set(re.findall(r'\$\("([^"]+)"\)',js))-set(ids))


if __name__=="__main__":
    unittest.main()
