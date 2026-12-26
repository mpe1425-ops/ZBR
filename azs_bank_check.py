"""Read-only comparison of the normalized shadow bank with its legacy source."""
from __future__ import annotations

import hashlib
import json
import os
import sys
from collections import Counter


class BankError(RuntimeError):
    pass


TABLES = {
    "azs_sections": (
        "id, title, description, symbol, theme, sort_order, legacy_metadata",
        1,
    ),
    "azs_questions": ("id, primary_section_id, sort_order, current_version", 1),
    "azs_question_versions": (
        "question_id, version, kind, difficulty, question_text, options, topic, image, pictures, source_course_revision",
        2,
    ),
    "azs_question_keys": ("question_id, version, answer_key, explanation, legacy_snapshot", 2),
    "azs_question_sections": ("question_id, section_id, sort_order", 2),
}


def project_course(course: dict, revision: int) -> dict[str, list[tuple]]:
    """Independently project the old course to expected normalized rows."""
    rows: dict[str, list[tuple]] = {name: [] for name in TABLES}
    modules = course["modules"]
    if not isinstance(modules, list):
        raise BankError("Invalid modules")
    section_ids = {m["id"] for m in modules}
    if len(section_ids) != len(modules):
        raise BankError("Duplicate section IDs")
    question_ids = set()
    for section_order, module in enumerate(modules):
        section_id = module["id"]
        rows["azs_sections"].append((
            section_id, module["title"], module["description"], module["symbol"],
            module["theme"], section_order, {k: v for k, v in module.items() if k != "questions"}
        ))
        for question_order, q in enumerate(module["questions"]):
            qid = q["id"]
            if qid in question_ids:
                raise BankError("Duplicate question IDs")
            question_ids.add(qid)
            extras = q.get("also", [])
            if (not isinstance(extras, list) or len(set(extras)) != len(extras)
                    or section_id in extras or not set(extras) <= section_ids):
                raise BankError("Invalid additional sections")
            kind = q["type"]
            level = q.get("level", 1)
            if kind not in ("single", "multi", "text", "odd", "gap", "match"):
                raise BankError("Invalid question type")
            if type(level) is not int or level not in (1, 2, 3):
                raise BankError("Invalid question difficulty")
            rows["azs_questions"].append((qid, section_id, question_order, 1))
            rows["azs_question_versions"].append((
                qid, 1, kind, level, q["question"], q["options"], q.get("topic", ""),
                q.get("image", ""), q.get("pictures", []), revision
            ))
            rows["azs_question_keys"].append((qid, 1, q["answer"], q["explanation"], q))
            rows["azs_question_sections"].append((qid, section_id, 0))
            rows["azs_question_sections"].extend(
                (qid, sid, order) for order, sid in enumerate(extras, 1)
            )
    if not question_ids:
        raise BankError("Question bank is empty")
    return rows


def compare_rows(expected: dict[str, list[tuple]], actual: dict[str, list[tuple]]) -> None:
    for table, (_, key_size) in TABLES.items():
        key = lambda row: row[:key_size]
        if sorted(expected[table], key=key) != sorted(actual[table], key=key):
            # Do not print question texts, answers or any row payload.
            raise BankError(f"Mismatch in {table} (expected {len(expected[table])}, actual {len(actual[table])})")


def require_source(revision: int, content: str, state: tuple | None) -> None:
    checksum = hashlib.sha256(content.encode("utf-8")).hexdigest()
    if state != (revision, checksum):
        raise BankError("Normalized snapshot is stale or missing; legacy course must remain authoritative")


