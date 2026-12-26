"""Versioned synchronization of the legacy course; staging transactions only."""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter

from azs_bank_check import BankError, project_course

ID = re.compile(r"[A-Za-z0-9_-]{1,60}\Z")
IMAGE = re.compile(r"(?:/api/images/[a-f0-9]{64})?\Z")
QUOTAS = {1: 10, 2: 3, 3: 2}


class BankConflict(BankError):
    pass


def require_staging(conn):
    if conn.execute("SELECT current_database() AS name").fetchone()["name"] != "azs_staging":
        raise BankError("Bank administration is staging-only")


def require_editor(conn, login):
    row = conn.execute("SELECT role FROM zbr_web.zbr_roles WHERE login=%s", (login,)).fetchone()
    return bool(row and row["role"] in ("editor", "admin"))


def _text(value, limit, empty=False):
    return (isinstance(value, str) and len(value)<=limit and "\0" not in value
            and (empty or bool(value.strip())))


def _valid_id(value):
    return isinstance(value,str) and ID.fullmatch(value) and value not in ("constructor","prototype","__proto__")


def validate_course(course, revision):
    """Validate complete source before changing any rows; preserve unknown metadata."""
    try:
        if type(revision) is not int or revision < 0 or not isinstance(course,dict):
            raise BankError("Invalid source revision")
        rows = project_course(course,revision)
        seen=set()
        for module in course["modules"]:
            mid=module["id"]
            if not _valid_id(mid) or mid in seen or not isinstance(module["questions"],list):
                raise BankError("Invalid section")
            seen.add(mid)
            if not all(_text(module[k],n,empty) for k,n,empty in (("title",100,False),("description",300,True),("symbol",8,False),("theme",100,False))):
                raise BankError("Invalid section fields")
        for module in course["modules"]:
            for q in module["questions"]:
                if not _valid_id(q["id"]) or q["id"] in seen:
                    raise BankError("Invalid question ID")
                seen.add(q["id"])
                if not (_text(q["question"],3000) and _text(q["explanation"],4000,True) and _text(q.get("topic",""),100,True)):
                    raise BankError("Invalid question text")
                a,o,t=q["answer"],q["options"],q["type"]
                pics=q.get("pictures",[])
                if not isinstance(a,list) or not a or not isinstance(o,list) or not isinstance(pics,list) or len(pics)>len(o):
                    raise BankError("Invalid question answers or pictures")
                if not all(isinstance(v,str) and IMAGE.fullmatch(v) for v in [q.get("image","")]+pics):
                    raise BankError("Invalid image reference")
                if t=="match":
                    if not (2<=len(o)<=10 and len(o)==len(a) and not pics and all(_text(v,300) for v in o+a)
                            and len({v.strip().casefold() for v in o})==len(o) and len({v.strip().casefold() for v in a})==len(a)):
                        raise BankError("Invalid matching pairs")
                elif t in ("text","gap"):
                    if o or not all(_text(v,500) for v in a) or (t=="gap" and not (1<=len(a)<=10 and q["question"].count("___")==len(a))):
                        raise BankError("Invalid text or gap answer")
                elif not (2<=len(o)<=10 and all(_text(v,600) for v in o) and all(type(v) is int and 0<=v<len(o) for v in a)
                          and len(set(a))==len(a) and (len(a)==1 if t in ("single","odd") else len(a)>=2)):
                    raise BankError("Invalid option answer")
        return rows
    except (KeyError,TypeError,AttributeError,ValueError) as exc:
        raise BankError("Malformed course") from exc


def _sha(content):
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def lock_source(conn, expected_revision):
    require_staging(conn)
    if type(expected_revision) is not int or expected_revision<0:
        raise BankError("Expected a source revision")
    source=conn.execute("SELECT rev,content FROM zbr_web.zbr_course WHERE id=1 FOR UPDATE").fetchone()
    if not source or source["rev"]!=expected_revision:
        raise BankConflict("Source revision changed")
    return source


def state_row(conn):
    state=conn.execute("SELECT source_course_revision,source_sha256 FROM zbr_web.azs_bank_state WHERE id=1").fetchone()
    if not state:
        raise BankError("Missing bank state")
    return state


def same_source(source,state):
    return source["rev"]==state["source_course_revision"] and _sha(source["content"])==state["source_sha256"]


def version_changed(previous, raw, primary):
    return previous is None or previous["legacy_snapshot"]!=raw or previous["source_primary_section_id"]!=primary


