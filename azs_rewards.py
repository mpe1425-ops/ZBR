"""Verified practice XP ledger. No legacy progress changes."""
from __future__ import annotations


class RewardError(RuntimeError):
    pass


def calculate_xp(correct: int, total: int) -> int:
    if (type(correct) is not int or type(total) is not int
            or not 1 <= total <= 15 or not 0 <= correct <= total):
        raise RewardError("Invalid completed attempt counts")
    return correct * 10 + 5


def award_completed_attempt(conn, attempt_id) -> tuple[int, bool]:
    """Caller must already hold the attempt row lock in the answer transaction."""
    result = conn.execute("""
        SELECT a.completed_at, a.total_questions,
               count(r.ordinal) AS answered,
               count(r.ordinal) FILTER (WHERE r.is_correct) AS correct,
               min(r.ordinal) AS first_ordinal, max(r.ordinal) AS last_ordinal
        FROM zbr_web.azs_quiz_attempts a
        LEFT JOIN zbr_web.azs_answer_attempts r ON r.attempt_id=a.id
        WHERE a.id=%s
        GROUP BY a.id, a.completed_at, a.total_questions
    """, (attempt_id,)).fetchone()
    if (not result or not result["completed_at"]
            or result["answered"] != result["total_questions"]
            or result["first_ordinal"] != 1
            or result["last_ordinal"] != result["total_questions"]):
        raise RewardError("Cannot award an incomplete attempt")
    correct, total = result["correct"], result["total_questions"]
    xp = calculate_xp(correct, total)
    inserted = conn.execute("""
        INSERT INTO zbr_web.azs_xp_awards(attempt_id,correct_count,total_questions,xp,awarded_at)
        VALUES (%s,%s,%s,%s,%s)
        ON CONFLICT(attempt_id) DO NOTHING RETURNING attempt_id
    """, (attempt_id, correct, total, xp, result["completed_at"])).fetchone()
    stored = conn.execute("""
        SELECT correct_count,total_questions,xp,awarded_at
        FROM zbr_web.azs_xp_awards WHERE attempt_id=%s
    """, (attempt_id,)).fetchone()
    if not stored or (
        stored["correct_count"], stored["total_questions"], stored["xp"], stored["awarded_at"]
    ) != (correct, total, xp, result["completed_at"]):
        raise RewardError("Award ledger is inconsistent")
    return xp, bool(inserted)


def attempt_xp(conn, attempt_id, completed: bool) -> int:
    if not completed:
        return 0
    award = conn.execute("""
        SELECT xp FROM zbr_web.azs_xp_awards WHERE attempt_id=%s
    """, (attempt_id,)).fetchone()
    if not award:
        raise RewardError("Completed attempt is missing its award")
    return award["xp"]


def verified_progress(conn, login) -> dict:
    return conn.execute("""
        SELECT COALESCE(SUM(x.xp),0) AS verified_xp,
               count(*) AS completed_attempts,
               COALESCE(SUM(x.total_questions),0) AS answered_questions,
               COALESCE(SUM(x.correct_count),0) AS correct_answers
        FROM zbr_web.azs_xp_awards x
        JOIN zbr_web.azs_quiz_attempts a ON a.id=x.attempt_id
        WHERE a.login=%s
    """, (login,)).fetchone()
