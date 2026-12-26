"""Authenticated staging-only learner dashboard, review and group administration."""
from __future__ import annotations

from contextlib import contextmanager
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request

from azs_rewards import verified_progress
from azs_achievements import achievement_progress

router = APIRouter(prefix="/api/azs")
ROLES = ("student", "teacher", "editor", "admin")
ASSIGNABLE_ROLES = ("student", "teacher", "editor")


def role_of(conn, login):
    row = conn.execute("SELECT role FROM zbr_web.zbr_roles WHERE login=%s", (login,)).fetchone()
    return row["role"] if row and row["role"] in ROLES else "student"


def require_role(role, allowed):
    if role not in allowed:
        raise HTTPException(403, "Недостаточно прав")


@contextmanager
def access(request, *, write=False, allowed=None):
    # Use the same session authentication and explicit staging guard as practice.
    from azs_attempts import db, authenticate
    with db(read_only=not write) as conn:
        login = authenticate(conn, request)
        role = role_of(conn, login)
        if allowed is not None:
            require_role(role, allowed)
        yield conn, login, role


def exact(data, required):
    if set(data) != set(required):
        raise HTTPException(400, "Проверь поля запроса")


def clean_text(value, max_length):
    if not isinstance(value, str) or not value.strip() or len(value) > max_length or any(ord(c)<32 for c in value):
        raise HTTPException(400, "Некорректное текстовое поле")
    return value.strip()


def uuid_value(value):
    try:
        if not isinstance(value, str):
            raise ValueError
        return UUID(value)
    except (ValueError, TypeError, AttributeError) as exc:
        raise HTTPException(400, "Некорректный идентификатор") from exc


def profile_lock(conn, login):
    if not conn.execute("SELECT login FROM zbr_web.profiles WHERE login=%s FOR UPDATE", (login,)).fetchone():
        raise HTTPException(404, "Пользователь не найден")


def accuracy(first_correct, first_total):
    return round(100 * first_correct / first_total, 1) if first_total else None


def with_accuracy(row):
    return {**row, "first_accuracy": accuracy(row["first_correct"], row["first_total"])}


def dashboard(conn, login, role):
    verified = verified_progress(conn, login)
    achievements = achievement_progress(conn, login, verified["completed_attempts"])
    stats = conn.execute("""
        SELECT count(*) FILTER(WHERE try_number=1) AS first_total,
               count(*) FILTER(WHERE try_number=1 AND is_correct) AS first_correct,
               count(*) FILTER(WHERE NOT is_correct) AS mistakes,
               count(*) AS submissions
        FROM zbr_web.azs_learning_events WHERE login=%s
    """, (login,)).fetchone()
    levels = conn.execute("""
        SELECT count(*) FILTER(WHERE x.correct_count=15 AND x.total_questions=15) AS passed,
               count(*) FILTER(WHERE a.completed_at IS NULL) AS in_progress
        FROM zbr_web.azs_level_attempts l
        JOIN zbr_web.azs_quiz_attempts a ON a.id=l.attempt_id
        LEFT JOIN zbr_web.azs_xp_awards x ON x.attempt_id=a.id WHERE l.login=%s
    """, (login,)).fetchone()
    daily = conn.execute("""
        WITH days AS (
            SELECT ((CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date-i) AS day
            FROM generate_series(0,13) AS s(i)
        ), answers AS (
            SELECT (answered_at AT TIME ZONE 'UTC')::date AS day,
                   count(*) FILTER(WHERE try_number=1) AS first_total,
                   count(*) FILTER(WHERE try_number=1 AND is_correct) AS first_correct,
                   count(*) FILTER(WHERE NOT is_correct) AS mistakes
            FROM zbr_web.azs_learning_events WHERE login=%s
              AND answered_at >= (((CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date-13)::timestamp AT TIME ZONE 'UTC')
            GROUP BY 1
        ), awards AS (
            SELECT (x.awarded_at AT TIME ZONE 'UTC')::date AS day,sum(x.xp) AS xp,count(*) AS completed
            FROM zbr_web.azs_xp_awards x JOIN zbr_web.azs_quiz_attempts a ON a.id=x.attempt_id
            WHERE a.login=%s AND x.awarded_at >= (((CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date-13)::timestamp AT TIME ZONE 'UTC')
            GROUP BY 1
        )
        SELECT d.day,coalesce(r.first_total,0) AS first_total,coalesce(r.first_correct,0) AS first_correct,
               coalesce(r.mistakes,0) AS mistakes,coalesce(w.xp,0) AS xp,coalesce(w.completed,0) AS completed
        FROM days d LEFT JOIN answers r USING(day) LEFT JOIN awards w USING(day) ORDER BY d.day
    """, (login, login)).fetchall()
    # Group by pinned section ID, even when a question has since been edited or moved.
    sections = conn.execute("""
        SELECT s.id,s.title,count(*) FILTER(WHERE e.try_number=1) AS first_total,
               count(*) FILTER(WHERE e.try_number=1 AND e.is_correct) AS first_correct,
               count(*) FILTER(WHERE NOT e.is_correct) AS mistakes
        FROM zbr_web.azs_learning_events e
        JOIN zbr_web.azs_question_versions v ON (v.question_id,v.version)=(e.question_id,e.question_version)
        JOIN zbr_web.azs_sections s ON s.id=v.source_primary_section_id
        WHERE e.login=%s GROUP BY s.id,s.title ORDER BY mistakes DESC,s.title,s.id LIMIT 100
    """, (login,)).fetchall()
    due = conn.execute("SELECT count(*) AS n FROM zbr_web.azs_review_due WHERE login=%s",(login,)).fetchone()["n"]
    groups = conn.execute("""
        SELECT g.id,g.title FROM zbr_web.azs_group_members m JOIN zbr_web.azs_learning_groups g ON g.id=m.group_id
        WHERE m.login=%s AND g.active ORDER BY g.title,g.id LIMIT 100
    """, (login,)).fetchall()
    return {"login":login,"role":role,"verified":verified,"achievements":achievements,
            "stats":with_accuracy(stats),"levels":levels,"daily":[with_accuracy(r) for r in daily],
            "sections":[with_accuracy(r) for r in sections],"review_due":due,"groups":groups,"timezone":"UTC"}


