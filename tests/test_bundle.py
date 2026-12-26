import base64
import io
import unittest
import zipfile
from unittest.mock import patch
from contextlib import contextmanager
from fastapi.testclient import TestClient
from azs_attempts import app
from azs_edit import apply_edit, validate_course, BankError
from tools.seed_preview import preview_course
from azs_migrate import load_migrations
from azs_levels import level_statuses


class BundleTests(unittest.TestCase):
    def setUp(self):
        self.course=preview_course()

    def test_move_edit_archive(self):
        apply_edit(self.course,dict(op="section",title="Раздел два"))
        m=self.course["modules"][1]
        fields=dict(question="Текст",type="text",options=[],answer=["пример"],level=3,topic="",explanation="")
        apply_edit(self.course,dict(op="save",id="preview-1",section=m["id"],fields=fields))
        self.assertEqual(len(validate_course(self.course,1)["azs_questions"]),15)
        self.assertEqual(m["questions"][0]["answer"],["пример"])
        apply_edit(self.course,dict(op="archive",id="preview-1"))
        self.assertEqual(len(validate_course(self.course,2)["azs_questions"]),14)

    def test_create(self):
        fields=dict(question="Пример",type="single",options=["A","B"],answer=[1],level=1,topic="",explanation="")
        apply_edit(self.course,dict(op="save",section="preview",fields=fields))
        self.assertEqual(len(validate_course(self.course,1)["azs_questions"]),16)

    def check_file(self,raw):
        data=dict(op="import",section="preview",file=base64.b64encode(raw).decode())
        self.assertEqual(apply_edit(self.course,data),dict(count=1,skipped=0))
        self.assertEqual(apply_edit(self.course,data),dict(count=0,skipped=1))
        self.assertEqual(self.course["modules"][0]["questions"][-1]["answer"],[0,1])

    def test_excel(self):
        import openpyxl
        w=openpyxl.Workbook()
        w.active.append(["Вопрос","Вариант 1","Вариант 2","Ответ","Уровень"])
        w.active.append(["Тест","А","Б","1;2",3])
        f=io.BytesIO()
        w.save(f)
        self.check_file(f.getvalue())

    def test_word(self):
        f=io.BytesIO()
        with zipfile.ZipFile(f,"w") as z:
            xml='<document xmlns="urn:test"><tbl>'
            for row in [["Вопрос","Вариант 1","Вариант 2","Ответ"],["Тест","А","Б","1;2"]]:
                xml+='<tr>'+''.join('<tc><p><r><t>'+v+'</t></r></p></tc>' for v in row)+'</tr>'
            z.writestr('word/document.xml',xml+'</tbl></document>')
        self.check_file(f.getvalue())

    def test_invalid_file(self):
        with self.assertRaises(BankError):
            apply_edit(self.course,dict(op="import",section="preview",file="bad"))

    def test_versioned_bank_flushes_deferred_constraints_before_ddl(self):
        migration = next(m for m in load_migrations() if m.version == 7)
        executable = "\n".join(line for line in migration.sql.splitlines()
                               if not line.lstrip().startswith("--")).lstrip()
        self.assertTrue(executable.startswith("SET CONSTRAINTS ALL IMMEDIATE;"))

    def test_1000(self):
        self.assertEqual(load_migrations()[-1].version,12)
        rows=[dict(level_number=n,title=str(n),enabled=True,attempt_id=None,passed=n<1000) for n in range(1,1001)]
        self.assertTrue(level_statuses(rows,True)[-1]["can_start"])
        rows[9]["passed"]=False
        self.assertFalse(level_statuses(rows,True)[-1]["can_start"])

    def test_access(self):
        @contextmanager
        def fake_db(read_only=False):
            yield object()
        with patch("azs_attempts.db",fake_db),patch("azs_attempts.authenticate",return_value="student"),patch("azs_attempts.require_editor",return_value=False):
            with TestClient(app) as client:
                self.assertEqual(client.get("/api/azs/admin/course").status_code,403)
                self.assertEqual(client.post("/api/azs/admin/edit",json={}).status_code,403)
