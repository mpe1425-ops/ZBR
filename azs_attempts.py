"""Isolated staging-only practice API with verified XP; no legacy progress writes."""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
import hashlib
import os
import re
import secrets
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, FileResponse

from azs_bank_admin import BankConflict, BankError, require_editor, synchronize, change_difficulty, bank_report
from azs_rewards import RewardError, attempt_xp, award_completed_attempt, verified_progress
from azs_achievements import achievement_progress
from azs_levels import (QUOTAS, TOTAL, MAX_LEVELS, LevelError, normalize_sections,
                        has_quota, availability, select_questions, level_statuses, map_rows)

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
MAX_TEXT = 500


class InvalidAnswer(ValueError):
    pass


def normalized(value: str) -> str:
    value = value.lower().strip().replace("ё", "е")
    return re.sub(r"\s+", " ", re.sub(r"[.!?]+$", "", value))


def text_ok(value):
    return isinstance(value, str) and 0 < len(value) <= MAX_TEXT and bool(value.strip())


def check_answer(kind: str, options: list, answer_key: list, supplied, match_options=None) -> bool:
    """Validate shape first, then compare with the private, versioned key."""
    if kind == "text":
        if not text_ok(supplied):
            raise InvalidAnswer("Expected a text answer")
        return any(normalized(supplied) == normalized(v) for v in answer_key)
    if kind in ("gap", "match"):
        if (not isinstance(supplied, list) or len(supplied) != len(answer_key)
                or not all(text_ok(v) for v in supplied)):
            raise InvalidAnswer("Expected a complete list of text answers")
        if kind == "match":
            if len(set(supplied)) != len(supplied) or set(supplied) != set(match_options or []):
                raise InvalidAnswer("Use every presented right-hand option exactly once")
            return supplied == answer_key
        return all(normalized(a) == normalized(b) for a, b in zip(supplied, answer_key))
    if kind not in ("single", "multi", "odd"):
        raise InvalidAnswer("Unsupported question type")
    if (not isinstance(supplied, list) or not supplied or len(supplied) > len(options)
            or not all(type(v) is int and 0 <= v < len(options) for v in supplied)
            or len(set(supplied)) != len(supplied)):
        raise InvalidAnswer("Expected unique option indexes")
    if kind in ("single", "odd") and len(supplied) != 1:
        raise InvalidAnswer("Choose one option")
    return set(supplied) == set(answer_key)


def shuffled_match_options(key: list) -> list:
    ordered = list(key)
    secrets.SystemRandom().shuffle(ordered)
    return ordered


@app.middleware("http")
async def limits(request: Request, call_next):
    if request.method == "POST":
        size = request.headers.get("content-length", "")
        if (not size.isdigit() or len(size) > 7 or int(size) > (1400000 if request.url.path == "/api/azs/admin/edit" else 32000)
                or "transfer-encoding" in request.headers):
            return JSONResponse({"detail": "Invalid request size"}, status_code=413)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@contextmanager
def db(read_only=False):
    if os.environ.get("AZS_PRACTICE_ENABLED") != "1":
        raise HTTPException(503, "Practice API is disabled")
    dsn = os.environ.get("AZS_DATABASE_URL")
    if not dsn:
        raise HTTPException(503, "Staging database is not configured")
    import psycopg
    from psycopg.rows import dict_row
    with psycopg.connect(dsn, connect_timeout=5, row_factory=dict_row) as conn:
        with conn.transaction():
            if read_only:
                conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            conn.execute("SET LOCAL lock_timeout = '5s'")
            conn.execute("SET LOCAL statement_timeout = '30s'")
            database = conn.execute("SELECT current_database() AS name").fetchone()["name"]
            if database != "azs_staging":
                raise HTTPException(503, "Practice API is staging-only")
            yield conn