@router.get("/me")
def my_dashboard(request: Request):
    with access(request) as (conn,login,role):
        return dashboard(conn,login,role)


def review_queue(conn, login):
    count = conn.execute("SELECT count(*) AS n FROM zbr_web.azs_review_due WHERE login=%s",(login,)).fetchone()["n"]
    items = conn.execute("""
        SELECT d.question_id,d.question_version,d.mistakes,d.last_mistake,v.question_text,v.difficulty
        FROM zbr_web.azs_review_due d JOIN zbr_web.azs_question_versions v
          ON (v.question_id,v.version)=(d.question_id,d.question_version)
        WHERE d.login=%s ORDER BY d.mistakes DESC,d.last_mistake DESC,d.question_id,d.question_version LIMIT 50
    """,(login,)).fetchall()
    return {"total":count,"items":items}


def review_row(conn, login, question_id, version):
    row = conn.execute("""
        SELECT v.question_id,v.version AS question_version,v.kind,v.options,v.question_text,
               v.difficulty,k.answer_key,k.explanation
        FROM zbr_web.azs_review_due d JOIN zbr_web.azs_question_versions v
          ON (v.question_id,v.version)=(d.question_id,d.question_version)
        JOIN zbr_web.azs_question_keys k ON (k.question_id,k.version)=(v.question_id,v.version)
        WHERE d.login=%s AND d.question_id=%s AND d.question_version=%s
    """,(login,question_id,version)).fetchone()
    if not row:
        raise HTTPException(404,"Вопрос не найден среди твоих ошибок")
    return row


def public_review(row):
    from azs_attempts import shuffled_match_options
    return {**{k: row[k] for k in ("question_id","question_version","kind","options","question_text","difficulty")},
            "match_options":shuffled_match_options(row["answer_key"]) if row["kind"]=="match" else []}


