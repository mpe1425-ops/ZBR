"""Integration test of the 15/15 mastery path on an isolated restored bank."""
import os
import subprocess
import sys
import time
from urllib.error import URLError
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from test_attempts_staging import (
    DSN, request, require_stage, make_user, key_for, valid_answer, wrong_answer, xp_metrics
)


def seed_test_questions():
    ids = []
    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        require_stage(conn)
        section = conn.execute("SELECT id FROM zbr_web.azs_sections ORDER BY sort_order LIMIT 1").fetchone()["id"]
        position = conn.execute("""
            SELECT COALESCE(MAX(sort_order),-1)+1 AS n FROM zbr_web.azs_questions
            WHERE primary_section_id=%s
        """, (section,)).fetchone()["n"]
        rev = conn.execute("SELECT rev FROM zbr_web.zbr_course WHERE id=1").fetchone()["rev"]
        for difficulty, count in ((2,3),(3,2)):
            for _ in range(count):
                qid = "azs_fixture_" + uuid4().hex[:16]
                raw = dict(id=qid,type="single",level=difficulty,question="Synthetic staging test",
                           options=["A","B"],answer=[0],explanation="Synthetic only")
                conn.execute("""
                    INSERT INTO zbr_web.azs_questions(id,primary_section_id,sort_order,current_version)
                    VALUES (%s,%s,%s,1)
                """, (qid,section,position))
                conn.execute("""
                    INSERT INTO zbr_web.azs_question_versions
                        (question_id,version,kind,difficulty,question_text,options,topic,image,pictures,source_course_revision)
                    VALUES (%s,1,'single',%s,%s,%s,'','','[]'::jsonb,%s)
                """, (qid,difficulty,raw["question"],Jsonb(raw["options"]),rev))
                conn.execute("""
                    INSERT INTO zbr_web.azs_question_keys(question_id,version,answer_key,explanation,legacy_snapshot)
                    VALUES (%s,1,%s,%s,%s)
                """, (qid,Jsonb(raw["answer"]),raw["explanation"],Jsonb(raw)))
                conn.execute("""
                    INSERT INTO zbr_web.azs_question_sections(question_id,section_id,sort_order)
                    VALUES (%s,%s,0)
                """, (qid,section))
                position += 1
                ids.append(qid)
    return ids, section


def cleanup(users, fixture_ids):
    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        require_stage(conn)
        if users:
            for table in ("azs_xp_awards","azs_level_responses","azs_answer_attempts","azs_attempt_questions"):
                conn.execute(
                    f"DELETE FROM zbr_web.{table} WHERE attempt_id IN "
                    "(SELECT id FROM zbr_web.azs_quiz_attempts WHERE login=ANY(%s))",
                    (users,),
                )
            conn.execute("DELETE FROM zbr_web.azs_level_attempts WHERE login=ANY(%s)", (users,))
            conn.execute("DELETE FROM zbr_web.azs_quiz_attempts WHERE login=ANY(%s)", (users,))
            conn.execute("DELETE FROM zbr_web.sessions WHERE login=ANY(%s)", (users,))
            conn.execute("DELETE FROM zbr_web.profiles WHERE login=ANY(%s)", (users,))
        if fixture_ids:
            conn.execute("DELETE FROM zbr_web.azs_question_sections WHERE question_id=ANY(%s)", (fixture_ids,))
            conn.execute("DELETE FROM zbr_web.azs_question_keys WHERE question_id=ANY(%s)", (fixture_ids,))
            conn.execute("DELETE FROM zbr_web.azs_question_versions WHERE question_id=ANY(%s)", (fixture_ids,))
            conn.execute("DELETE FROM zbr_web.azs_questions WHERE id=ANY(%s)", (fixture_ids,))