def authenticate(conn, request):
    header = request.headers.get("authorization", "")
    match = re.fullmatch(r"Bearer ([A-Za-z0-9_-]{43})", header)
    if not match:
        raise HTTPException(401, "Session required")
    hashed = hashlib.sha256(match[1].encode()).hexdigest()
    row = conn.execute("""
        SELECT s.login FROM zbr_web.sessions s
        JOIN zbr_web.profiles p ON p.login=s.login
        WHERE s.keyhash=%s AND s.expires>EXTRACT(EPOCH FROM CURRENT_TIMESTAMP)
    """, (hashed,)).fetchone()
    if not row:
        raise HTTPException(401, "Session expired")
    return row["login"]


def lock_attempt(conn, login, attempt_id):
    attempt = conn.execute("""
        SELECT a.*, (expires_at<=CURRENT_TIMESTAMP) AS expired
        FROM zbr_web.azs_quiz_attempts a
        WHERE id=%s AND login=%s FOR UPDATE
    """, (attempt_id, login)).fetchone()
    if not attempt:
        raise HTTPException(404, "Attempt not found")
    return attempt


def counts(conn, attempt_id):
    row = conn.execute("""
        SELECT count(*) AS answered, count(*) FILTER (WHERE is_correct) AS correct
        FROM zbr_web.azs_answer_attempts WHERE attempt_id=%s
    """, (attempt_id,)).fetchone()
    return row["answered"], row["correct"]


def attempt_status(attempt):
    return "completed" if attempt["completed_at"] else "expired" if attempt["expired"] else "active"


def public_view(conn, attempt):
    attempt_id = attempt["id"]
    answered, correct = counts(conn, attempt_id)
    status = attempt_status(attempt)
    try:
        earned_xp = attempt_xp(conn, attempt_id, status == "completed")
    except RewardError as exc:
        raise HTTPException(409, str(exc)) from exc
    payload = {
        "attempt_id": str(attempt_id), "status": status, "mode": attempt["mode"],
        "total": attempt["total_questions"], "answered": answered,
        "correct_count": correct, "attempt_xp": earned_xp, "question": None,
    }
    if attempt["mode"] == "level":
        link = conn.execute(
            "SELECT level_number,section_ids FROM zbr_web.azs_level_attempts WHERE attempt_id=%s",
            (attempt_id,),
        ).fetchone()
        payload["level"] = {**link, "required_correct": TOTAL, "passed": status == "completed"}
    if status != "active":
        return payload
    question = conn.execute("""
        SELECT aq.ordinal, aq.question_id, aq.question_version, v.kind,
               v.difficulty, v.question_text, v.options, v.topic, v.image,
               v.pictures, aq.match_options
        FROM zbr_web.azs_attempt_questions aq
        JOIN zbr_web.azs_question_versions v ON
            (v.question_id,v.version)=(aq.question_id,aq.question_version)
        WHERE aq.attempt_id=%s AND aq.ordinal=%s
    """, (attempt_id, answered + 1)).fetchone()
    if not question:
        raise HTTPException(409, "Attempt state is inconsistent")
    conn.execute("""
        UPDATE zbr_web.azs_attempt_questions
        SET presented_at=COALESCE(presented_at,CURRENT_TIMESTAMP)
        WHERE attempt_id=%s AND ordinal=%s
    """, (attempt_id, question["ordinal"]))
    payload["question"] = question
    if attempt["mode"] == "level":
        payload["try_number"] = conn.execute("""
            SELECT COALESCE(MAX(try_number),0)+1 AS next_try FROM zbr_web.azs_level_responses
            WHERE attempt_id=%s AND ordinal=%s
        """, (attempt_id, question["ordinal"])).fetchone()["next_try"]
    return payload