def submit_review(conn, login, question_id, version, data):
    from psycopg.types.json import Jsonb
    from azs_attempts import check_answer, InvalidAnswer
    exact(data,("submission_id","answer"))
    submission = uuid_value(data["submission_id"])
    # Serialize same-learner review writes; an exact retry never adds a row.
    profile_lock(conn,login)
    old = conn.execute("""
        SELECT question_id,question_version,submitted,is_correct FROM zbr_web.azs_review_responses
        WHERE login=%s AND submission_id=%s
    """,(login,submission)).fetchone()
    if old:
        if old["question_id"]!=question_id or old["question_version"]!=version or old["submitted"]!=data["answer"]:
            raise HTTPException(409,"Номер отправки уже использован")
        explanation = conn.execute("""
            SELECT explanation FROM zbr_web.azs_question_keys WHERE question_id=%s AND version=%s
        """,(question_id,version)).fetchone()["explanation"] if old["is_correct"] else ""
        return {"correct":old["is_correct"],"explanation":explanation,"replayed":True,"xp":0}
    row = review_row(conn,login,question_id,version)
    try:
        correct = check_answer(row["kind"],row["options"],row["answer_key"],data["answer"],
                               row["answer_key"] if row["kind"]=="match" else [])
    except InvalidAnswer as exc:
        raise HTTPException(400,"Проверь формат ответа") from exc
    conn.execute("""
        INSERT INTO zbr_web.azs_review_responses(login,submission_id,question_id,question_version,submitted,is_correct)
        VALUES (%s,%s,%s,%s,%s,%s)
    """,(login,submission,question_id,version,Jsonb(data["answer"]),correct))
    return {"correct":correct,"explanation":row["explanation"] if correct else "","replayed":False,"xp":0}


@router.get("/review")
def my_review(request: Request):
    with access(request) as (conn,login,_):
        return review_queue(conn,login)


@router.get("/review/{question_id}/{version}")
def my_review_question(question_id: str, version: int, request: Request):
    with access(request) as (conn,login,_):
        return public_review(review_row(conn,login,question_id,version))


@router.post("/review/{question_id}/{version}")
def answer_review(question_id: str, version: int, request: Request, data: dict):
    with access(request,write=True) as (conn,login,_):
        return submit_review(conn,login,question_id,version,data)


def group_rows(conn, login, role):
    require_role(role,("admin","teacher"))
    return conn.execute("""
        SELECT g.id,g.title,g.teacher_login,g.active,count(m.login) AS members
        FROM zbr_web.azs_learning_groups g LEFT JOIN zbr_web.azs_group_members m ON m.group_id=g.id
        WHERE (%s='admin' OR (g.teacher_login=%s AND g.active))
        GROUP BY g.id ORDER BY g.active DESC,g.title,g.id LIMIT 500
    """,(role,login)).fetchall()


def group_access(conn, login, role, group_id, *, lock=False):
    require_role(role,("admin","teacher"))
    sql = """SELECT id,title,teacher_login,active FROM zbr_web.azs_learning_groups
             WHERE id=%s AND (%s='admin' OR (teacher_login=%s AND active))"""
    if lock:
        sql += " FOR UPDATE"
    row = conn.execute(sql,(group_id,role,login)).fetchone()
    if not row:
        raise HTTPException(404,"Группа не найдена")
    return row


def group_detail(conn, login, role, group_id):
    group = group_access(conn,login,role,group_id)
    rows = conn.execute("""
        SELECT m.login,coalesce(x.xp,0) AS xp,coalesce(x.completed,0) AS completed,
               coalesce(l.passed,0) AS passed,coalesce(e.first_total,0) AS first_total,
               coalesce(e.first_correct,0) AS first_correct,coalesce(e.mistakes,0) AS mistakes,
               x.last_activity,coalesce(r.due,0) AS review_due
        FROM zbr_web.azs_group_members m
        LEFT JOIN LATERAL (
          SELECT sum(x.xp) AS xp,count(*) AS completed,max(x.awarded_at) AS last_activity
          FROM zbr_web.azs_xp_awards x JOIN zbr_web.azs_quiz_attempts a ON a.id=x.attempt_id WHERE a.login=m.login
        ) x ON true
        LEFT JOIN LATERAL (
          SELECT count(*) AS passed FROM zbr_web.azs_level_attempts l
          JOIN zbr_web.azs_xp_awards x ON x.attempt_id=l.attempt_id AND x.correct_count=15 AND x.total_questions=15
          WHERE l.login=m.login
        ) l ON true
        LEFT JOIN LATERAL (
          SELECT count(*) FILTER(WHERE try_number=1) AS first_total,
                 count(*) FILTER(WHERE try_number=1 AND is_correct) AS first_correct,
                 count(*) FILTER(WHERE NOT is_correct) AS mistakes
          FROM zbr_web.azs_learning_events WHERE login=m.login
        ) e ON true
        LEFT JOIN LATERAL (SELECT count(*) AS due FROM zbr_web.azs_review_due WHERE login=m.login) r ON true
        WHERE m.group_id=%s ORDER BY m.login LIMIT 200
    """,(group_id,)).fetchall()
    totals = {key:sum(row[key] for row in rows) for key in ("xp","completed","passed","first_total","first_correct","mistakes","review_due")}
    return {**report(conn,group_id),"group":group,"learners":[with_accuracy(r) for r in rows],
            "totals":with_accuracy(totals),"members":len(rows)}