def main():
    process, users, fixture_ids = None, [], []
    try:
        with psycopg.connect(DSN, row_factory=dict_row) as conn:
            require_stage(conn)
            first, second = make_user(conn), make_user(conn)
        users = [first[0], second[0]]
        token, other = first[1], second[1]
        process = subprocess.Popen(
            [sys.executable,"-B","-m","uvicorn","azs_attempts:app","--host","127.0.0.1",
             "--port","18080","--log-level","warning","--no-access-log"],
            cwd=os.path.dirname(os.path.abspath(__file__)),
        )
        for _ in range(50):
            try:
                request("/health")
                break
            except (URLError, ConnectionError):
                if process.poll() is not None:
                    raise RuntimeError("API exited")
                time.sleep(0.2)
        else:
            raise RuntimeError("API not ready")

        request("/api/azs/levels", expected=401)
        initial = request("/api/azs/levels", token)
        assert not initial["content_ready"]
        assert initial["bank_available"] == {"1":36,"2":0,"3":0}
        assert [x["status"] for x in initial["levels"]] == ["available","locked","locked"]
        body = {"request_id":str(uuid4())}
        result = request("/api/azs/levels/1/attempts", token, body, expected=409)
        assert result["detail"]["code"] == "INSUFFICIENT_QUESTIONS"
        request("/api/azs/levels/2/attempts", token, {"request_id":str(uuid4())}, expected=409)
        print("CONTENT_SHORTAGE_OK")

        fixture_ids, section = seed_test_questions()
        ready = request("/api/azs/levels", token)
        assert ready["content_ready"] and ready["levels"][0]["can_start"]
        filtered = request("/api/azs/levels/1/attempts", token,
                           {"request_id":str(uuid4()),"section_ids":[section]}, expected=409)
        assert filtered["detail"]["code"] == "INSUFFICIENT_QUESTIONS"
        print("SECTION_FILTER_OK")
        view = request("/api/azs/levels/1/attempts", token, body)
        assert view["mode"] == "level" and view["total"] == 15
        aid = view["attempt_id"]
        path = "/api/azs/attempts/" + aid
        assert request("/api/azs/levels/1/attempts",token,body)["attempt_id"] == aid
        assert request("/api/azs/levels/1/attempts",token,{"request_id":str(uuid4())})["attempt_id"] == aid
        request("/api/azs/attempts",token,body,expected=409)
        request(path,other,expected=404)
        with psycopg.connect(DSN,row_factory=dict_row) as conn:
            require_stage(conn)
            mix = conn.execute("""
                SELECT v.difficulty,count(*) AS n FROM zbr_web.azs_attempt_questions aq
                JOIN zbr_web.azs_question_versions v ON
                    (v.question_id,v.version)=(aq.question_id,aq.question_version)
                WHERE aq.attempt_id=%s GROUP BY v.difficulty
            """,(aid,)).fetchall()
            assert {r["difficulty"]:r["n"] for r in mix} == {1:10,2:3,3:2}
            keys = [key_for(conn,aid,n) for n in range(1,16)]
        print("BALANCED_10_3_2_OK")

        for ordinal,key in enumerate(keys,1):
            current = request(path,token)
            assert current["question"]["ordinal"] == ordinal and current["try_number"] == 1
            qid = current["question"]["question_id"]
            assert "answer_key" not in current["question"] and "explanation" not in current["question"]
            if ordinal == 2:
                wrong = {"ordinal":ordinal,"answer":wrong_answer(key),"submission_id":str(uuid4())}
                response = request(path+"/answers",token,wrong)
                assert not response["correct"] and response["repeat"] and response["mastered"] == 1
                assert "correct_answer" not in response and "explanation" not in response
                repeated = request(path+"/answers",token,wrong)
                assert repeated["replayed"] and repeated["try_number"] == 1
                after = request(path,token)
                assert after["question"]["question_id"] == qid and after["try_number"] == 2
                wrong2 = {**wrong,"submission_id":str(uuid4())}
                second_wrong = request(path+"/answers",token,wrong2)
                assert second_wrong["repeat"] and second_wrong["try_number"] == 2
                assert request(path,token)["try_number"] == 3
                assert xp_metrics(request("/api/azs/progress",token))["verified_xp"] == 0
            good = {"ordinal":ordinal,"answer":valid_answer(key),"submission_id":str(uuid4())}
            response = request(path+"/answers",token,good)
            assert response["correct"] and response["mastered"] == ordinal
            if ordinal < 15:
                assert not response["passed"] and response["attempt_xp"] == 0
            if ordinal == 14:
                m = request("/api/azs/levels",token)
                assert m["levels"][1]["status"] == "locked"
            if ordinal == 15:
                assert response["passed"] and response["attempt_xp"] == 155 and response["awarded_now"]
                replay = request(path+"/answers",token,good)
                assert replay["replayed"] and not replay["awarded_now"] and replay["attempt_xp"] == 155

        finished = request(path,token)
        assert finished["status"] == "completed" and finished["level"]["passed"] and finished["question"] is None
        progress = request("/api/azs/progress",token)
        assert xp_metrics(progress) == {"verified_xp":155,"completed_attempts":1,"answered_questions":15,"correct_answers":15}
        assert (progress["total_submissions"],progress["correct_submissions"],progress["first_try_correct_questions"]) == (17,15,14)
        assert progress["current_correct_streak"] == 14 and progress["best_correct_streak"] == 14
        assert [x["status"] for x in request("/api/azs/levels",token)["levels"]] == ["passed","available","locked"]
        assert request("/api/azs/levels/1/attempts",token,{"request_id":str(uuid4())})["attempt_id"] == aid
        assert request("/api/azs/levels/2/attempts",token,{"request_id":str(uuid4())})["level"]["level_number"] == 2

        print("MASTERY_REPEAT_OK")
        print("LEVEL_15_OF_15_OK")
        print("LEVEL_UNLOCK_OK")
        print("LEVEL_RETRY_HISTORY_OK")
        print("LEVEL_XP_ONCE_OK")
    finally:
        if process:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        if users or fixture_ids:
            cleanup(users,fixture_ids)
    print("LEVEL_FIXTURES_REMOVED")


if __name__ == "__main__":
    main()
