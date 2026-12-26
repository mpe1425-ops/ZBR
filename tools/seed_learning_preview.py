"""Create separate temporary student and teacher sessions in the synthetic preview."""
import hashlib
import os
import secrets
import time
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row

from azs_bank_admin import require_staging


def main():
    with psycopg.connect(os.environ["AZS_DATABASE_URL"],row_factory=dict_row) as conn:
        require_staging(conn)
        logins=conn.execute("SELECT login FROM zbr_web.profiles ORDER BY login").fetchall()
        if logins != [{"login":"preview-only"}]:
            raise RuntimeError("Only the synthetic admin account may exist")
        if conn.execute("SELECT count(*) AS n FROM zbr_web.azs_learning_groups").fetchone()["n"]!=0:
            raise RuntimeError("Preview groups must be empty")
        tokens=[]
        for login,role in (("preview-teacher","teacher"),("preview-learner","student"),("preview-outsider","student")):
            conn.execute("INSERT INTO zbr_web.profiles(login,salt,digest,progress,rev) VALUES (%s,'preview-only','preview-only','{}',0)",(login,))
            conn.execute("INSERT INTO zbr_web.zbr_roles(login,role) VALUES (%s,%s)",(login,role))
            if login!="preview-outsider":
                token=secrets.token_urlsafe(32)
                conn.execute("INSERT INTO zbr_web.sessions(keyhash,login,expires) VALUES (%s,%s,%s)",
                             (hashlib.sha256(token.encode()).hexdigest(),login,int(time.time())+7200))
                tokens.append(token)
        group=uuid4()
        conn.execute("INSERT INTO zbr_web.azs_learning_groups(id,title,teacher_login) VALUES (%s,'Демо-группа','preview-teacher')",(group,))
        conn.execute("INSERT INTO zbr_web.azs_group_members(group_id,login) VALUES (%s,'preview-learner')",(group,))
    print(*tokens)


if __name__=="__main__":
    main()
