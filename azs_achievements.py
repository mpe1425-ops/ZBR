"""Derived individual achievements from verified, completed practice history."""
from __future__ import annotations

from datetime import date, timedelta
from collections.abc import Iterable

MEDAL_THRESHOLDS = {
    "lessons": (1, 10, 25, 50, 100),
    "correct_streak": (5, 10, 25, 50, 100),
    "day_streak": (3, 7, 14, 30, 100),
}
STREAK_TIMEZONE = "UTC"


def day_streaks(days: Iterable[date], today: date) -> dict:
    """Count distinct days; keep the run through yesterday until today ends."""
    ordered = sorted({day for day in days if day <= today})
    previous = None
    run = best = 0
    for day in ordered:
        run = run + 1 if previous is not None and day - previous == timedelta(days=1) else 1
        best = max(best, run)
        previous = day
    active_today = bool(ordered and ordered[-1] == today)
    current = run if previous in (today, today - timedelta(days=1)) else 0
    return {
        "current_day_streak": current,
        "best_day_streak": best,
        "active_days": len(ordered),
        "active_today": active_today,
    }


def medal_progress(completed: int, best_correct: int, best_days: int) -> dict:
    values = {"lessons": completed, "correct_streak": best_correct, "day_streak": best_days}
    items = [
        {"id": f"{category}_{threshold}", "category": category, "threshold": threshold,
         "progress": min(values[category], threshold), "earned": values[category] >= threshold}
        for category, thresholds in MEDAL_THRESHOLDS.items() for threshold in thresholds
    ]
    return {"earned_count": sum(item["earned"] for item in items), "total": len(items), "items": items}


def achievement_progress(conn, login, completed_attempts: int) -> dict:
    """Read from the same repeatable-read transaction as the XP balance."""
    # Completion order and ordinal provide a deterministic order across attempts.
    # An uncompleted or unawarded attempt cannot enter this history.
    streak = conn.execute("""
        WITH responses AS (
            SELECT a.completed_at,a.id,r.ordinal,1 AS try_number,r.is_correct
            FROM zbr_web.azs_answer_attempts r
            JOIN zbr_web.azs_quiz_attempts a ON a.id=r.attempt_id
            JOIN zbr_web.azs_xp_awards x ON x.attempt_id=a.id
            WHERE a.login=%s AND a.mode='practice' AND a.completed_at IS NOT NULL
            UNION ALL
            SELECT a.completed_at,a.id,r.ordinal,r.try_number,r.is_correct
            FROM zbr_web.azs_level_responses r
            JOIN zbr_web.azs_quiz_attempts a ON a.id=r.attempt_id
            JOIN zbr_web.azs_xp_awards x ON x.attempt_id=a.id
            WHERE a.login=%s AND a.mode='level' AND a.completed_at IS NOT NULL
        ),
        runs AS (
            SELECT is_correct,
                   sum(CASE WHEN is_correct THEN 0 ELSE 1 END) OVER (
                       ORDER BY completed_at,id,ordinal,try_number
                       ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
                   ) AS run_id
            FROM responses
        ),
        grouped AS (
            SELECT run_id, count(*) FILTER (WHERE is_correct) AS streak
            FROM runs GROUP BY run_id
        )
        SELECT COALESCE((SELECT streak FROM grouped ORDER BY run_id DESC LIMIT 1),0)
                   AS current_correct_streak,
               COALESCE(MAX(streak),0) AS best_correct_streak,
               (SELECT count(*) FROM responses) AS total_submissions,
               (SELECT count(*) FROM responses WHERE is_correct) AS correct_submissions,
               (SELECT count(*) FROM responses WHERE is_correct AND try_number=1)
                   AS first_try_correct_questions
        FROM grouped
    """, (login,login)).fetchone()

    today = conn.execute(
        "SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today"
    ).fetchone()["today"]
    days = conn.execute("""
        SELECT (x.awarded_at AT TIME ZONE 'UTC')::date AS day, count(*) AS lessons
        FROM zbr_web.azs_xp_awards x
        JOIN zbr_web.azs_quiz_attempts a ON a.id=x.attempt_id
        WHERE a.login=%s AND a.completed_at IS NOT NULL
        GROUP BY 1 ORDER BY 1
    """, (login,)).fetchall()
    daily = day_streaks((row["day"] for row in days), today)
    completed_today = next((row["lessons"] for row in days if row["day"] == today), 0)
    return {
        **streak,
        **daily,
        "streak_timezone": STREAK_TIMEZONE,
        "completed_today": completed_today,
        "medals": medal_progress(completed_attempts, streak["best_correct_streak"], daily["best_day_streak"]),
    }