def manage_catalog(conn):
    rows = conn.execute("""
        SELECT p.login,coalesce(r.role,'student') AS role FROM zbr_web.profiles p
        LEFT JOIN zbr_web.zbr_roles r ON r.login=p.login ORDER BY p.login LIMIT 501
    """).fetchall()
    return {"accounts":rows[:500],"truncated":len(rows)>500}


def change_group(conn, actor, data):
    exact(data,("id","title","teacher_login","active"))
    title = clean_text(data["title"],100)
    teacher = data["teacher_login"]
    if teacher is not None:
        teacher = clean_text(teacher,200)
        profile_lock(conn,teacher)
        if role_of(conn,teacher)!="teacher":
            raise HTTPException(400,"Назначь пользователю роль преподавателя")
    if type(data["active"]) is not bool:
        raise HTTPException(400,"Некорректный статус группы")
    if data["id"] is None:
        group_id = uuid4()
        row = conn.execute("""
            INSERT INTO zbr_web.azs_learning_groups(id,title,teacher_login,active)
            VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id
        """,(group_id,title,teacher,data["active"])).fetchone()
        if not row:
            raise HTTPException(409,"Группа с таким названием уже существует")
    else:
        group_id = uuid_value(data["id"])
        group_access(conn,actor,"admin",group_id,lock=True)
        if conn.execute("SELECT id FROM zbr_web.azs_learning_groups WHERE lower(title)=lower(%s) AND id<>%s",(title,group_id)).fetchone():
            raise HTTPException(409,"Группа с таким названием уже существует")
        conn.execute("UPDATE zbr_web.azs_learning_groups SET title=%s,teacher_login=%s,active=%s WHERE id=%s",
                     (title,teacher,data["active"],group_id))
    return {"id":str(group_id)}


def change_member(conn, actor, data):
    exact(data,("group_id","login","member"))
    group_id = uuid_value(data["group_id"])
    login = clean_text(data["login"],200)
    if type(data["member"]) is not bool:
        raise HTTPException(400,"Некорректный статус участника")
    group_access(conn,actor,"admin",group_id,lock=True)
    if data["member"]:
        if not conn.execute("SELECT login FROM zbr_web.profiles WHERE login=%s",(login,)).fetchone():
            raise HTTPException(404,"Пользователь не найден")
        n = conn.execute("SELECT count(*) AS n FROM zbr_web.azs_group_members WHERE group_id=%s",(group_id,)).fetchone()["n"]
        if n>=200 and not conn.execute("SELECT login FROM zbr_web.azs_group_members WHERE group_id=%s AND login=%s",(group_id,login)).fetchone():
            raise HTTPException(409,"В группе не может быть больше 200 участников")
        conn.execute("INSERT INTO zbr_web.azs_group_members(group_id,login) VALUES (%s,%s) ON CONFLICT DO NOTHING",(group_id,login))
    else:
        conn.execute("DELETE FROM zbr_web.azs_group_members WHERE group_id=%s AND login=%s",(group_id,login))
    return {"group_id":str(group_id),"login":login,"member":data["member"]}


def change_role(conn, actor, data):
    exact(data,("login","role"))
    login = clean_text(data["login"],200)
    role = data["role"]
    if role not in ASSIGNABLE_ROLES:
        raise HTTPException(400,"Разрешены только роли учащегося, преподавателя и редактора")
    profile_lock(conn,login)
    if login==actor or role_of(conn,login)=="admin":
        raise HTTPException(403,"Нельзя менять права администратора")
    if role!="teacher" and conn.execute("SELECT id FROM zbr_web.azs_learning_groups WHERE teacher_login=%s LIMIT 1",(login,)).fetchone():
        raise HTTPException(409,"Сначала переназначь преподавателя в его группах")
    conn.execute("""
        INSERT INTO zbr_web.zbr_roles(login,role) VALUES (%s,%s)
        ON CONFLICT(login) DO UPDATE SET role=excluded.role
    """,(login,role))
    return {"login":login,"role":role}


