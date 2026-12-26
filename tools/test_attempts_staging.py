"""Integration test against a disposable restored staging database; never production."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import hashlib
import json
import os
import secrets
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from azs_attempts import normalized
from azs_rewards import award_completed_attempt

DSN = os.environ["AZS_DATABASE_URL"]
URL = "http://127.0.0.1:18080"


def request(path, token=None, body=None, expected=200):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    data = json.dumps(body).encode() if body is not None else None
    try:
        with urlopen(Request(URL + path, data=data, headers=headers), timeout=10) as response:
            status = response.status
            result = json.load(response)
    except HTTPError as exc:
        status = exc.code
        result = json.load(exc)
    if status != expected:
        raise AssertionError(f"Unexpected HTTP status: {status}, expected {expected}")
    return result


def require_stage(conn):
    if conn.execute("SELECT current_database() AS name").fetchone()["name"] != "azs_staging":
        raise RuntimeError("Not a staging database")


def make_user(conn):
    login = "azs_test_" + uuid4().hex[:16]
    token = secrets.token_urlsafe(32)
    conn.execute("INSERT INTO zbr_web.profiles(login,salt,digest,progress,rev) VALUES (%s,'test-only','test-only',%s,0)", (login, json.dumps({"xp":999999})))
    conn.execute("INSERT INTO zbr_web.sessions(keyhash,login,expires) VALUES (%s,%s,%s)",
                 (hashlib.sha256(token.encode()).hexdigest(), login, int(time.time()) + 600))
    return login, token


def key_for(conn, attempt_id, ordinal):
    return conn.execute("""
        SELECT v.kind,v.options,k.answer_key
        FROM zbr_web.azs_attempt_questions aq
        JOIN zbr_web.azs_question_versions v ON
            (v.question_id,v.version)=(aq.question_id,aq.question_version)
        JOIN zbr_web.azs_question_keys k ON
            (k.question_id,k.version)=(aq.question_id,aq.question_version)
        WHERE aq.attempt_id=%s AND aq.ordinal=%s
    """, (attempt_id, ordinal)).fetchone()


def valid_answer(row):
    return row["answer_key"][0] if row["kind"] == "text" else row["answer_key"]


def wrong_answer(row):
    key, kind = row["answer_key"], row["kind"]
    if kind in ("single","odd"):
        return [next(i for i in range(len(row["options"])) if i not in key)]
    if kind == "multi":
        return [key[0]]
    if kind == "text":
        value = "incorrect-" + uuid4().hex
        assert all(normalized(value) != normalized(v) for v in key)
        return value
    if kind == "gap":
        return ["incorrect-" + uuid4().hex for _ in key]
    if kind == "match":
        return key[1:] + key[:1]
    raise AssertionError("Unexpected type")


def public_question(view):
    q = view["question"]
    assert q is not None
    assert set(q) == {
        "ordinal","question_id","question_version","kind","difficulty",
        "question_text","options","topic","image","pictures","match_options",
    }
    return q


def xp_metrics(view):
    return {key: view[key] for key in ("verified_xp","completed_attempts","answered_questions","correct_answers")}


def earned_medals(view):
    return {item["id"] for item in view["medals"]["items"] if item["earned"]}


def seed_achievement_history(login):
    # Synthetic completed and partial attempts in the isolated database.
    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        require_stage(conn)
        now = conn.execute("SELECT CURRENT_TIMESTAMP AS now").fetchone()["now"]
        questions = conn.execute("""
            SELECT q.id, q.current_version, k.answer_key, v.kind, v.options
            FROM zbr_web.azs_questions q
            JOIN zbr_web.azs_question_versions v ON
                (v.question_id,v.version)=(q.id,q.current_version)
            JOIN zbr_web.azs_question_keys k ON
                (k.question_id,k.version)=(q.id,q.current_version)
            WHERE v.kind='single' ORDER BY q.id LIMIT 2
        """).fetchall()
        assert len(questions) == 2

        for offset, correctness in ((4,[True,True]),(3,[True,True]),(2,[True,True]),(0,[False,True]),(None,[True])):
            completed = now-timedelta(days=offset) if offset is not None else None
            timestamp = completed or now
            created = timestamp-timedelta(minutes=5)
            attempt_id = uuid4()
            conn.execute("""
                INSERT INTO zbr_web.azs_quiz_attempts
                    (id,login,request_id,mode,requested_count,total_questions,created_at,expires_at,completed_at)
                VALUES (%s,%s,%s,'practice',2,2,%s,%s,%s)
            """, (attempt_id,login,uuid4(),created,timestamp+timedelta(hours=1),completed))
            for ordinal,q in enumerate(questions,1):
                conn.execute("""
                    INSERT INTO zbr_web.azs_attempt_questions
                        (attempt_id,ordinal,question_id,question_version,presented_at)
                    VALUES (%s,%s,%s,%s,%s)
                """, (attempt_id,ordinal,q["id"],q["current_version"],
                      created if ordinal <= len(correctness) else None))
                if ordinal <= len(correctness):
                    right = correctness[ordinal-1]
                    answer = q["answer_key"] if right else wrong_answer(q)
                    conn.execute("""
                        INSERT INTO zbr_web.azs_answer_attempts
                            (attempt_id,ordinal,submitted,is_correct,elapsed_ms,answered_at)
                        VALUES (%s,%s,%s,%s,1000,%s)
                    """, (attempt_id,ordinal,Jsonb(answer),right,timestamp))
            if completed:
                award_completed_attempt(conn, attempt_id)


def main():
    users = []
    process = None
    try:
        with psycopg.connect(DSN, row_factory=dict_row) as conn:
            require_stage(conn)
            first = make_user(conn)
            second = make_user(conn)
        # Only clean up users after successful insertion and commit.
        users = [first[0], second[0]]
        token, other = first[1], second[1]
        process = subprocess.Popen(
            [sys.executable, "-B", "-m", "uvicorn", "azs_attempts:app", "--host",
             "127.0.0.1", "--port", "18080", "--log-level", "warning", "--no-access-log"],
            cwd=os.path.dirname(os.path.abspath(__file__)),
        )
        for _ in range(50):
            try:
                request("/health")
                break
            except (URLError, ConnectionError):
                if process.poll() is not None:
                    raise RuntimeError("Staging API exited")
                time.sleep(0.2)
        else:
            raise RuntimeError("Staging API did not become ready")

        request("/questions.js", expected=404)
        request("/api/azs/progress", expected=401)
        zero_progress = {"verified_xp":0,"completed_attempts":0,"answered_questions":0,"correct_answers":0}
        assert xp_metrics(request("/api/azs/progress", token)) == zero_progress
        assert xp_metrics(request("/api/azs/progress", other)) == zero_progress
        body = {"request_id": str(uuid4()), "count": 3}
        request("/api/azs/attempts", body=body, expected=401)
        view = request("/api/azs/attempts", token, body)
        assert view["total"] == 3 and view["status"] == "active"
        attempt_id = view["attempt_id"]
        path = "/api/azs/attempts/" + attempt_id
        q = public_question(view)
        assert q["ordinal"] == 1
        replay = request("/api/azs/attempts", token, body)
        assert replay["attempt_id"] == attempt_id and replay["question"] == q
        request("/api/azs/attempts", token, {**body,"count": 4}, expected=409)
        request(path, other, expected=404)

        with psycopg.connect(DSN, row_factory=dict_row) as conn:
            require_stage(conn)
            key1, key2, key3 = [key_for(conn, attempt_id, n) for n in (1,2,3)]

        request(path + "/answers", token, {"ordinal": 2, "answer": valid_answer(key2)}, expected=409)
        request(path + "/answers", token, {"ordinal": 1, "answer": True}, expected=400)
        request(path + "/answers", other, {"ordinal": 1, "answer": valid_answer(key1)}, expected=404)
        ans1 = {"ordinal": 1, "answer": valid_answer(key1)}
        first_result = request(path + "/answers", token, ans1)
        assert first_result["correct"] and not first_result["replayed"] and first_result["answered"] == 1
        assert first_result["attempt_xp"] == 0 and not first_result["awarded_now"]
        assert xp_metrics(request("/api/azs/progress", token)) == zero_progress
        request(path + "/answers", token, {**ans1, "xp":999999}, expected=400)
        retransmit = request(path + "/answers", token, ans1)
        assert retransmit["replayed"] and retransmit["answered"] == 1 and retransmit["correct_count"] == 1
        assert retransmit["elapsed_ms"] == first_result["elapsed_ms"]
        request(path + "/answers", token, {"ordinal": 1, "answer": wrong_answer(key1)}, expected=409)

        assert public_question(request(path, token))["ordinal"] == 2
        second_result = request(path + "/answers", token, {"ordinal": 2, "answer": wrong_answer(key2)})
        assert not second_result["correct"] and second_result["answered"] == 2

        assert public_question(request(path, token))["ordinal"] == 3
        last_body = {"ordinal": 3, "answer": valid_answer(key3)}
        with ThreadPoolExecutor(max_workers=2) as pool:
            final = list(pool.map(lambda _: request(path + "/answers", token, last_body), range(2)))
        assert all(r["completed"] and r["correct_count"] == 2 and r["answered"] == 3 for r in final)
        assert all(r["attempt_xp"] == 25 for r in final)
        assert sum(r["awarded_now"] for r in final) == 1
        assert sum(r["replayed"] for r in final) == 1
        again = request(path + "/answers", token, last_body)
        assert again["attempt_xp"] == 25 and again["replayed"] and not again["awarded_now"]
        done = request(path, token)
        assert done["status"] == "completed" and done["question"] is None and done["correct_count"] == 2
        assert done["attempt_xp"] == 25
        expected_progress = {"verified_xp":25,"completed_attempts":1,"answered_questions":3,"correct_answers":2}
        assert xp_metrics(request("/api/azs/progress", token)) == expected_progress
        assert xp_metrics(request("/api/azs/progress", other)) == zero_progress
        with psycopg.connect(DSN, row_factory=dict_row) as conn:
            require_stage(conn)
            row = conn.execute("""
                SELECT count(*) AS total, count(*) FILTER(WHERE is_correct) AS correct
                FROM zbr_web.azs_answer_attempts WHERE attempt_id=%s
            """, (attempt_id,)).fetchone()
            assert row == {"total":3,"correct":2}
            award = conn.execute("""
                SELECT count(*) AS awards, sum(xp) AS xp
                FROM zbr_web.azs_xp_awards WHERE attempt_id=%s
            """, (attempt_id,)).fetchone()
            assert award == {"awards":1,"xp":25}
            old_progress = conn.execute("SELECT progress FROM zbr_web.profiles WHERE login=%s", (first[0],)).fetchone()
            assert json.loads(old_progress["progress"]) == {"xp":999999}

        # Expired attempts cannot accept a new answer.
        expired = request("/api/azs/attempts", token, {"request_id":str(uuid4()),"count":1})
        exp_id = expired["attempt_id"]
        with psycopg.connect(DSN, row_factory=dict_row) as conn:
            require_stage(conn)
            exp_key = key_for(conn, exp_id, 1)
            conn.execute("""
                UPDATE zbr_web.azs_quiz_attempts SET created_at=CURRENT_TIMESTAMP-interval '2 hours',
                    expires_at=CURRENT_TIMESTAMP-interval '1 hour' WHERE id=%s
            """, (exp_id,))
        exp_path = "/api/azs/attempts/" + exp_id
        assert request(exp_path, token)["status"] == "expired"
        request(exp_path + "/answers", token, {"ordinal":1,"answer":valid_answer(exp_key)}, expected=409)

        assert xp_metrics(request("/api/azs/progress", token)) == expected_progress
        verified = request("/api/azs/progress", token)
        assert verified["streak_timezone"] == "UTC"
        assert verified["current_correct_streak"] == 1 and verified["best_correct_streak"] == 1
        assert verified["current_day_streak"] == 1 and verified["best_day_streak"] == 1
        assert earned_medals(verified) == {"lessons_1"}
        seed_achievement_history(second[0])
        historic = request("/api/azs/progress", other)
        assert xp_metrics(historic) == {
            "verified_xp":90,"completed_attempts":4,"answered_questions":8,"correct_answers":7
        }
        assert historic["current_correct_streak"] == 1 and historic["best_correct_streak"] == 6
        assert historic["current_day_streak"] == 1 and historic["best_day_streak"] == 3
        assert historic["active_days"] == 4 and historic["medals"]["total"] == 15
        assert earned_medals(historic) == {"lessons_1","correct_streak_5","day_streak_3"}
        assert historic["medals"]["earned_count"] == 3
        assert earned_medals(request("/api/azs/progress", other)) == earned_medals(historic)
        print("VERIFIED_STREAKS_OK")
        print("MEDALS_OK")
        print("INCOMPLETE_ATTEMPTS_EXCLUDED")
        print("XP_AWARD_OK")
        print("XP_CONCURRENT_REPLAY_OK")
        print("VERIFIED_PROGRESS_OK")
        print("LEGACY_XP_SEPARATED")
        print("PRACTICE_API_OK")
        print("ANSWER_HISTORY_OK")
        print("REPLAY_IDEMPOTENCY_OK")
        print("OWNERSHIP_AND_EXPIRY_OK")
    finally:
        if process:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        if users:
            with psycopg.connect(DSN, row_factory=dict_row) as conn:
                require_stage(conn)
                for table in ("azs_xp_awards", "azs_answer_attempts", "azs_attempt_questions"):
                    conn.execute(
                        f"DELETE FROM zbr_web.{table} WHERE attempt_id IN "
                        "(SELECT id FROM zbr_web.azs_quiz_attempts WHERE login=ANY(%s))",
                        (users,),
                    )
                conn.execute("DELETE FROM zbr_web.azs_quiz_attempts WHERE login=ANY(%s)", (users,))
                conn.execute("DELETE FROM zbr_web.sessions WHERE login=ANY(%s)", (users,))
                conn.execute("DELETE FROM zbr_web.profiles WHERE login=ANY(%s)", (users,))
    print("SYNTHETIC_USERS_REMOVED")


BACKFILL_LOGIN = "azs_xp_backfill_fixture"


def seed_backfill():
    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        require_stage(conn)
        conn.execute(
            "INSERT INTO zbr_web.profiles(login,salt,digest,progress,rev) VALUES (%s,'test-only','test-only',%s,0)",
            (BACKFILL_LOGIN, json.dumps({"xp":999999})),
        )
        q = conn.execute("""
            SELECT q.id, q.current_version, k.answer_key
            FROM zbr_web.azs_questions q
            JOIN zbr_web.azs_question_versions v ON
                (v.question_id,v.version)=(q.id,q.current_version)
            JOIN zbr_web.azs_question_keys k ON
                (k.question_id,k.version)=(q.id,q.current_version)
            WHERE v.kind='single' ORDER BY q.id LIMIT 1
        """).fetchone()
        if not q:
            raise RuntimeError("Backfill fixture needs a single-choice question")
        attempt = uuid4()
        conn.execute("""
            INSERT INTO zbr_web.azs_quiz_attempts
                (id,login,request_id,mode,requested_count,total_questions,expires_at,completed_at)
            VALUES (%s,%s,%s,'practice',1,1,CURRENT_TIMESTAMP+interval '1 hour',CURRENT_TIMESTAMP)
        """, (attempt, BACKFILL_LOGIN, uuid4()))
        conn.execute("""
            INSERT INTO zbr_web.azs_attempt_questions(attempt_id,ordinal,question_id,question_version,presented_at)
            VALUES (%s,1,%s,%s,CURRENT_TIMESTAMP)
        """, (attempt, q["id"], q["current_version"]))
        conn.execute("""
            INSERT INTO zbr_web.azs_answer_attempts(attempt_id,ordinal,submitted,is_correct,elapsed_ms)
            VALUES (%s,1,%s,true,1)
        """, (attempt, Jsonb(q["answer_key"])))
    print("BACKFILL_FIXTURE_OK")


def check_backfill():
    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        require_stage(conn)
        row = conn.execute("""
            SELECT a.id, x.xp, x.correct_count, x.total_questions
            FROM zbr_web.azs_quiz_attempts a
            JOIN zbr_web.azs_xp_awards x ON x.attempt_id=a.id
            WHERE a.login=%s
        """, (BACKFILL_LOGIN,)).fetchone()
        assert row and (row["xp"], row["correct_count"], row["total_questions"]) == (15, 1, 1)
        for table in ("azs_xp_awards","azs_answer_attempts","azs_attempt_questions"):
            conn.execute(f"DELETE FROM zbr_web.{table} WHERE attempt_id=%s", (row["id"],))
        conn.execute("DELETE FROM zbr_web.azs_quiz_attempts WHERE id=%s", (row["id"],))
        conn.execute("DELETE FROM zbr_web.profiles WHERE login=%s", (BACKFILL_LOGIN,))
    print("XP_BACKFILL_OK")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        main()
    elif sys.argv[1:] == ["--seed-backfill"]:
        seed_backfill()
    elif sys.argv[1:] == ["--check-backfill"]:
        check_backfill()
    else:
        raise SystemExit("Unknown test command")
