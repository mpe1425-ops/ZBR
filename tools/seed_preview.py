"""Synthetic preview course and session, never copied learner data."""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import time


def preview_course():
    examples = [
        (1,"single","Кто ввёл понятие зоны ближайшего развития?",["Жан Пиаже","Лев Выготский","Абрахам Маслоу"],[1],"Лев Выготский связывал обучение с возможностями ребёнка при поддержке."),
        (1,"multi","Какие понятия относятся к теории Пиаже?",["Ассимиляция","Перенос","Аккомодация","Вытеснение"],[0,2],"Ассимиляция использует имеющуюся схему, аккомодация изменяет её."),
        (1,"text","Назови фамилию основателя психоанализа.",[],["Фрейд","Зигмунд Фрейд"],"Зигмунд Фрейд разработал психоанализ."),
        (1,"odd","Найди лишнее среди потребностей в модели Маслоу.",["Уважение","Безопасность","Рефлекс","Принадлежность"],[2],"Рефлекс не является потребностью."),
        (1,"gap","Зона ___ развития (Л. С. Выготский)",[],["ближайшего"],"Важна разница между самостоятельным решением и решением с помощью."),
        (1,"match","Соотнеси исследователя и направление.",["Фрейд","Маслоу"],["Психоанализ","Гуманистическая психология"],"Психоанализ связан с Фрейдом, гуманистическая психология — с Маслоу."),
        (1,"single","Какую задачу подросткового возраста выделял Эриксон?",["Освоение ходьбы","Формирование доверия младенца","Поиск идентичности"],[2],"Эриксон описывал конфликт идентичности и смешения ролей."),
        (1,"single","Что лучше иллюстрирует избирательное внимание?",["Слышать голос друга среди шума","Вспомнить адрес","Решить пример"],[0],"Внимание выделяет значимый сигнал из фона."),
        (1,"text","Как называется процесс сохранения информации, позволяющий позднее её воспроизвести? Ответь одним словом.",[],["память"],"Память включает запоминание, сохранение и воспроизведение."),
        (1,"multi","Выбери примеры внешней мотивации.",["Приз за победу","Интерес к решению","Премия","Удовольствие от поиска"],[0,2],"Приз и премия являются внешними стимулами."),
        (2,"gap","По Пиаже, включение опыта в прежнюю схему — ___, изменение самой схемы — ___.",[],["ассимиляция","аккомодация"],"Первый процесс сохраняет схему, второй меняет её."),
        (2,"match","Соотнеси этап и задачу по Эриксону.",["Младенчество","Подростковый возраст","Ранняя взрослость"],["Доверие","Идентичность","Близость"],"Каждому периоду соответствует своя психосоциальная задача."),
        (2,"multi","Когда ученик извлекает знания из памяти без опоры на исходный текст?",["Отвечает по памяти","Переписывает абзац","Объясняет с закрытой книгой","Выделяет строки"],[0,2],"Воспроизведение требует самостоятельного обращения к памяти."),
        (3,"single","Ребёнок решает задачу только после наводящего вопроса. Что оценить, чтобы описать зону ближайшего развития?",["Сколько сверстников решили её","Разницу результатов без помощи и с поддержкой","Только скорость ответа"],[1],"Сравниваются самостоятельное решение и возможности при сотрудничестве."),
        (3,"single","Ученик чаще выполняет задания, потому что после их сдачи прекращается неприятный сигнал. Как называется этот механизм?",["Наказание","Положительное подкрепление","Отрицательное подкрепление"],[2],"Удаление неприятного стимула усиливает поведение."),
    ]
    questions = [dict(id=f"preview-{i}",level=d,type=k,question=q,options=o,answer=a,explanation=e,topic="Тест интерфейса") for i,(d,k,q,o,a,e) in enumerate(examples,1)]
    return {"modules":[dict(id="preview",title="Введение в психологию",description="Тренировочные задания для проверки интерфейса",symbol="A",theme="green",questions=questions)]}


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