@router.get("/teaching")
def teaching(request: Request):
    with access(request,allowed=("teacher","admin")) as (conn,login,role):
        return {"groups":group_rows(conn,login,role),"can_manage":role=="admin"}


@router.get("/teaching/{group_id}")
def teaching_group(group_id: UUID, request: Request):
    with access(request,allowed=("teacher","admin")) as (conn,login,role):
        return group_detail(conn,login,role,group_id)


@router.get("/manage/accounts")
def manage_accounts(request: Request):
    with access(request,allowed=("admin",)) as (conn,_,__):
        return manage_catalog(conn)


@router.post("/manage/group")
def manage_group(request: Request,data: dict):
    with access(request,write=True,allowed=("admin",)) as (conn,login,_):
        # Serialize administrative mutations, including duplicate title checks.
        conn.execute("SELECT pg_advisory_xact_lock(4282963, 20)")
        return change_group(conn,login,data)


@router.post("/manage/member")
def manage_member(request: Request,data: dict):
    with access(request,write=True,allowed=("admin",)) as (conn,login,_):
        conn.execute("SELECT pg_advisory_xact_lock(4282963, 20)")
        return change_member(conn,login,data)


@router.post("/manage/role")
def manage_role(request: Request,data: dict):
    with access(request,write=True,allowed=("admin",)) as (conn,login,_):
        conn.execute("SELECT pg_advisory_xact_lock(4282963, 20)")
        return change_role(conn,login,data)


def collection(rows):
    rules = [('Фрейд','психоанализ|фрейд|бессознател',1),
             ('Пиаже','пиаж|когнитив|интеллект',2),
             ('Маслоу','маслоу|потребност|мотиваци',3),
             ('Эриксон','эриксон|идентичност|возрастн',4)]
    import re
    return [any(row['correct'] >= limit and (row['section_id']=='preview' or
                re.search(pattern,row['subject'],re.I)) for row in rows)
            for _,pattern,limit in rules]


@router.get('/studio')
def studio(request: Request):
    with access(request) as (conn,login,_):
        dates=conn.execute("""
            SELECT DISTINCT (x.awarded_at AT TIME ZONE 'UTC')::date AS day
            FROM zbr_web.azs_xp_awards x JOIN zbr_web.azs_quiz_attempts a ON a.id=x.attempt_id
            WHERE a.login=%s AND a.completed_at IS NOT NULL ORDER BY day
        """,(login,)).fetchall()
        today=conn.execute("SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS day").fetchone()['day']
        subjects=conn.execute("""
            SELECT s.id AS section_id,s.title,string_agg(DISTINCT v.question_text,' ') || ' ' || s.title AS subject,
            count(DISTINCT e.question_id) FILTER(WHERE e.is_correct AND e.try_number=1) AS correct,
            count(*) FILTER(WHERE NOT e.is_correct) AS errors
            FROM zbr_web.azs_learning_events e
            JOIN zbr_web.azs_question_versions v ON (v.question_id,v.version)=(e.question_id,e.question_version)
            JOIN zbr_web.azs_sections s ON s.id=v.source_primary_section_id
            WHERE e.login=%s GROUP BY s.id,s.title ORDER BY errors DESC,s.title
        """,(login,)).fetchall()
        tasks=conn.execute("""SELECT t.id,t.task,t.done_at,g.title FROM zbr_web.azs_study_tasks t
          JOIN zbr_web.azs_learning_groups g ON g.id=t.group_id AND g.active
          WHERE t.login=%s ORDER BY t.done_at IS NULL DESC,t.created_at DESC LIMIT 100""",(login,)).fetchall()
        return dict(today=today,dates=[r['day'] for r in dates],tasks=tasks,unlocked=collection(subjects),
                    focus=subjects[0]['title'] if subjects and subjects[0]['errors'] else None)