def active_rows(conn, revision):
    """Project only active current versions; preserve all historical records."""
    actual = {
        "azs_sections": conn.execute("SELECT id,title,description,symbol,theme,sort_order,legacy_metadata FROM zbr_web.azs_sections WHERE active").fetchall(),
        "azs_questions": conn.execute("SELECT id,primary_section_id,sort_order,current_version FROM zbr_web.azs_questions WHERE active").fetchall(),
        "azs_question_versions": conn.execute("""
            SELECT v.question_id,v.version,v.kind,v.difficulty,v.question_text,v.options,v.topic,v.image,v.pictures,v.source_course_revision,v.source_primary_section_id
            FROM zbr_web.azs_question_versions v JOIN zbr_web.azs_questions q
            ON (q.id,q.current_version)=(v.question_id,v.version) WHERE q.active
        """).fetchall(),
        "azs_question_keys": conn.execute("""
            SELECT k.question_id,k.version,k.answer_key,k.explanation,k.legacy_snapshot
            FROM zbr_web.azs_question_keys k JOIN zbr_web.azs_questions q
            ON (q.id,q.current_version)=(k.question_id,k.version) WHERE q.active
        """).fetchall(),
        "azs_question_sections": conn.execute("""
            SELECT s.question_id,s.section_id,s.sort_order FROM zbr_web.azs_question_sections s
            JOIN zbr_web.azs_questions q ON q.id=s.question_id WHERE q.active
        """).fetchall(),
    }
    current = {row[0]: (row[1],row[3]) for row in actual["azs_questions"]}
    for row in actual["azs_question_versions"]:
        primary,version = current[row[0]]
        if row[1]!=version or not 0<=row[9]<=revision or row[10]!=primary:
            raise BankError("Current version metadata mismatch")
    for row in actual["azs_question_keys"]:
        if row[1]!=current[row[0]][1]:
            raise BankError("Current key version mismatch")
    # Compare canonical content/ordering, not historical revision numbers.
    actual["azs_questions"] = [(*r[:3],1) for r in actual["azs_questions"]]
    actual["azs_question_versions"] = [(r[0],1,*r[2:9],revision) for r in actual["azs_question_versions"]]
    actual["azs_question_keys"] = [(r[0],1,*r[2:]) for r in actual["azs_question_keys"]]
    return actual


def verify(dsn: str) -> tuple[int, dict[str, int], dict[int, int]]:
    import psycopg

    with psycopg.connect(dsn, connect_timeout=5) as conn:
        with conn.transaction():
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            conn.execute("SET LOCAL statement_timeout = '60s'")
            row = conn.execute("SELECT rev, content FROM zbr_web.zbr_course WHERE id = 1").fetchone()
            if not row:
                raise BankError("Missing source course")
            revision, content = row
            state = conn.execute(
                "SELECT source_course_revision, source_sha256 FROM zbr_web.azs_bank_state WHERE id = 1"
            ).fetchone()
            require_source(revision, content, state)
            expected = project_course(json.loads(content), revision)
            # Table/column names are fixed constants, not user input.
            versioned = conn.execute("SELECT EXISTS(SELECT 1 FROM information_schema.columns WHERE table_schema='zbr_web' AND table_name='azs_questions' AND column_name='active')").fetchone()[0]
            actual = active_rows(conn,revision) if versioned else {
                table: conn.execute(f"SELECT {columns} FROM zbr_web.{table}").fetchall()
                for table, (columns, _) in TABLES.items()
            }
            compare_rows(expected, actual)
            levels = Counter(row[3] for row in expected["azs_question_versions"])
    return revision, {table: len(rows) for table, rows in expected.items()}, dict(levels)


def main() -> int:
    dsn = os.environ.get("AZS_DATABASE_URL")
    if not dsn:
        print("Set AZS_DATABASE_URL (do not put passwords in arguments)", file=sys.stderr)
        return 2
    try:
        revision, counts, levels = verify(dsn)
    except BankError as exc:
        print(f"BANK_CHECK_FAILED: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"BANK_CHECK_FAILED: {type(exc).__name__}", file=sys.stderr)
        return 1

    print(f"Source revision: {revision}")
    for table, total in counts.items():
        print(f"{table}: {total}")
    for level, total in sorted(levels.items()):
        print(f"Difficulty {level}: {total}")
    print("BANK_MATCH_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