def sync_locked(conn, source):
    """Caller holds the course row FOR UPDATE. All writes are in its transaction."""
    from psycopg.types.json import Jsonb
    state=state_row(conn)
    revision,content=source["rev"],source["content"]
    if same_source(source,state):
        return {"revision":revision,"new_versions":0,"changed":False}
    if revision<=state["source_course_revision"]:
        raise BankConflict("Source revision is not newer than the bank")
    try:
        course=json.loads(content)
    except (ValueError,TypeError) as exc:
        raise BankError("Invalid source JSON") from exc
    rows=validate_course(course,revision)
    # Partial unique indices allow atomic reorder, moves and archive/restore.
    conn.execute("UPDATE zbr_web.azs_questions SET active=false WHERE active")
    conn.execute("UPDATE zbr_web.azs_sections SET active=false WHERE active")
    for sid,title,description,symbol,theme,order,metadata in rows["azs_sections"]:
        conn.execute("""
            INSERT INTO zbr_web.azs_sections(id,title,description,symbol,theme,sort_order,legacy_metadata,active)
            VALUES (%s,%s,%s,%s,%s,%s,%s,true)
            ON CONFLICT(id) DO UPDATE SET title=EXCLUDED.title,description=EXCLUDED.description,
              symbol=EXCLUDED.symbol,theme=EXCLUDED.theme,sort_order=EXCLUDED.sort_order,
              legacy_metadata=EXCLUDED.legacy_metadata,active=true
        """,(sid,title,description,symbol,theme,order,Jsonb(metadata)))
    keys={r[0]:r for r in rows["azs_question_keys"]}
    versions={r[0]:r for r in rows["azs_question_versions"]}
    memberships={}
    for qid,sid,order in rows["azs_question_sections"]:
        memberships.setdefault(qid,[]).append((sid,order))
    appended=0
    for qid,primary,order,_ in rows["azs_questions"]:
        previous=conn.execute("""
            SELECT q.current_version,k.legacy_snapshot,v.source_primary_section_id
            FROM zbr_web.azs_questions q
            JOIN zbr_web.azs_question_keys k ON (k.question_id,k.version)=(q.id,q.current_version)
            JOIN zbr_web.azs_question_versions v ON (v.question_id,v.version)=(q.id,q.current_version)
            WHERE q.id=%s
        """,(qid,)).fetchone()
        _,_,answer,explanation,raw=keys[qid]
        changed=version_changed(previous,raw,primary)
        version=1 if previous is None else previous["current_version"]+int(changed)
        conn.execute("""
            INSERT INTO zbr_web.azs_questions(id,primary_section_id,sort_order,current_version,active)
            VALUES (%s,%s,%s,%s,true)
            ON CONFLICT(id) DO UPDATE SET primary_section_id=EXCLUDED.primary_section_id,
              sort_order=EXCLUDED.sort_order,current_version=EXCLUDED.current_version,active=true
        """,(qid,primary,order,version))
        if changed:
            _,_,kind,difficulty,question,options,topic,image,pictures,_=versions[qid]
            conn.execute("""
                INSERT INTO zbr_web.azs_question_versions(question_id,version,kind,difficulty,question_text,options,topic,image,pictures,source_course_revision,source_primary_section_id)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """,(qid,version,kind,difficulty,question,Jsonb(options),topic,image,Jsonb(pictures),revision,primary))
            conn.execute("""
                INSERT INTO zbr_web.azs_question_keys(question_id,version,answer_key,explanation,legacy_snapshot)
                VALUES (%s,%s,%s,%s,%s)
            """,(qid,version,Jsonb(answer),explanation,Jsonb(raw)))
            appended+=1
        conn.execute("DELETE FROM zbr_web.azs_question_sections WHERE question_id=%s",(qid,))
        for sid,pos in memberships[qid]:
            conn.execute("INSERT INTO zbr_web.azs_question_sections(question_id,section_id,sort_order) VALUES (%s,%s,%s)",(qid,sid,pos))
    conn.execute("UPDATE zbr_web.azs_bank_state SET source_course_revision=%s,source_sha256=%s,imported_at=CURRENT_TIMESTAMP WHERE id=1",(revision,_sha(content)))
    return {"revision":revision,"new_versions":appended,"changed":True}


def synchronize(conn, expected_revision):
    return sync_locked(conn,lock_source(conn,expected_revision))


def change_difficulty(conn, expected_revision, qid, difficulty):
    if not _valid_id(qid) or type(difficulty) is not int or difficulty not in QUOTAS:
        raise BankError("Invalid difficulty or question ID")
    source=lock_source(conn,expected_revision)
    if not same_source(source,state_row(conn)):
        raise BankConflict("Synchronize the source first")
    course=json.loads(source["content"])
    validate_course(course,source["rev"])
    question=next((q for m in course["modules"] for q in m["questions"] if q["id"]==qid),None)
    if question is None:
        raise BankError("Question not found")
    if question.get("level",1)==difficulty:
        return {"revision":expected_revision,"new_versions":0,"changed":False}
    question["level"]=difficulty
    content=json.dumps(course,ensure_ascii=False)
    if len(content.encode("utf-8"))>=1450000:
        raise BankError("Source is too large")
    source=conn.execute("UPDATE zbr_web.zbr_course SET rev=rev+1,content=%s WHERE id=1 AND rev=%s RETURNING rev,content",(content,expected_revision)).fetchone()
    if not source:
        raise BankConflict("Source revision changed")
    return sync_locked(conn,source)


def bank_report(conn):
    require_staging(conn)
    source=conn.execute("SELECT rev,content FROM zbr_web.zbr_course WHERE id=1").fetchone()
    state=state_row(conn)
    fresh=same_source(source,state)
    questions=conn.execute("""
        SELECT q.id,q.current_version,q.primary_section_id,s.title AS section,
          v.question_text,v.kind,v.difficulty
        FROM zbr_web.azs_questions q
        JOIN zbr_web.azs_sections s ON s.id=q.primary_section_id AND s.active
        JOIN zbr_web.azs_question_versions v ON (v.question_id,v.version)=(q.id,q.current_version)
        WHERE q.active ORDER BY s.sort_order,q.sort_order
    """).fetchall()
    counts=Counter(q["difficulty"] for q in questions)
    return {"revision":source["rev"],"bank_revision":state["source_course_revision"],"fresh":fresh,
            "counts":{k:counts[k] for k in QUOTAS},"required":QUOTAS,
            "deficit":{k:max(0,n-counts[k]) for k,n in QUOTAS.items()},
            "content_ready":fresh and all(counts[k]>=n for k,n in QUOTAS.items()),"questions":questions}
