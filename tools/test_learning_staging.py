"""Run real PostgreSQL analytics, review, group mutation and isolation checks; roll back fixtures."""
import os
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from fastapi import HTTPException

from azs_bank_admin import require_staging
from azs_learning import (dashboard,review_queue,review_row,public_review,submit_review,
    group_rows,group_detail,change_group,change_member,change_role,role_of)
from azs_rewards import award_completed_attempt


def denied(status, callback):
    try:
        callback()
    except HTTPException as exc:
        assert exc.status_code==status,(exc.status_code,status)
    else:
        raise AssertionError("Unexpected authorization or validation success")


def main():
    dsn=os.environ["AZS_DATABASE_URL"]
    # One transaction that is rolled back even on success. No fixture remains.
    with psycopg.connect(dsn,row_factory=dict_row) as conn:
        with conn.transaction(force_rollback=True):
            require_staging(conn)
            assert role_of(conn,"preview-only")=="admin"
            assert role_of(conn,"preview-teacher")=="teacher"
            own=group_rows(conn,"preview-teacher","teacher")
            assert len(own)==1 and own[0]["members"]==1
            gid=own[0]["id"]
            assert group_detail(conn,"preview-teacher","teacher",gid)["learners"][0]["login"]=="preview-learner"
            denied(403,lambda:group_detail(conn,"preview-learner","student",gid))
            other=change_group(conn,"preview-only",dict(id=None,title="Другая группа",teacher_login=None,active=True))
            from uuid import UUID
            other_id=UUID(other["id"])
            denied(404,lambda:group_detail(conn,"preview-teacher","teacher",other_id))
            assert group_detail(conn,"preview-only","admin",other_id)["members"]==0
            denied(409,lambda:change_group(conn,"preview-only",dict(id=None,title="Другая группа",teacher_login=None,active=True)))
            denied(403,lambda:change_role(conn,"preview-only",dict(login="preview-only",role="student")))
            denied(400,lambda:change_role(conn,"preview-only",dict(login="preview-outsider",role="admin")))
            denied(409,lambda:change_role(conn,"preview-only",dict(login="preview-teacher",role="student")))
            assert change_role(conn,"preview-only",dict(login="preview-outsider",role="editor"))["role"]=="editor"
            assert change_member(conn,"preview-only",dict(group_id=str(other_id),login="preview-outsider",member=True))["member"]
            change_member(conn,"preview-only",dict(group_id=str(other_id),login="preview-outsider",member=True))
            assert group_detail(conn,"preview-only","admin",other_id)["members"]==1
            change_member(conn,"preview-only",dict(group_id=str(other_id),login="preview-outsider",member=False))
            assert group_detail(conn,"preview-only","admin",other_id)["members"]==0
            print("GROUP_ROLE_SCOPE_OK")

            # Valid, explicitly synthetic completed practice fixture: one wrong response.
            aid=uuid4()
            conn.execute("""
                INSERT INTO zbr_web.azs_quiz_attempts(id,login,request_id,mode,requested_count,total_questions,expires_at,completed_at)
                VALUES (%s,'preview-learner',%s,'practice',1,1,CURRENT_TIMESTAMP+interval '1 day',CURRENT_TIMESTAMP)
            """,(aid,uuid4()))
            conn.execute("""
                INSERT INTO zbr_web.azs_attempt_questions(attempt_id,ordinal,question_id,question_version,presented_at)
                VALUES (%s,1,'preview-1',1,CURRENT_TIMESTAMP)
            """,(aid,))
            conn.execute("""
                INSERT INTO zbr_web.azs_answer_attempts(attempt_id,ordinal,submitted,is_correct,elapsed_ms)
                VALUES (%s,1,%s,false,100)
            """,(aid,Jsonb([0])))
            assert award_completed_attempt(conn,aid)==(5,True)
            d=dashboard(conn,"preview-learner","student")
            assert d["verified"]["verified_xp"]==5 and len(d["daily"])==14 and d["daily"][-1]["xp"]==5
            assert d["stats"]["first_accuracy"]==0 and d["stats"]["mistakes"]==1 and d["review_due"]==1
            assert d["sections"][0]["first_total"]==1
            assert dashboard(conn,"preview-outsider","editor")["verified"]["verified_xp"]==0
            learner=group_detail(conn,"preview-teacher","teacher",gid)["learners"][0]
            assert learner["xp"]==5 and learner["first_accuracy"]==0 and learner["review_due"]==1
            print("LEARNING_ANALYTICS_OK")

            assert review_queue(conn,"preview-learner")["total"]==1
            assert review_queue(conn,"preview-outsider")["total"]==0
            denied(404,lambda:review_row(conn,"preview-outsider","preview-1",1))
            payload=public_review(review_row(conn,"preview-learner","preview-1",1))
            assert "answer_key" not in payload and "explanation" not in payload
            denied(400,lambda:submit_review(conn,"preview-learner","preview-1",1,dict(submission_id=str(uuid4()),answer=[])))
            wrong=dict(submission_id=str(uuid4()),answer=[0])
            r=submit_review(conn,"preview-learner","preview-1",1,wrong)
            assert r==dict(correct=False,explanation="",replayed=False,xp=0)
            assert submit_review(conn,"preview-learner","preview-1",1,wrong)["replayed"]
            assert review_queue(conn,"preview-learner")["total"]==1
            right=dict(submission_id=str(uuid4()),answer=[1])
            r=submit_review(conn,"preview-learner","preview-1",1,right)
            assert r["correct"] and r["xp"]==0 and r["explanation"]
            assert submit_review(conn,"preview-learner","preview-1",1,right)["replayed"]
            denied(409,lambda:submit_review(conn,"preview-learner","preview-1",1,{**right,"answer":[0]}))
            denied(404,lambda:review_row(conn,"preview-learner","preview-1",1))
            d=dashboard(conn,"preview-learner","student")
            assert d["verified"]["verified_xp"]==5 and d["review_due"]==0 and d["stats"]["mistakes"]==1
            print("PERSONAL_REVIEW_NO_XP_OK")

            # A completed level contains canonical correct answers AND a retry
            # history. Analytics must count the retry history exactly once.
            level_attempt=uuid4()
            conn.execute("""
                INSERT INTO zbr_web.azs_quiz_attempts(id,login,request_id,mode,requested_count,total_questions,completed_at)
                VALUES (%s,'preview-learner',%s,'level',15,15,CURRENT_TIMESTAMP)
            """,(level_attempt,uuid4()))
            conn.execute("""
                INSERT INTO zbr_web.azs_level_attempts(attempt_id,login,level_number,section_ids)
                VALUES (%s,'preview-learner',1,'[]'::jsonb)
            """,(level_attempt,))
            questions=conn.execute("""
                SELECT q.id,v.kind,k.answer_key FROM zbr_web.azs_questions q
                JOIN zbr_web.azs_question_versions v ON (v.question_id,v.version)=(q.id,1)
                JOIN zbr_web.azs_question_keys k ON (k.question_id,k.version)=(v.question_id,v.version)
                ORDER BY q.sort_order
            """).fetchall()
            assert len(questions)==15
            for number,q in enumerate(questions,1):
                key=q["answer_key"]
                answer=key[0] if q["kind"]=="text" else key
                conn.execute("""
                    INSERT INTO zbr_web.azs_attempt_questions(attempt_id,ordinal,question_id,question_version,match_options,presented_at)
                    VALUES (%s,%s,%s,1,%s,CURRENT_TIMESTAMP)
                """,(level_attempt,number,q["id"],Jsonb(key if q["kind"]=="match" else [])))
                try_no=1
                if q["id"]=="preview-7":
                    conn.execute("""
                        INSERT INTO zbr_web.azs_level_responses(attempt_id,ordinal,try_number,submission_id,submitted,is_correct,elapsed_ms)
                        VALUES (%s,%s,1,%s,%s,false,100)
                    """,(level_attempt,number,uuid4(),Jsonb([0])))
                    try_no=2
                conn.execute("""
                    INSERT INTO zbr_web.azs_level_responses(attempt_id,ordinal,try_number,submission_id,submitted,is_correct,elapsed_ms)
                    VALUES (%s,%s,%s,%s,%s,true,100)
                """,(level_attempt,number,try_no,uuid4(),Jsonb(answer)))
                conn.execute("""
                    INSERT INTO zbr_web.azs_answer_attempts(attempt_id,ordinal,submitted,is_correct,elapsed_ms)
                    VALUES (%s,%s,%s,true,100)
                """,(level_attempt,number,Jsonb(answer)))
            assert award_completed_attempt(conn,level_attempt)==(155,True)
            d=dashboard(conn,"preview-learner","student")
            assert d["verified"]["verified_xp"]==160 and d["levels"]["passed"]==1
            assert d["stats"]["first_total"]==16 and d["stats"]["first_correct"]==14
            assert d["stats"]["submissions"]==17 and d["stats"]["mistakes"]==2
            assert d["stats"]["first_accuracy"]==87.5 and d["review_due"]==1
            assert review_queue(conn,"preview-learner")["items"][0]["question_id"]=="preview-7"
            print("LEVEL_STATISTICS_NO_DOUBLE_COUNT_OK")
    with psycopg.connect(dsn,row_factory=dict_row) as conn:
        require_staging(conn)
        assert conn.execute("SELECT count(*) AS n FROM zbr_web.azs_quiz_attempts").fetchone()["n"]==0
        assert conn.execute("SELECT count(*) AS n FROM zbr_web.azs_review_responses").fetchone()["n"]==0
        assert conn.execute("SELECT count(*) AS n FROM zbr_web.azs_learning_groups").fetchone()["n"]==1
        assert role_of(conn,"preview-outsider")=="student"
    print("LEARNING_STAGING_ROLLBACK_OK")


if __name__=="__main__":
    main()