@router.post('/tasks')
def assign_task(request: Request,data:dict):
    exact(data,('group','login','task'))
    gid=uuid_value(data['group'])
    target=clean_text(data['login'],200)
    task=clean_text(data['task'],240)
    with access(request,write=True,allowed=('teacher','admin')) as (conn,login,role):
        group=group_access(conn,login,role,gid,lock=True)
        if not group['active']:
            raise HTTPException(400,'Группа закрыта')
        row=conn.execute("""INSERT INTO zbr_web.azs_study_tasks(id,group_id,login,author,task)
            SELECT %s,group_id,login,%s,%s FROM zbr_web.azs_group_members
            WHERE group_id=%s AND login=%s RETURNING id""",(uuid4(),login,task,gid,target)).fetchone()
        if not row:
            raise HTTPException(404,'Ученик не найден')
        return row


@router.post('/tasks/{task_id}/done')
def task_done(request: Request,task_id:str):
    with access(request,write=True) as (conn,login,_):
        row=conn.execute("""UPDATE zbr_web.azs_study_tasks t SET done_at=coalesce(done_at,clock_timestamp())
            FROM zbr_web.azs_learning_groups g WHERE g.id=t.group_id AND g.active AND t.login=%s AND t.id=%s
            RETURNING t.id,t.done_at""",(login,uuid_value(task_id))).fetchone()
        if not row:
            raise HTTPException(404,'Задание не найдено')
        return row


def report(conn,gid):
    daily=conn.execute("""SELECT (e.answered_at AT TIME ZONE 'UTC')::date AS day,
        count(*) FILTER(WHERE e.try_number=1) AS total,
        count(*) FILTER(WHERE e.try_number=1 AND e.is_correct) AS correct
        FROM zbr_web.azs_learning_events e JOIN zbr_web.azs_group_members m ON m.login=e.login
        WHERE m.group_id=%s GROUP BY 1 ORDER BY 1 DESC LIMIT 14""",(gid,)).fetchall()
    topics=conn.execute("""SELECT s.title,count(*) FILTER(WHERE NOT e.is_correct) AS mistakes
        FROM zbr_web.azs_learning_events e JOIN zbr_web.azs_group_members m ON m.login=e.login
        JOIN zbr_web.azs_question_versions v ON (v.question_id,v.version)=(e.question_id,e.question_version)
        JOIN zbr_web.azs_sections s ON s.id=v.source_primary_section_id
        WHERE m.group_id=%s GROUP BY s.id,s.title ORDER BY mistakes DESC LIMIT 100""",(gid,)).fetchall()
    tasks=conn.execute("""SELECT login,task,done_at FROM zbr_web.azs_study_tasks WHERE group_id=%s
        ORDER BY created_at DESC LIMIT 100""",(gid,)).fetchall()
    return dict(trend=daily[::-1],topics=topics,tasks=tasks)


def workbook(detail):
    import base64, io, openpyxl
    book=openpyxl.Workbook()
    book.remove(book.active)
    for title,key,fields,labels in [
        ('Ученики','learners','login xp passed first_accuracy mistakes review_due','Ученик|XP|Уровни|Точность (%)|Ошибки|Повторить'),
        ('Динамика','trend','day correct total','День UTC|Верно сразу|Вопросов'),
        ('Темы','topics','title mistakes','Раздел|Ошибки'),
        ('Задания','tasks','login task done_at','Ученик|Задание|Отметка ученика UTC')]:
        sheet=book.create_sheet(title)
        sheet.append(labels.split('|'))
        sheet.freeze_panes='A2'
        for i in range(len(fields.split())):
            sheet.column_dimensions[chr(65+i)].width=55 if fields.split()[i]=='task' else 24
        for row in detail[key]:
            for i,field in enumerate(fields.split(),1):
                value=row[field]
                if hasattr(value,'isoformat'):
                    value=value.isoformat()
                cell=sheet.cell(sheet.max_row+1 if i==1 else sheet.max_row,i,value)
                if isinstance(value,str):
                    cell.data_type='s'
    buf=io.BytesIO()
    book.save(buf)
    return {'file':base64.b64encode(buf.getvalue()).decode()}


@router.get('/report/{gid}')
def export_report(request: Request,gid:str):
    with access(request,allowed=('admin','teacher')) as (conn,login,role):
        return workbook(group_detail(conn,login,role,uuid_value(gid)))
