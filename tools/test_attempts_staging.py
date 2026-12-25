"""Integration test against a disposable restored staging database; never production."""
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

from azs_attempts import normalized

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
    conn.execute("INSERT INTO zbr_web.profiles(login,salt,digest,progress,rev) VALUES (%s,'test-only','test-only','{}',0)", (login,))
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
        retransmit = request(path + "/answers", token, ans1)
        assert retransmit["replayed"] and retransmit["answered"] == 1 and retransmit["correct_count"] == 1
        assert retransmit["elapsed_ms"] == first_result["elapsed_ms"]
        request(path + "/answers", token, {"ordinal": 1, "answer": wrong_answer(key1)}, expected=409)

        assert public_question(request(path, token))["ordinal"] == 2
        second_result = request(path + "/answers", token, {"ordinal": 2, "answer": wrong_answer(key2)})
        assert not second_result["correct"] and second_result["answered"] == 2

        assert public_question(request(path, token))["ordinal"] == 3
        last = request(path + "/answers", token, {"ordinal": 3, "answer": valid_answer(key3)})
        assert last["completed"] and last["correct_count"] == 2 and last["answered"] == 3
        done = request(path, token)
        assert done["status"] == "completed" and done["question"] is None and done["correct_count"] == 2
        with psycopg.connect(DSN, row_factory=dict_row) as conn:
            require_stage(conn)
            row = conn.execute("""
                SELECT count(*) AS total, count(*) FILTER(WHERE is_correct) AS correct
                FROM zbr_web.azs_answer_attempts WHERE attempt_id=%s
            """, (attempt_id,)).fetchone()
            assert row == {"total":3,"correct":2}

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
                for table in ("azs_answer_attempts", "azs_attempt_questions"):
                    conn.execute(
                        f"DELETE FROM zbr_web.{table} WHERE attempt_id IN "
                        "(SELECT id FROM zbr_web.azs_quiz_attempts WHERE login=ANY(%s))",
                        (users,),
                    )
                conn.execute("DELETE FROM zbr_web.azs_quiz_attempts WHERE login=ANY(%s)", (users,))
                conn.execute("DELETE FROM zbr_web.sessions WHERE login=ANY(%s)", (users,))
                conn.execute("DELETE FROM zbr_web.profiles WHERE login=ANY(%s)", (users,))
    print("SYNTHETIC_USERS_REMOVED")


if __name__ == "__main__":
    main()
