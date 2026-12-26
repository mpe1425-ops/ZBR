"""Sequential, strictly balanced mastery levels for the staging-only API."""
from __future__ import annotations

import re
import secrets

QUOTAS = {1: 10, 2: 3, 3: 2}
TOTAL = sum(QUOTAS.values())
MAX_LEVELS = 1000


class LevelError(ValueError):
    pass


def normalize_sections(value) -> list[str]:
    if value is None:
        return []  # Omitted: all sections.
    if (not isinstance(value, list) or not 1 <= len(value) <= 100
            or not all(isinstance(s, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,60}", s) for s in value)
            or len(set(value)) != len(value)):
        raise LevelError("Choose distinct section IDs or omit the filter")
    return sorted(value)


def has_quota(counts: dict[int, int]) -> bool:
    return all(counts.get(level, 0) >= needed for level, needed in QUOTAS.items())


def finalize_selection(rows: list[dict]) -> list[dict]:
    counts = {difficulty: sum(row["difficulty"] == difficulty for row in rows) for difficulty in QUOTAS}
    if counts != QUOTAS or len(rows) != TOTAL or len({row["id"] for row in rows}) != TOTAL:
        raise LevelError("The question bank cannot supply the exact 10/3/2 mix")
    mixed = list(rows)
    secrets.SystemRandom().shuffle(mixed)
    return mixed


def level_statuses(rows: list[dict], content_ready: bool) -> list[dict]:
    prior_passed, expected = True, 1
    result = []
    for row in rows:
        number = row["level_number"]
        if number != expected:
            prior_passed = False
        passed = bool(row["passed"])
        exists = row["attempt_id"] is not None
        if passed:
            status = "passed"
        elif exists:
            status = "in_progress"
        elif not row["enabled"]:
            status = "disabled"
        elif prior_passed:
            status = "available"
        else:
            status = "locked"
        result.append({
            "level_number": number, "title": row["title"], "status": status,
            "can_start": status == "available" and content_ready,
            "can_resume": status == "in_progress",
            "attempt_id": str(row["attempt_id"]) if exists else None,
            "required_correct": TOTAL,
        })
        prior_passed = prior_passed and passed
        expected = number + 1
    return result


def availability(conn, sections: list[str]) -> dict[int, int]:
    rows = conn.execute("""
        SELECT v.difficulty, count(*) AS quantity
        FROM zbr_web.azs_questions q
        JOIN zbr_web.azs_question_versions v ON
            (v.question_id,v.version)=(q.id,q.current_version)
        JOIN zbr_web.azs_question_keys k ON
            (k.question_id,k.version)=(q.id,q.current_version)
        WHERE q.active AND (cardinality(%s::text[])=0 OR EXISTS (
            SELECT 1 FROM zbr_web.azs_question_sections s
            WHERE s.question_id=q.id AND s.section_id=ANY(%s::text[])
        ))
        GROUP BY v.difficulty
    """, (sections, sections)).fetchall()
    counts = {row["difficulty"]: row["quantity"] for row in rows}
    return {difficulty: counts.get(difficulty, 0) for difficulty in QUOTAS}


def select_questions(conn, sections: list[str], login: str) -> list[dict]:
    picked = []
    for difficulty, needed in QUOTAS.items():
        picked.extend(conn.execute("""
            SELECT q.id, q.current_version, v.kind, v.difficulty,
                   CASE WHEN v.kind='match' THEN k.answer_key ELSE '[]'::jsonb END AS match_key
            FROM zbr_web.azs_questions q
            JOIN zbr_web.azs_question_versions v ON
                (v.question_id,v.version)=(q.id,q.current_version)
            JOIN zbr_web.azs_question_keys k ON
                (k.question_id,k.version)=(q.id,q.current_version)
            LEFT JOIN LATERAL (
                SELECT bool_or(NOT r.is_correct) AS missed, max(r.answered_at) AS last_seen
                FROM zbr_web.azs_attempt_questions aq
                JOIN zbr_web.azs_level_attempts l ON l.attempt_id=aq.attempt_id
                JOIN zbr_web.azs_level_responses r ON (r.attempt_id,r.ordinal)=(aq.attempt_id,aq.ordinal)
                WHERE l.login=%s AND (aq.question_id,aq.question_version)=(q.id,q.current_version)
                GROUP BY l.level_number ORDER BY l.level_number DESC LIMIT 1
            ) history ON true
            WHERE q.active AND v.difficulty=%s AND (cardinality(%s::text[])=0 OR EXISTS (
                SELECT 1 FROM zbr_web.azs_question_sections s
                WHERE s.question_id=q.id AND s.section_id=ANY(%s::text[])
            ))
            ORDER BY CASE WHEN history.missed THEN 0 WHEN history.last_seen IS NULL THEN 1 ELSE 2 END,
                     history.last_seen ASC NULLS FIRST, random() LIMIT %s
        """, (login, difficulty, sections, sections, needed)).fetchall())
    mixed = finalize_selection(picked)
    # A gentle ramp for beginners, interleaved questions for experienced learners.
    previous = conn.execute("""SELECT count(*) AS n FROM zbr_web.azs_level_attempts l
        JOIN zbr_web.azs_xp_awards x ON x.attempt_id=l.attempt_id WHERE l.login=%s""",(login,)).fetchone()
    if previous["n"] < 3:
        mixed.sort(key=lambda q:q["difficulty"])
    return mixed


def map_rows(conn, login):
    return conn.execute("""
        SELECT l.level_number,l.title,l.enabled,la.attempt_id,
            COALESCE(x.total_questions=15 AND x.correct_count=15,false) AS passed
        FROM zbr_web.azs_levels l
        LEFT JOIN zbr_web.azs_level_attempts la ON la.level_number=l.level_number AND la.login=%s
        LEFT JOIN zbr_web.azs_xp_awards x ON x.attempt_id=la.attempt_id
        ORDER BY l.level_number
    """, (login,)).fetchall()
