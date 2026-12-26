"""Synthetic preview course and session, never copied learner data."""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import time


def preview_course():
    examples = [
        (1,"single","Сколько будет 2 + 3?",["4","5","6"],[1],"2 + 3 = 5."),
        (1,"multi","Выбери все чётные числа.",["2","3","4","5"],[0,2],"2 и 4 — чётные числа."),
        (1,"text","Назови число после девяти.",[],["10","десять"],"После девяти идёт десять."),
        (1,"odd","Найди лишнее: три числа и один цвет.",["1","синий","3","4"],[1],"Синий — цвет, а не число."),
        (1,"gap","2 + ___ = 5",[],["3"],"2 + 3 = 5."),
        (1,"match","Соотнеси числа со словами.",["1","2"],["один","два"],"1 — один, 2 — два."),
        (1,"single","Сколько дней в неделе?",["5","6","7"],[2],"В неделе семь дней."),
        (1,"single","Какая фигура имеет три стороны?",["Круг","Треугольник","Квадрат"],[1],"У треугольника три стороны."),
        (1,"text","Сколько будет 4 + 4?",[],["8","восемь"],"4 + 4 = 8."),
        (1,"multi","Выбери все времена года.",["Весна","Среда","Осень","Пятница"],[0,2],"Весна и осень — времена года."),
        (2,"gap","___ × 2 = 12; 10 − ___ = 7",[],["6","3"],"6 × 2 = 12; 10 − 3 = 7."),
        (2,"match","Соотнеси выражения с результатами.",["2 × 3","3 + 5","10 − 3"],["6","8","7"],"Результаты: 6, 8, 7."),
        (2,"multi","Какие числа делятся на 3 без остатка?",["6","8","9","10","12"],[0,2,4],"6, 9 и 12 делятся на 3."),
        (3,"single","Какое число продолжает ряд 2, 4, 8, 16?",["24","30","32","36"],[2],"Каждое число вдвое больше предыдущего."),
        (3,"gap","3 × ___ = 21; ___ × 4 = 32",[],["7","8"],"3 × 7 = 21; 8 × 4 = 32."),
    ]
    questions = [dict(id=f"preview-{i}",level=d,type=k,question=q,options=o,answer=a,explanation=e,topic="Тест интерфейса") for i,(d,k,q,o,a,e) in enumerate(examples,1)]
    return {"modules":[dict(id="preview",title="Тестовый раздел",description="Вымышленные задания для проверки интерфейса",symbol="A",theme="green",questions=questions)]}


def main():
    import psycopg
    from psycopg.rows import dict_row
    dsn=os.environ["AZS_DATABASE_URL"]
    with psycopg.connect(dsn,row_factory=dict_row) as conn:
        if conn.execute("SELECT current_database() AS name").fetchone()["name"]!="azs_staging":
            raise RuntimeError("Not a staging database")
        # A schema-only restoration contains no user data. Refuse any populated database.
        for table in ("profiles","sessions","tg_links","tg_launch","zbr_course","zbr_roles","zbr_images","buddies","deliveries"):
            if conn.execute(f"SELECT EXISTS(SELECT 1 FROM zbr_web.{table}) AS present").fetchone()["present"]:
                raise RuntimeError("Preview requires an empty schema-only database")
        token=secrets.token_urlsafe(32)
        content=json.dumps(preview_course(),ensure_ascii=False)
        conn.execute("INSERT INTO zbr_web.zbr_course(id,rev,content) VALUES (1,1,%s)",(content,))
        conn.execute("INSERT INTO zbr_web.profiles(login,salt,digest,progress,rev) VALUES ('preview-only','preview-only','preview-only','{}',0)")
        conn.execute("INSERT INTO zbr_web.zbr_roles(login,role) VALUES ('preview-only','admin')")
        conn.execute("INSERT INTO zbr_web.sessions(keyhash,login,expires) VALUES (%s,'preview-only',%s)",(hashlib.sha256(token.encode()).hexdigest(),int(time.time())+7200))
    print(token)


if __name__=="__main__":
    main()
