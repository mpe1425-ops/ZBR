"""Exercise the post-migration versioned bank in a disposable synthetic schema."""
import copy
import json
import os
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row
from azs_bank_admin import BankConflict,BankError,bank_report,change_difficulty,require_editor,synchronize,require_staging
from azs_levels import availability

DSN=os.environ["AZS_DATABASE_URL"]


def main():
    with psycopg.connect(DSN,row_factory=dict_row) as conn:
        require_staging(conn)
        try:
            initial=bank_report(conn)
            assert initial["revision"]==1 and initial["fresh"] and initial["counts"]=={1:10,2:3,3:2}
            assert len(initial["questions"])==15
            assert require_editor(conn,"preview-only") and not require_editor(conn,"no-such-student")
            assert synchronize(conn,1)=={"revision":1,"new_versions":0,"changed":False}
            from azs_levels import select_questions
            from azs_edit import edit
            assert len(select_questions(conn,[],"preview-only"))==15
            with conn.transaction(force_rollback=True):
                assert edit(conn,dict(op="section",title="Extra",revision=1))["revision"]==2
                assert edit(conn,dict(op="archive",id="preview-1",revision=2))["revision"]==3
                assert not bank_report(conn)["content_ready"]
            print("BUNDLE_EDIT_AND_SELECTION_OK")
            aid=uuid4()
            conn.execute("""
                INSERT INTO zbr_web.azs_quiz_attempts(id,login,request_id,mode,requested_count,total_questions,expires_at)
                VALUES (%s,'preview-only',%s,'practice',1,1,CURRENT_TIMESTAMP+interval '1 day')
            """,(aid,uuid4()))
            conn.execute("INSERT INTO zbr_web.azs_attempt_questions(attempt_id,ordinal,question_id,question_version) VALUES (%s,1,'preview-1',1)",(aid,))
            update=change_difficulty(conn,1,"preview-1",2)
            assert update=={"revision":2,"new_versions":1,"changed":True}
            report=bank_report(conn)
            assert report["fresh"] and not report["content_ready"] and report["deficit"]=={1:1,2:0,3:0}
            assert availability(conn,[])=={1:9,2:4,3:2}
            assert change_difficulty(conn,2,"preview-1",2)["new_versions"]==0
            try: change_difficulty(conn,1,"preview-1",3)
            except BankConflict: pass
            else: raise AssertionError("Stale edit accepted")
            print("BANK_DIFFICULTY_AND_REVISION_OK")

            source=conn.execute("SELECT content FROM zbr_web.zbr_course WHERE id=1").fetchone()["content"]
            course=json.loads(source)
            module=course["modules"][0]
            moved=module["questions"].pop(0);moved["level"]=1;moved["answer"]=[2]
            retired=module["questions"].pop(0)
            addition=copy.deepcopy(retired);addition["id"]="preview-new";module["questions"].insert(0,addition)
            course["modules"].insert(0,dict(id="second",title="Другой раздел",description="",symbol="B",theme="green",questions=[moved]))
            conn.execute("UPDATE zbr_web.zbr_course SET rev=3,content=%s WHERE id=1",(json.dumps(course,ensure_ascii=False),))
            assert not bank_report(conn)["fresh"]
            try:change_difficulty(conn,3,"preview-1",2)
            except BankConflict:pass
            else:raise AssertionError("Stale bank accepted edit")
            result=synchronize(conn,3)
            assert result["new_versions"]==2 and result["revision"]==3
            # The earlier attempt still references its ORIGINAL question and solution.
            pinned=conn.execute("""
                SELECT aq.question_version,v.difficulty,v.source_primary_section_id,k.answer_key
                FROM zbr_web.azs_attempt_questions aq
                JOIN zbr_web.azs_question_versions v ON (v.question_id,v.version)=(aq.question_id,aq.question_version)
                JOIN zbr_web.azs_question_keys k ON (k.question_id,k.version)=(aq.question_id,aq.question_version)
                WHERE aq.attempt_id=%s
            """,(aid,)).fetchone()
            assert pinned=={"question_version":1,"difficulty":1,"source_primary_section_id":"preview","answer_key":[1]}
            current=conn.execute("SELECT current_version,primary_section_id FROM zbr_web.azs_questions WHERE id='preview-1'").fetchone()
            assert current=={"current_version":3,"primary_section_id":"second"}
            assert conn.execute("SELECT active FROM zbr_web.azs_questions WHERE id='preview-2'").fetchone()["active"] is False
            report=bank_report(conn)
            assert report["fresh"] and report["content_ready"] and len(report["questions"])==15 and report["counts"]=={1:10,2:3,3:2}
            assert availability(conn,["second"])=={1:1,2:0,3:0}
            assert "preview-2" not in {q["id"] for q in report["questions"]}
            assert "answer_key" not in report["questions"][0]
            print("BANK_ARCHIVE_REORDER_AND_PINNED_VERSION_OK")

            # Validate an invalid import before any mutations, then roll back its source update.
            course["modules"][0]["questions"][0]["answer"]=[99]
            try:
                with conn.transaction():
                    conn.execute("UPDATE zbr_web.zbr_course SET rev=4,content=%s WHERE id=1",(json.dumps(course,ensure_ascii=False),))
                    synchronize(conn,4)
                    raise AssertionError("Invalid source accepted")
            except BankError: pass
            assert bank_report(conn)["revision"]==3 and bank_report(conn)["fresh"]
            conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
            print("BANK_INVALID_SOURCE_ROLLBACK_OK")
        finally:
            conn.rollback()
    with psycopg.connect(DSN,row_factory=dict_row) as conn:
        initial=bank_report(conn)
        assert initial["revision"]==1 and initial["fresh"] and initial["counts"]=={1:10,2:3,3:2}
        assert conn.execute("SELECT count(*) AS n FROM zbr_web.azs_question_versions").fetchone()["n"]==15
        assert conn.execute("SELECT count(*) AS n FROM zbr_web.azs_quiz_attempts").fetchone()["n"]==0
    print("BANK_ADMIN_STAGING_OK")

if __name__=="__main__":main()