def parse_create(data):
    if set(data) - {"request_id", "count", "section_id"}:
        raise HTTPException(400, "Unexpected fields")
    try:
        request_id = UUID(data["request_id"])
    except (ValueError, KeyError, TypeError, AttributeError):
        raise HTTPException(400, "request_id must be a UUID")
    count = data.get("count", 10)
    section = data.get("section_id")
    if type(count) is not int or not 1 <= count <= 15:
        raise HTTPException(400, "Count must be 1–15")
    if section is not None and (not isinstance(section, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,60}", section)):
        raise HTTPException(400, "Invalid section")
    return request_id, count, section


def matching_request(attempt, count, section):
    if attempt["mode"] != "practice" or attempt["requested_count"] != count or attempt["section_id"] != section:
        raise HTTPException(409, "request_id is already used with different parameters")


def bank_fresh(conn):
    return conn.execute("""
        SELECT EXISTS(
            SELECT 1 FROM zbr_web.zbr_course c CROSS JOIN zbr_web.azs_bank_state b
            WHERE c.id=1 AND b.id=1 AND c.rev=b.source_course_revision
              AND encode(sha256(convert_to(c.content,'UTF8')),'hex')=b.source_sha256
        ) AS fresh
    """).fetchone()["fresh"]


@app.post("/api/azs/attempts")
def create_attempt(request: Request, data: dict):
    from psycopg.types.json import Jsonb
    request_id, count, section = parse_create(data)
    with db() as conn:
        login = authenticate(conn, request)
        existing = conn.execute("""
            SELECT id FROM zbr_web.azs_quiz_attempts WHERE login=%s AND request_id=%s
        """, (login, request_id)).fetchone()
        if existing:
            attempt = lock_attempt(conn, login, existing["id"])
            matching_request(attempt, count, section)
            return public_view(conn, attempt)

        # Prevent source edits/sync between freshness check and selection.
        conn.execute("SELECT id FROM zbr_web.zbr_course WHERE id=1 FOR SHARE").fetchone()
        if not bank_fresh(conn):
            raise HTTPException(409, "Question bank snapshot is stale")
        if section is not None and not conn.execute(
            "SELECT 1 FROM zbr_web.azs_sections WHERE active AND id=%s", (section,)
        ).fetchone():
            raise HTTPException(404, "Section not found")
        selected = conn.execute("""
            SELECT q.id, q.current_version, v.kind,
                   CASE WHEN v.kind='match' THEN k.answer_key ELSE '[]'::jsonb END AS match_key
            FROM zbr_web.azs_questions q
            JOIN zbr_web.azs_question_versions v ON
                (v.question_id,v.version)=(q.id,q.current_version)
            JOIN zbr_web.azs_question_keys k ON
                (k.question_id,k.version)=(q.id,q.current_version)
            WHERE q.active AND (%s::text IS NULL OR EXISTS (
                SELECT 1 FROM zbr_web.azs_question_sections s WHERE s.question_id=q.id AND s.section_id=%s
            ))
            ORDER BY random() LIMIT %s
        """, (section, section, count)).fetchall()
        if not selected:
            raise HTTPException(409, "No available questions")

        attempt_id = uuid4()
        inserted = conn.execute("""
            INSERT INTO zbr_web.azs_quiz_attempts
                (id,login,request_id,mode,section_id,requested_count,total_questions,expires_at)
            VALUES (%s,%s,%s,'practice',%s,%s,%s,CURRENT_TIMESTAMP + interval '24 hours')
            ON CONFLICT(login,request_id) DO NOTHING RETURNING id
        """, (attempt_id, login, request_id, section, count, len(selected))).fetchone()
        if not inserted:
            existing = conn.execute("""
                SELECT id FROM zbr_web.azs_quiz_attempts WHERE login=%s AND request_id=%s
            """, (login, request_id)).fetchone()
            attempt = lock_attempt(conn, login, existing["id"])
            matching_request(attempt, count, section)
            return public_view(conn, attempt)
        for ordinal, question in enumerate(selected, 1):
            match_options = shuffled_match_options(question["match_key"]) if question["kind"] == "match" else []
            conn.execute("""
                INSERT INTO zbr_web.azs_attempt_questions
                    (attempt_id,ordinal,question_id,question_version,match_options)
                VALUES (%s,%s,%s,%s,%s)
            """, (attempt_id, ordinal, question["id"], question["current_version"], Jsonb(match_options)))
        return public_view(conn, lock_attempt(conn, login, attempt_id))


@app.get("/api/azs/levels")
def levels(request: Request):
    with db(read_only=True) as conn:
        login = authenticate(conn, request)
        counts_by_difficulty = availability(conn, [])
        fresh = bank_fresh(conn)
        ready = fresh and has_quota(counts_by_difficulty)
        return {
            "max_levels": MAX_LEVELS, "question_mix": QUOTAS,
            "bank_available": counts_by_difficulty, "bank_fresh": fresh,
            "content_ready": ready, "levels": level_statuses(map_rows(conn, login), ready),
            "can_manage_bank": require_editor(conn,login),
            "can_teach": learning_role(conn,login) in ("admin","teacher"),
        }


def existing_level_view(conn, login, attempt_id, number, sections):
    attempt = lock_attempt(conn, login, attempt_id)
    if attempt["mode"] != "level":
        raise HTTPException(409, "request_id is already used")
    link = conn.execute(
        "SELECT level_number,section_ids FROM zbr_web.azs_level_attempts WHERE attempt_id=%s",
        (attempt_id,),
    ).fetchone()
    if not link or link["level_number"] != number or link["section_ids"] != sections:
        raise HTTPException(409, "A different level or section filter is already recorded; resume the existing attempt")
    return public_view(conn, attempt)


@app.post("/api/azs/levels/{number}/attempts")
def start_level(number: int, request: Request, data: dict):
    from psycopg.types.json import Jsonb
    if not 1 <= number <= MAX_LEVELS or set(data) - {"request_id", "section_ids"}:
        raise HTTPException(400, "Invalid level request")
    try:
        request_id = UUID(data["request_id"])
        sections = normalize_sections(data.get("section_ids"))
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise HTTPException(400, "Invalid request UUID or section filter") from exc
    with db() as conn:
        login = authenticate(conn, request)
        # Serialize starts of mastery levels for the same learner.
        conn.execute("SELECT login FROM zbr_web.profiles WHERE login=%s FOR UPDATE", (login,))
        existing = conn.execute(
            "SELECT id FROM zbr_web.azs_quiz_attempts WHERE login=%s AND request_id=%s",
            (login, request_id),
        ).fetchone()
        if existing:
            return existing_level_view(conn, login, existing["id"], number, sections)
        existing = conn.execute("""
            SELECT attempt_id FROM zbr_web.azs_level_attempts WHERE login=%s AND level_number=%s
        """, (login, number)).fetchone()
        if existing:
            return existing_level_view(conn, login, existing["attempt_id"], number, sections)
        status = next((row for row in level_statuses(map_rows(conn, login), True)
                       if row["level_number"] == number), None)
        if not status:
            raise HTTPException(404, "Level not found")
        if status["status"] != "available":
            raise HTTPException(409, "Level is locked or disabled")
        # Prevent source edits/sync between freshness check and selection.
        conn.execute("SELECT id FROM zbr_web.zbr_course WHERE id=1 FOR SHARE").fetchone()
        if not bank_fresh(conn):
            raise HTTPException(409, "Question bank snapshot is stale")
        if sections:
            known = conn.execute(
                "SELECT id FROM zbr_web.azs_sections WHERE active AND id=ANY(%s::text[])",
                (sections,),
            ).fetchall()
            if len(known) != len(sections):
                raise HTTPException(404, "Unknown section")
        available = availability(conn, sections)
        shortage = {"code": "INSUFFICIENT_QUESTIONS", "required": QUOTAS, "available": available}
        if not has_quota(available):
            raise HTTPException(409, shortage)
        try:
            chosen = select_questions(conn, sections, login)
        except LevelError as exc:
            raise HTTPException(409, shortage) from exc
        attempt_id = uuid4()
        inserted = conn.execute("""
            INSERT INTO zbr_web.azs_quiz_attempts
                (id,login,request_id,mode,section_id,requested_count,total_questions,expires_at)
            VALUES (%s,%s,%s,'level',NULL,15,15,NULL)
            ON CONFLICT(login,request_id) DO NOTHING RETURNING id
        """, (attempt_id, login, request_id)).fetchone()
        if not inserted:
            existing = conn.execute(
                "SELECT id FROM zbr_web.azs_quiz_attempts WHERE login=%s AND request_id=%s",
                (login, request_id),
            ).fetchone()
            return existing_level_view(conn, login, existing["id"], number, sections)
        conn.execute("""
            INSERT INTO zbr_web.azs_level_attempts(attempt_id,login,level_number,section_ids)
            VALUES (%s,%s,%s,%s)
        """, (attempt_id, login, number, Jsonb(sections)))
        for ordinal, question in enumerate(chosen,1):
            match_options = shuffled_match_options(question["match_key"]) if question["kind"] == "match" else []
            conn.execute("""
                INSERT INTO zbr_web.azs_attempt_questions
                    (attempt_id,ordinal,question_id,question_version,match_options)
                VALUES (%s,%s,%s,%s,%s)
            """, (attempt_id, ordinal, question["id"], question["current_version"], Jsonb(match_options)))
        return public_view(conn, lock_attempt(conn, login, attempt_id))


@app.get("/api/azs/attempts/{attempt_id}")
def resume_attempt(attempt_id: UUID, request: Request):
    with db() as conn:
        return public_view(conn, lock_attempt(conn, authenticate(conn, request), attempt_id))


@app.post("/api/azs/attempts/{attempt_id}/answers")
def submit_answer(attempt_id: UUID, request: Request, data: dict):
    from psycopg.types.json import Jsonb
    with db() as conn:
        attempt = lock_attempt(conn, authenticate(conn, request), attempt_id)
        if attempt["mode"] == "level":
            return submit_level_answer(conn, attempt, data)
        if set(data) != {"ordinal", "answer"} or type(data["ordinal"]) is not int or not 1 <= data["ordinal"] <= 15:
            raise HTTPException(400, "Expected ordinal and answer")
        ordinal, supplied = data["ordinal"], data["answer"]
        question = conn.execute("""
            SELECT aq.presented_at, aq.match_options, v.kind, v.options, k.answer_key, k.explanation
            FROM zbr_web.azs_attempt_questions aq
            JOIN zbr_web.azs_question_versions v ON
                (v.question_id,v.version)=(aq.question_id,aq.question_version)
            JOIN zbr_web.azs_question_keys k ON
                (k.question_id,k.version)=(aq.question_id,aq.question_version)
            WHERE aq.attempt_id=%s AND aq.ordinal=%s
        """, (attempt_id, ordinal)).fetchone()
        if not question:
            raise HTTPException(400, "Invalid question ordinal")
        old = conn.execute("""
            SELECT submitted,is_correct,elapsed_ms FROM zbr_web.azs_answer_attempts
            WHERE attempt_id=%s AND ordinal=%s
        """, (attempt_id, ordinal)).fetchone()
        if not old:
            answered, _ = counts(conn, attempt_id)
            if attempt_status(attempt) != "active" or ordinal != answered + 1 or not question["presented_at"]:
                raise HTTPException(409, "Question is not currently answerable")
        try:
            correct = check_answer(question["kind"], question["options"], question["answer_key"], supplied, question["match_options"])
        except InvalidAnswer as exc:
            raise HTTPException(400, str(exc)) from exc

        if old:
            # JSON type-sensitive comparison: bool/int and incompatible shapes are rejected above.
            if supplied != old["submitted"]:
                raise HTTPException(409, "Answer already recorded")
            correct = old["is_correct"]
            elapsed_ms = old["elapsed_ms"]
            replayed = True
        else:
            elapsed_ms = conn.execute("""
                INSERT INTO zbr_web.azs_answer_attempts(attempt_id,ordinal,submitted,is_correct,elapsed_ms)
                VALUES (%s,%s,%s,%s,GREATEST(0,FLOOR(EXTRACT(EPOCH FROM
                      (CURRENT_TIMESTAMP - %s::timestamptz))*1000))::bigint)
                RETURNING elapsed_ms
            """, (attempt_id, ordinal, Jsonb(supplied), correct, question["presented_at"])).fetchone()["elapsed_ms"]
            if ordinal == attempt["total_questions"]:
                conn.execute("""
                    UPDATE zbr_web.azs_quiz_attempts SET completed_at=CURRENT_TIMESTAMP WHERE id=%s
                """, (attempt_id,))
            replayed = False

        answered, total_correct = counts(conn, attempt_id)
        completed = answered == attempt["total_questions"]
        earned_xp, awarded_now = 0, False
        if completed:
            try:
                earned_xp, awarded_now = award_completed_attempt(conn, attempt_id)
            except RewardError as exc:
                raise HTTPException(409, str(exc)) from exc
        return {
            "attempt_id": str(attempt_id), "ordinal": ordinal, "correct": correct,
            "elapsed_ms": elapsed_ms, "answered": answered, "correct_count": total_correct,
            "completed": completed, "replayed": replayed,
            "attempt_xp": earned_xp, "awarded_now": awarded_now,
            "correct_answer": question["answer_key"], "explanation": question["explanation"],
        }


def submit_level_answer(conn, attempt, data):
    from psycopg.types.json import Jsonb
    if (set(data) != {"ordinal", "answer", "submission_id"}
            or type(data["ordinal"]) is not int or not 1 <= data["ordinal"] <= TOTAL):
        raise HTTPException(400, "Expected ordinal, submission_id and answer")
    try:
        submission_id = UUID(data["submission_id"])
    except (ValueError, TypeError, AttributeError) as exc:
        raise HTTPException(400, "submission_id must be a UUID") from exc
    attempt_id, ordinal, supplied = attempt["id"], data["ordinal"], data["answer"]
    old = conn.execute("""
        SELECT ordinal,try_number,submitted,is_correct,elapsed_ms
        FROM zbr_web.azs_level_responses WHERE attempt_id=%s AND submission_id=%s
    """, (attempt_id, submission_id)).fetchone()
    mastered, _ = counts(conn, attempt_id)
    if old and (old["ordinal"] != ordinal or old["submitted"] != supplied):
        raise HTTPException(409, "submission_id is already used")
    if not old and (attempt_status(attempt) != "active" or ordinal != mastered+1):
        raise HTTPException(409, "Question is not currently answerable")
    question = conn.execute("""
        SELECT aq.presented_at, aq.match_options, v.kind, v.options, k.answer_key, k.explanation
        FROM zbr_web.azs_attempt_questions aq
        JOIN zbr_web.azs_question_versions v ON
            (v.question_id,v.version)=(aq.question_id,aq.question_version)
        JOIN zbr_web.azs_question_keys k ON
            (k.question_id,k.version)=(aq.question_id,aq.question_version)
        WHERE aq.attempt_id=%s AND aq.ordinal=%s
    """, (attempt_id, ordinal)).fetchone()
    if not question or not question["presented_at"]:
        raise HTTPException(409, "Question has not been presented")
    try:
        correct = check_answer(question["kind"],question["options"],question["answer_key"],supplied,question["match_options"])
    except InvalidAnswer as exc:
        raise HTTPException(400, str(exc)) from exc

    if old:
        # A retry with the same submission ID changes no history or score.
        correct, try_number, elapsed = old["is_correct"], old["try_number"], old["elapsed_ms"]
    else:
        timing = conn.execute("""
            SELECT COALESCE(MAX(try_number),0)+1 AS next_try,
                   COALESCE(MAX(answered_at),%s::timestamptz) AS started
            FROM zbr_web.azs_level_responses WHERE attempt_id=%s AND ordinal=%s
        """, (question["presented_at"], attempt_id, ordinal)).fetchone()
        try_number = timing["next_try"]
        elapsed = conn.execute("""
            INSERT INTO zbr_web.azs_level_responses
                (attempt_id,ordinal,try_number,submission_id,submitted,is_correct,elapsed_ms)
            VALUES (%s,%s,%s,%s,%s,%s,GREATEST(0,FLOOR(EXTRACT(EPOCH FROM
                  (CURRENT_TIMESTAMP - %s::timestamptz))*1000))::bigint)
            RETURNING elapsed_ms
        """, (attempt_id,ordinal,try_number,submission_id,Jsonb(supplied),correct,timing["started"])).fetchone()["elapsed_ms"]
        if correct:
            conn.execute("""
                INSERT INTO zbr_web.azs_answer_attempts(attempt_id,ordinal,submitted,is_correct,elapsed_ms)
                VALUES (%s,%s,%s,true,GREATEST(0,FLOOR(EXTRACT(EPOCH FROM
                      (CURRENT_TIMESTAMP - %s::timestamptz))*1000))::bigint)
            """, (attempt_id,ordinal,Jsonb(supplied),question["presented_at"]))
            if ordinal == TOTAL:
                conn.execute("UPDATE zbr_web.azs_quiz_attempts SET completed_at=CURRENT_TIMESTAMP WHERE id=%s", (attempt_id,))
    mastered, _ = counts(conn,attempt_id)
    completed = mastered == TOTAL
    earned_xp, awarded_now = 0, False
    if completed:
        try:
            earned_xp, awarded_now = award_completed_attempt(conn,attempt_id)
        except RewardError as exc:
            raise HTTPException(409, str(exc)) from exc
    response = {
        "attempt_id": str(attempt_id), "ordinal": ordinal, "try_number":try_number,
        "correct":correct, "repeat": not correct and not completed and ordinal==mastered+1,
        "elapsed_ms":elapsed, "mastered":mastered, "total":TOTAL,
        "completed":completed, "passed":completed, "replayed":bool(old),
        "attempt_xp":earned_xp,"awarded_now":awarded_now,
    }
    # Wrong submissions do not expose the solution. A new UUID is required
    # to deliberately submit another answer to the same question.
    if correct:
        response["correct_answer"] = question["answer_key"]
        response["explanation"] = question["explanation"]
    return response


@app.get("/api/azs/progress")
def progress(request: Request):
    with db(read_only=True) as conn:
        login = authenticate(conn, request)
        verified = verified_progress(conn, login)
        return {**verified, **achievement_progress(conn, login, verified["completed_attempts"])}


@app.get("/health")
def health():
    with db() as conn:
        conn.execute("SELECT 1 FROM zbr_web.azs_xp_awards LIMIT 1")
    return {"practice_api": True, "environment": "staging"}


# Explicit allowlist: never mount the legacy web tree or its answer keys here.
PREVIEW_FILES = {"manifest.webmanifest":"application/manifest+json","icon.png":"image/png","mentors.png":"image/png","vygotsky.webp":"image/webp", "index.html": "text/html", "style.css": "text/css", "app.js": "application/javascript"}

def preview_file(name: str):
    if os.environ.get("AZS_PREVIEW_ENABLED") != "1" or os.environ.get("AZS_PRACTICE_ENABLED") != "1":
        raise HTTPException(404, "Preview is disabled")
    if name not in PREVIEW_FILES:
        raise HTTPException(404, "Not found")
    return FileResponse(Path(__file__).resolve().parent / "azs_preview" / name,
        media_type=PREVIEW_FILES[name], headers={
            "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self'; manifest-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
            "Referrer-Policy": "no-referrer",
        })

@app.get("/azs-preview/")
def preview_page():
    return preview_file("index.html")

@app.get("/azs-preview/{name}")
def preview_asset(name: str):
    return preview_file(name)


def editor_access(conn,request):
    login=authenticate(conn,request)
    if not require_editor(conn,login):
        raise HTTPException(403,"Editor role required")

@app.get("/api/azs/admin/bank")
def admin_bank(request: Request):
    with db(read_only=True) as conn:
        editor_access(conn,request)
        return bank_report(conn)

@app.post("/api/azs/admin/bank/sync")
def admin_sync(request: Request, data: dict):
    if set(data)!={"revision"}:
        raise HTTPException(400,"Expected revision")
    with db() as conn:
        editor_access(conn,request)
        try:
            return synchronize(conn,data["revision"])
        except BankConflict as exc:
            raise HTTPException(409,str(exc)) from exc
        except BankError as exc:
            raise HTTPException(400,str(exc)) from exc

@app.post("/api/azs/admin/bank/difficulty")
def admin_difficulty(request: Request,data: dict):
    if set(data)!={"revision","question_id","difficulty"}:
        raise HTTPException(400,"Invalid difficulty request")
    with db() as conn:
        editor_access(conn,request)
        try:
            return change_difficulty(conn,data["revision"],data["question_id"],data["difficulty"])
        except BankConflict as exc:
            raise HTTPException(409,str(exc)) from exc
        except BankError as exc:
            raise HTTPException(400,str(exc)) from exc


@app.get("/api/azs/admin/course")
def editor_course(request: Request):
    import json
    with db(read_only=True) as conn:
        editor_access(conn,request)
        source=conn.execute("SELECT rev,content FROM zbr_web.zbr_course WHERE id=1").fetchone()
        return {"revision":source["rev"],"modules":json.loads(source["content"])["modules"]}


@app.post("/api/azs/admin/edit")
def editor_change(request: Request,data: dict):
    from azs_edit import edit
    with db() as conn:
        editor_access(conn,request)
        try:
            return edit(conn,data)
        except BankConflict as exc:
            raise HTTPException(409,str(exc)) from exc
        except (BankError,ValueError,TypeError,KeyError) as exc:
            raise HTTPException(400,str(exc) if isinstance(exc,BankError) else "Проверь поля вопроса") from exc


@app.get("/api/azs/history")
def learner_history(request: Request):
    with db(read_only=True) as conn:
        login=authenticate(conn,request)
        rows=conn.execute("""
            SELECT l.level_number, count(*) FILTER(WHERE r.is_correct) AS mastered,
              count(*) FILTER(WHERE r.is_correct AND r.try_number=1) AS first_try,
              count(*) FILTER(WHERE NOT r.is_correct) AS mistakes, coalesce(x.xp,0) AS xp
            FROM zbr_web.azs_level_attempts l
            LEFT JOIN zbr_web.azs_level_responses r ON r.attempt_id=l.attempt_id
            LEFT JOIN zbr_web.azs_xp_awards x ON x.attempt_id=l.attempt_id
            WHERE l.login=%s GROUP BY l.level_number,x.xp ORDER BY l.level_number DESC
        """,(login,)).fetchall()
        review=conn.execute("""
            SELECT v.question_text,k.explanation,count(*) AS mistakes
            FROM zbr_web.azs_level_responses r
            JOIN zbr_web.azs_level_attempts l ON l.attempt_id=r.attempt_id
            JOIN zbr_web.azs_xp_awards x ON x.attempt_id=l.attempt_id
            JOIN zbr_web.azs_attempt_questions aq ON (aq.attempt_id,aq.ordinal)=(r.attempt_id,r.ordinal)
            JOIN zbr_web.azs_question_versions v ON (v.question_id,v.version)=(aq.question_id,aq.question_version)
            JOIN zbr_web.azs_question_keys k ON (k.question_id,k.version)=(v.question_id,v.version)
            WHERE l.login=%s AND NOT r.is_correct
            GROUP BY v.question_id,v.version,v.question_text,k.explanation
            ORDER BY count(*) DESC,max(r.answered_at) DESC LIMIT 20
        """,(login,)).fetchall()
        return {"levels":rows,"review":review}


# Additional learner and teacher routes reuse the existing staging-only DB guard.
from azs_learning import router as learning_router, role_of as learning_role
app.include_router(learning_router)
