import os, json, sqlite3, secrets, time, hashlib, re
from contextlib import contextmanager
from pathlib import Path
from fastapi import FastAPI, Request, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse

app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
test=os.getenv("ZBR_TEST_DB")
@contextmanager
def db():
    if test:
        c=sqlite3.connect(test)
    else:
        import psycopg
        c=psycopg.connect(host="database",dbname="zbr",user="zbr_app",
                          password=Path("/run/secrets/dbpass").read_text().strip(),connect_timeout=5)
    try:
        with c:
            yield lambda sql,*p: c.execute(sql if test else sql.replace("?","%s"),p)
    finally:
        c.close()

with db() as q:
    q("CREATE TABLE IF NOT EXISTS profiles (login TEXT PRIMARY KEY, salt TEXT NOT NULL, digest TEXT NOT NULL, progress TEXT NOT NULL, rev INTEGER NOT NULL)")
    q("CREATE TABLE IF NOT EXISTS sessions (keyhash TEXT PRIMARY KEY, login TEXT REFERENCES profiles(login), expires BIGINT NOT NULL)")

@app.middleware("http")
async def limits(r:Request,call_next):
    if r.url.path.startswith("/api/"):
        length=r.headers.get("content-length","0")
        if not length.isdigit() or len(length)>7 or int(length)>(1800000 if r.url.path.startswith("/api/panel/") else 200000) or "transfer-encoding" in r.headers:
            return JSONResponse({},413)
    out=await call_next(r)
    out.headers["Cache-Control"]="no-store"
    out.headers["X-Frame-Options"]="DENY"
    out.headers["X-Content-Type-Options"]="nosniff"
    return out

def require(ok,detail="Проверь данные профиля",code=400):
    if not ok: raise HTTPException(code,detail)

def valid(s):
    def n(a):return type(a)==int and 0<=a<=10**9
    def key(a):return isinstance(a,str) and re.fullmatch('[a-zA-Z0-9_-]{1,60}',a) and a not in ('__proto__','constructor','prototype')
    try:
        t=s["settings"]
        return (s["version"]==1 and all(n(s[k]) for k in ("xp","answers","correct"))
          and s["correct"]<=s["answers"] and n(s.get("examCount",0))
          and all(re.fullmatch(r'\d{4}-\d\d-\d\d',k) and n(v) for k,v in s["days"].items())
          and all(key(k) and n(m["completed"]) and n(m["best"]) and m["best"]<=100 for k,m in s["modules"].items())
          and isinstance(s["errors"],list) and all(key(k) for k in s["errors"])
          and t["dailyGoal"] in (1,2,3,5) and t["tone"] in ("gentle","neutral","ironic")
          and isinstance(t["reminders"],bool) and re.fullmatch(r'\d\d:\d\d',t["reminderTime"]))
    except (KeyError,AttributeError,TypeError):return False

import base64
from urllib.parse import parse_qsl
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.exceptions import InvalidSignature
telegram_key=Ed25519PublicKey.from_public_bytes(bytes.fromhex("e7bf03a2fa4602af4580703d88dda5bb59f32ed8b02a56c187fe7d34caed242d"))
bot_id=os.getenv("ZBR_BOT_ID","")

with db() as q:
    q("CREATE TABLE IF NOT EXISTS tg_links (uid BIGINT PRIMARY KEY, login TEXT UNIQUE NOT NULL REFERENCES profiles(login))")
    q("CREATE TABLE IF NOT EXISTS tg_launch (sig TEXT PRIMARY KEY, ticket TEXT UNIQUE, uid BIGINT NOT NULL, expires BIGINT NOT NULL)")

def telegram_launch(data,now):
    try:
        raw=data["initData"]
        assert_valid=isinstance(raw,str) and len(raw)<=16384 and re.fullmatch(r"[1-9][0-9]{4,15}",bot_id)
        if not assert_valid: raise ValueError()
        pairs=parse_qsl(raw,strict_parsing=True,keep_blank_values=True,max_num_fields=40)
        fields=dict(pairs)
        if len(fields)!=len(pairs) or any(not re.fullmatch("[a-zA-Z0-9_]+",k) or "\n" in v for k,v in pairs):raise ValueError()
        sig=base64.b64decode(fields.pop("signature")+"===",altchars=b"-_")
        fields.pop("hash",None)
        body="\n".join([bot_id+":WebAppData"]+[k+"="+fields[k] for k in sorted(fields)])
        telegram_key.verify(sig,body.encode())
        if not -30<=now-int(fields["auth_date"])<=300:raise ValueError()
        user=json.loads(fields["user"])
        uid=user["id"]
        if type(uid)!=int or not 0<uid<2**53:raise ValueError()
    except (InvalidSignature,ValueError,TypeError,KeyError,AttributeError):
        raise HTTPException(401,"Не удалось проверить запуск. Закрой приложение и открой заново через меню бота.")
    info=dict(name=str(user.get("first_name",""))[:80],id=str(uid),photo=user.get("photo_url",""))
    ticket=secrets.token_urlsafe(32)
    with db() as q:
        q("DELETE FROM tg_launch WHERE expires<=?",now)
        require(q("INSERT INTO tg_launch VALUES (?,?,?,?) ON CONFLICT DO NOTHING",sig.hex(),hashlib.sha256(ticket.encode()).hexdigest(),uid,now+600).rowcount,"Запуск уже использован. Открой ЗБР заново из меню бота.",409)
        row=q("SELECT login FROM tg_links WHERE uid=?",uid).fetchone()
        if not row:return dict(ticket=ticket,telegram=info)
        name=row[0]
        token=secrets.token_urlsafe(32)
        q("DELETE FROM sessions WHERE expires<=?",now)
        q("INSERT INTO sessions VALUES (?,?,?)",hashlib.sha256(token.encode()).hexdigest(),name,now+86400)
        progress,rev=q("SELECT progress,rev FROM profiles WHERE login=?",name).fetchone()
        return dict(login=name,token=token,state=json.loads(progress),rev=rev,telegram=info)

attempts=[]
@app.post("/api/{action}")
def api(action:str,r:Request,data:dict):
    now=int(time.time())
    require(r.headers.get("content-type","").startswith("application/json"))
    if action=="telegram":return telegram_launch(data,now)
    if action in ("register","login"):
        attempts[:]=[a for a in attempts if a>now-60]
        require(len(attempts)<15,"Подожди минуту перед следующей попыткой",429)
        attempts.append(now)
        name=data.get("login","")
        pw=data.get("password","")
        require(isinstance(name,str) and re.fullmatch('[A-Za-z0-9_-]{3,32}',name),"Логин — 3–32 латинские буквы, цифры, дефис или подчёркивание")
        name=name.lower()
        require(isinstance(pw,str) and 12<=len(pw)<=128,"Пароль — от 12 до 128 символов")
        with db() as q:
            row=q("SELECT salt,digest FROM profiles WHERE login=?",name).fetchone()
            salt=row[0] if row else secrets.token_hex(16)
            digest=hashlib.pbkdf2_hmac("sha256",pw.encode(),bytes.fromhex(salt),600000).hex()
            if action=="register":
                require(valid(data.get("state")))
                require(q("INSERT INTO profiles VALUES (?,?,?,?,0) ON CONFLICT(login) DO NOTHING",name,salt,digest,json.dumps(data["state"])).rowcount,"Логин занят",409)
            else:
                require(row and secrets.compare_digest(row[1],digest),"Проверь логин и пароль",401)
            if "ticket" in data:
                ticket=data["ticket"]
                require(isinstance(ticket,str) and len(ticket)==43)
                launch=q("UPDATE tg_launch SET ticket=NULL WHERE ticket=? AND expires>? RETURNING uid",hashlib.sha256(ticket.encode()).hexdigest(),now).fetchone()
                require(launch,"Повтори запуск из меню Telegram",401)
                require(q("INSERT INTO tg_links VALUES (?,?) ON CONFLICT DO NOTHING",launch[0],name).rowcount,"Один из аккаунтов уже связан. Проверь профиль.",409)
            token=secrets.token_urlsafe(32)
            q("DELETE FROM sessions WHERE expires<=?",now)
            q("INSERT INTO sessions VALUES (?,?,?)",hashlib.sha256(token.encode()).hexdigest(),name,now+86400)
    else:
        token=r.headers.get("authorization","").removeprefix("Bearer ")
    h=hashlib.sha256(token.encode()).hexdigest()
    with db() as q:
        if action=="logout":
            q("DELETE FROM sessions WHERE keyhash=?",h)
            return {}
        row=q("SELECT login FROM sessions WHERE keyhash=? AND expires>?",h,now).fetchone()
        require(row,"Войди в профиль заново",401)
        name=row[0]
        if action=="save":
            require(valid(data.get("state")) and type(data.get("rev"))==int)
            updated=q("UPDATE profiles SET progress=?,rev=rev+1 WHERE login=? AND rev=? RETURNING rev",json.dumps(data["state"]),name,data["rev"]).fetchone()
            require(updated,"Прогресс изменён на другом устройстве. Экспортируй копию и обнови страницу.",409)
            return {"rev":updated[0]}
        require(action in ("register","login","me"))
        progress,rev=q("SELECT progress,rev FROM profiles WHERE login=?",name).fetchone()
        return dict(login=name,token=token,state=json.loads(progress),rev=rev)

@app.get("/health")
def health():
    with db() as q:return {"database":q("SELECT 1").fetchone()[0]==1}

from fastapi.responses import Response
import io, zipfile, openpyxl
from PIL import Image
owner=os.getenv("ZBR_OWNER_ID","")
initial=dict(modules=json.loads(Path("seed.json").read_text(encoding="utf-8")),brand=dict(color="#204638",title="Твоя зона развития",image=""),notice=dict(text="",start="",end=""))
with db() as q:
    q("CREATE TABLE IF NOT EXISTS zbr_course (id INTEGER PRIMARY KEY, rev INTEGER NOT NULL, content TEXT NOT NULL)")
    q("INSERT INTO zbr_course VALUES (1,0,?) ON CONFLICT DO NOTHING",json.dumps(initial,ensure_ascii=False))
    q("CREATE TABLE IF NOT EXISTS zbr_roles (login TEXT PRIMARY KEY REFERENCES profiles(login), role TEXT NOT NULL)")
    q("CREATE TABLE IF NOT EXISTS zbr_images (id TEXT PRIMARY KEY, data BYTEA NOT NULL)")

def role(q,name):
    link=q("SELECT uid FROM tg_links WHERE login=?",name).fetchone()
    if link and str(link[0])==owner:return "owner"
    return (q("SELECT role FROM zbr_roles WHERE login=?",name).fetchone() or ["student"])[0]

def course(q):
    v,s=q("SELECT rev,content FROM zbr_course WHERE id=1").fetchone()
    return v,json.loads(s)

@app.get("/questions.js")
def lessons():
    with db() as q: _,d=course(q)
    d.pop('rules',None)
    links=[(x,k) for m in d['modules'] for x in m['questions'] for k in x.get('also',[])]
    for m in d['modules']:m['questions'].extend(x for x,k in links if m['id']==k)
    d["modules"]=[m for m in d["modules"] if m["questions"]]
    return Response("const ZBR_CONFIG="+json.dumps(d,ensure_ascii=True)+";const ZBR_MODULES=ZBR_CONFIG.modules;",media_type="application/javascript")

@app.get("/api/images/{key}")
def picture(key:str):
    with db() as q: row=q("SELECT data FROM zbr_images WHERE id=?",key).fetchone()
    require(row,"Нет изображения",404)
    return Response(bytes(row[0]),media_type="image/webp")

def check_course(d):
    def txt(x,n=250,empty=False):
        require(isinstance(x,str) and len(x)<=n and (empty or x.strip()) and chr(0) not in x,"Проверь длину и заполнение полей")
    def img(x):
        require(isinstance(x,str) and re.fullmatch(r'(/api/images/[a-f0-9]{64})?',x),"Некорректное изображение")
    ids=set()
    def key(i):
        require(isinstance(i,str) and re.fullmatch('[a-zA-Z0-9_-]{1,60}',i) and i not in ids|{'constructor','prototype','__proto__'},"Некорректный или повторный ID")
        ids.add(i)
    rules=d.get('rules',[])
    require(isinstance(rules,list) and len(rules)<=8,'До 8 правил')
    for rule in rules:
        require(rule['case'] in ['any','done','miss','team'] and re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]',rule['time']) and type(rule['pick'])==int and -1<=rule['pick']<50,'Проверь время и шаблон')
    b=d['brand']
    txt(b['title'],90);img(b['image'])
    require(re.fullmatch('#[a-fA-F0-9]{6}',b['color']))
    n=d['notice'];txt(n['text'],600,True)
    for k in ('start','end'):require(re.fullmatch(r'(\d{4}-\d\d-\d\d)?',n[k]))
    require(not n['end'] or n['start']<=n['end'],"Проверь даты объявления")
    require(isinstance(d['modules'],list) and any(m['questions'] for m in d['modules']),"Оставь хотя бы один вопрос")
    for m in d['modules']:
        key(m['id']);txt(m['title'],100);txt(m['description'],300,True);txt(m['symbol'],8)
        require(m['theme'] in ['sage','mint','yellow','peach','lavender','blue'] and isinstance(m['questions'],list))
        for x in m['questions']:
            also=x.get('also',[])
            require(isinstance(also,list) and len(set(also))==len(also) and set(also)<={v['id'] for v in d['modules'] if v!=m},'Проверь дополнительные разделы')
            key(x['id']);txt(x['question'],3000);txt(x['explanation'],4000,True);txt(x.get('topic',''),100,True)
            require(x.get('level',1) in (1,2,3))
            img(x.get('image',''))
            a,o,t=x['answer'],x['options'],x['type']
            require(isinstance(a,list) and a and isinstance(o,list) and t in ('single','multi','text','odd','gap','match'),"Укажи правильный ответ")
            pics=x.get('pictures',[])
            require(isinstance(pics,list) and len(pics)<=len(o))
            for p in pics:img(p)
            if t=='match':
                require(2<=len(o)<=10 and len(o)==len(a) and not pics,'Нужно от 2 до 10 пар')
                for group in (o,a):
                    for v in group:txt(v,300)
                    require(len({v.strip().casefold() for v in group})==len(group),'В каждой колонке пары должны быть уникальными')
            elif t in ('text','gap'):
                if t=='gap':require(1<=len(a)<=10 and x['question'].count('___')==len(a),'Для каждого ___ укажи один ответ по порядку')
                require(not o)
                for s in a:txt(s,500)
            else:
                require(2<=len(o)<=10 and all(type(i)==int and 0<=i<len(o) for i in a) and len(set(a))==len(a) and (len(a)==1 if t in ('single','odd') else len(a)>=2),"Проверь варианты и число верных ответов")
                for s in o:txt(s,600)

columns=['Раздел','Тема','Уровень','Тип','Вопрос','Варианты |','Ответы |','Пояснение','ID','Фото вопроса','Фото вариантов |','Дополнительные разделы |']
def spreadsheet(d):
    w=openpyxl.Workbook();s=w.active;s.append(columns);s.freeze_panes='A2'
    for m in d['modules']:
        for x in m['questions']:
            a=x['answer'] if x['type'] in ('text','gap','match') else [str(i+1) for i in x['answer']]
            s.append([m['title'],x.get('topic',''),x.get('level',1),x['type'],x['question'],'|'.join(x['options']),'|'.join(a),x['explanation'],x['id'],x.get('image',''),'|'.join(x.get('pictures',[])),'|'.join(v['title'] for v in d['modules'] if v['id'] in x.get('also',[]))])
            for c in s[s.max_row]:
                if c.data_type=='f':c.data_type='s'
    for c in 'ABCDEFGHIJK':s.column_dimensions[c].width=45 if c in 'EFH' else 20
    f=io.BytesIO();w.save(f)
    return Response(f.getvalue(),media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

def other_sections(d,text):
    names=[k.strip().casefold() for k in text.split('|') if k.strip()]
    ids=[m['id'] for m in d['modules'] if m['title'].strip().casefold() in names]
    require(len(names)==len(ids),'Проверь названия дополнительных разделов')
    return ids

def simple_import(d,rows,target,layout='auto'):
    first=next(rows)
    if layout=='vertical' or (layout=='auto' and str(first[0]).strip().lower()=='вопрос' and not any(first[2:])):
        import itertools
        fields=['вопрос']+['вариант '+str(i) for i in range(1,11)]+['ответ','тема','раздел','пояснение','уровень','дополнительные разделы']
        blocks=[];block={}
        for n,row in enumerate(itertools.chain([first],rows),1):
            require(n<=30000,'Слишком много строк')
            if not any(row):continue
            k=str(row[0]).strip().casefold().rstrip(':')
            if k=='вопрос' and block:blocks.append(block);block={}
            if k=='вариант':k='вариант '+str(1+sum(a.startswith('вариант') for a in block))
            if k in ['правильный ответ','ответы','правильные ответы']:k='ответ'
            require(k in fields and k not in block and not any(row[2:]),f'Строка {n}. Слева укажи поле, справа значение')
            block[k]=row[1]
        if block:blocks.append(block)
        rows=iter([fields]+[[b.get(k) for k in fields] for b in blocks])
    else:
        import itertools
        rows=itertools.chain([first],rows)
    header=[str(v or '').strip().casefold() for v in next(rows)]
    def col(*keys):
        return next((header.index(k) for k in keys if k in header),None)
    question=col('вопрос','текст вопроса')
    correct=col('ответ','ответы','правильный ответ','правильные ответы','верные ответы','верный ответ','ключ')
    opts=col('варианты','варианты ответов')
    indices=[i for i,h in enumerate(header) if re.fullmatch(r'(?:(?:ответ|вариант) *)?(?:[1-9]|10|[а-ияa-j])',h)]
    require(question!=None and correct!=None and (opts!=None or len(indices)>=2),'Нужны столбцы Вопрос, Вариант 1, Вариант 2, Ответ')
    seen={(m['id'],x['question'].strip().casefold()) for m in d['modules'] for x in m['questions']}
    changed=[];skipped=0
    for line,row in enumerate(rows,2):
        require(line<=3001,'До 3000 строк')
        if not any(row):continue
        def get(i):
            return str(row[i]).strip() if i!=None and i<len(row) and row[i]!=None else ''
        def check(ok,msg):
            require(ok,f'Строка {line}. {msg}')
        title=get(col('раздел'))
        matches=[m for m in d['modules'] if (m['title'].strip().casefold()==title.casefold() if title else m['id']==target)]
        check(len(matches)==1,'Выбери раздел или проверь его название')
        m=matches[0];text=get(question)
        check(text,'Отсутствует вопрос')
        key=(m['id'],text.casefold())
        if key in seen:
            skipped+=1
            continue
        seen.add(key)
        o=[v.strip() for v in get(opts).split('|')] if opts!=None else [get(i) for i in indices]
        while o and not o[-1]:o.pop()
        check(2<=len(o)<=10 and all(o) and len(set(o))==len(o),'Нужны 2–10 разных вариантов без пустых ячеек между ними')
        raw=get(correct)
        parts=[raw] if raw in o and not raw.isdigit() else re.split(r'[,;|]+',raw)
        a=[]
        for part in parts:
            v=part.strip()
            if v.isdecimal() and len(v)<=2:j=int(v)-1
            elif v in o:j=o.index(v)
            elif len(v)==1 and v.upper() in 'ABCDEFGHIJ':j='ABCDEFGHIJ'.index(v.upper())
            elif len(v)==1 and v.upper() in 'АБВГДЕЖЗИК':j='АБВГДЕЖЗИК'.index(v.upper())
            else:j=-1
            check(0<=j<len(o) and j not in a,'Укажи номера верных вариантов, например 1;3')
            a.append(j)
        level=get(col('уровень')) or '1'
        check(level in ('1','2','3'),'Уровень от 1 до 3')
        x=dict(id='q'+secrets.token_hex(8),question=text,options=o,answer=a,type='single' if len(a)==1 else 'multi',level=int(level),topic=get(col('тема')),explanation=get(col('пояснение','объяснение')))
        x['also']=other_sections(d,get(col('дополнительные разделы')))
        m['questions'].append(x);changed.append(x['id'])
    check_course(d)
    return dict(modules=d['modules'],count=len(changed),changed=changed,skipped=skipped)

def parse_sheet(d,raw,target=None,layout='auto'):
    line=1
    try:
        f=io.BytesIO(raw)
        with zipfile.ZipFile(f) as z:assert_size=sum(i.file_size for i in z.infolist())
        require(assert_size<12000000,"Слишком большой файл")
        with zipfile.ZipFile(f) as z:
            if 'word/document.xml' in z.namelist():
                from lxml.etree import fromstring, XMLParser
                root=fromstring(z.read("word/document.xml"),XMLParser(resolve_entities=False,no_network=True,load_dtd=False))
                table=root.find('.//{*}tbl')
                require(table is not None,'В Word нужна таблица с заголовками')
                rows=([''.join(t.text or '' for t in cell.iter('{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t')) for cell in tr.findall('{*}tc')] for tr in table.findall('{*}tr'))
                return simple_import(d,rows,target,layout)
        sheet=openpyxl.load_workbook(f,read_only=True,data_only=True,keep_links=False).active
        if list(next(sheet.iter_rows(max_row=1,max_col=8,values_only=True),()))!=columns[:8]:
            return simple_import(d,sheet.iter_rows(max_col=24,values_only=True),target,layout)
        rows=sheet.iter_rows(max_col=12,values_only=True)
        require(list(next(rows))[:8]==columns[:8],"Используй заголовки из экспорта")
        seen=set()
        for line,row in enumerate(rows,2):
            require(line<=3001,"Максимум 3000 строк")
            if not any(row):continue
            title,topic,l,t,question,o,a,e,i,p,ps,extra=[str(v).strip() if v!=None else '' for v in row]
            m,=[m for m in d['modules'] if m['title']==title]
            i=i or 'q'+secrets.token_hex(8)
            if i in seen:raise ValueError()
            seen.add(i)
            for mod in d['modules']:
                mod['questions']=[x for x in mod['questions'] if x['id']!=i]
            answers=[v.strip() for v in a.split('|')]
            m['questions'].append(dict(id=i,also=other_sections(d,extra),topic=topic,level=int(l or 1),type=t,question=question,options=[v.strip() for v in o.split('|')] if o else [],answer=answers if t in ('text','gap','match') else [int(v)-1 for v in answers],explanation=e,image=p,pictures=ps.split('|') if ps else []))
        require(seen,"Нет строк")
        check_course(d)
        return dict(modules=d['modules'],count=len(seen),changed=list(seen),skipped=0)
    except HTTPException:raise
    except Exception:raise HTTPException(400,f"Проверь файл, строка {line}, название раздела и ответы")

@app.post('/api/panel/{op}')
def panel(op:str,r:Request,data:dict):
    h=hashlib.sha256(r.headers.get('authorization','').removeprefix('Bearer ').encode()).hexdigest()
    with db() as q:
        row=q("SELECT login FROM sessions WHERE keyhash=? AND expires>?",h,int(time.time())).fetchone()
        require(row,"Войди в ЗБР заново",401)
        name=row[0];access=role(q,name)
        if op=='access':return dict(role=access)
        require(access in ('admin','owner','editor'),"Нет доступа",403)
        rev,d=course(q)
        if op=='load':
            users=[]
            if access!='editor':
                for login,s in q("SELECT login,progress FROM profiles ORDER BY login").fetchall():
                    st=json.loads(s)
                    users.append(dict(login=login,role=role(q,login),**{k:st.get(k,0) for k in ('xp','answers','correct','examCount')},days=st['days'],modules=st['modules']))
            return dict(rev=rev,course=d,users=users,role=access,login=name,phrases=phrases,ready=bool(os.getenv('ZBR_TOKEN')),sent=q("SELECT COUNT(*) FROM deliveries WHERE status='sent'").fetchone()[0],failed=q("SELECT COUNT(*) FROM deliveries WHERE status='failed'").fetchone()[0])
        if op=='role':
            require(access=='owner' and role(q,data.get('login'))!='owner',"Только владелец назначает роли",403)
            require(data.get('role') in ('student','editor','admin') and q("SELECT 1 FROM profiles WHERE login=?",data['login']).fetchone())
            q("INSERT INTO zbr_roles VALUES (?,?) ON CONFLICT(login) DO UPDATE SET role=excluded.role",data['login'],data['role'])
            return {}
        if op=='export':return spreadsheet(d)
        try:
            if op=='image':
                im=Image.open(io.BytesIO(base64.b64decode(data['file'])),formats=['PNG','JPEG','WEBP'])
                require(im.width*im.height<=16000000,"Слишком большое фото")
                im.thumbnail((1200,1200));f=io.BytesIO();im.save(f,'WEBP',quality=83)
                raw=f.getvalue();i=hashlib.sha256(raw).hexdigest()
                q("INSERT INTO zbr_images VALUES (?,?) ON CONFLICT DO NOTHING",i,raw)
                return dict(url='/api/images/'+i)
            require(rev==data.get('rev'),"Материалы уже изменились. Обнови панель.",409)
            if op=='import':return parse_sheet(d,base64.b64decode(data['file']),data.get('target'),data.get('layout','auto'))
            require(op=='save')
            new=data['course']
            if access=='editor':new=dict(d,modules=new['modules'])
            check_course(new)
            content=json.dumps(new,ensure_ascii=False)
            require(len(content.encode())<1450000,"Курс превышает лимит 1,45 МБ")
            require(q("UPDATE zbr_course SET content=?,rev=rev+1 WHERE id=1 AND rev=?",content,rev).rowcount,"Обнови панель",409)
            return dict(rev=rev+1)
        except HTTPException:raise
        except Exception:raise HTTPException(400,"Проверь формат данных или изображения")
from datetime import datetime,timedelta,timezone
import threading,urllib.request
phrases=Path('web/phrases.txt').read_text(encoding='utf-8').splitlines()
with db() as q:
    q("CREATE TABLE IF NOT EXISTS buddies(login TEXT PRIMARY KEY, code TEXT UNIQUE, partner TEXT, since_day TEXT, opt INTEGER DEFAULT 0, zone INTEGER DEFAULT 720)")
    q("CREATE TABLE IF NOT EXISTS deliveries(login TEXT,day TEXT,slot TEXT,status TEXT,PRIMARY KEY(login,day,slot))")

def team(q,name):
    return q("SELECT code,partner,since_day,opt,zone FROM buddies WHERE login=?",name).fetchone()

def days(q,name):
    return json.loads(q("SELECT progress FROM profiles WHERE login=?",name).fetchone()[0])['days']

@app.post('/api/social/{op}')
def social(op:str,r:Request,data:dict):
    with db() as q:
        h=hashlib.sha256(r.headers.get('authorization','').removeprefix('Bearer ').encode()).hexdigest()
        row=q('SELECT login FROM sessions WHERE keyhash=? AND expires>?',h,int(time.time())).fetchone()
        require(row,'Войди в профиль',401)
        name=row[0]
        q('INSERT INTO buddies(login) VALUES (?) ON CONFLICT DO NOTHING',name)
        code,friend,since,opt,zone=team(q,name)
        now=datetime.now(timezone.utc)
        z=data.get('zone')
        if type(z)==int and -720<=z<=840 and zone!=z:
            q('UPDATE buddies SET zone=? WHERE login=?',z,name)
            zone=z
        if op=='prefs':
            z=data.get('zone')
            require(type(z)==int and -720<=z<=840)
            q('UPDATE buddies SET opt=?,zone=? WHERE login=?',int(data.get('opt') is True),z,name)
        if op=='invite':
            require(q('UPDATE buddies SET code=? WHERE login=? AND partner IS NULL',secrets.token_hex(5),name).rowcount,'Уже есть забег')
        if op=='join':
            key=data.get('code','')
            peer=q('SELECT login FROM buddies WHERE code=? AND partner IS NULL',key).fetchone()
            require(peer and peer[0]!=name,'Проверь код приглашения')
            date=(now+timedelta(minutes=zone)).date().isoformat()
            for a,b in sorted([(peer[0],name),(name,peer[0])]):
                require(q('UPDATE buddies SET partner=?,since_day=?,code=NULL WHERE login=? AND partner IS NULL AND (login=? OR code=?)',b,date,a,name,key).rowcount,'Код использован или уже есть забег',409)
        if op=='leave':
            q('UPDATE buddies SET partner=NULL,code=NULL,since_day=NULL WHERE login=? OR partner=?',name,name)
        code,friend,since,opt,zone=team(q,name)
        today=(now+timedelta(minutes=zone)).date()
        common=0;best=0;mine=theirs=False
        if friend:
            a,b=days(q,name),days(q,friend)
            last=None;chain=0
            for k in sorted(set(a)&set(b)):
                if k<since or k>str(today) or not a[k] or not b[k]:continue
                try:stamp=datetime.fromisoformat(k).date()
                except ValueError:continue
                chain=chain+1 if last and stamp-last==timedelta(days=1) else 1
                last=stamp;best=max(best,chain)
            mine=bool(a.get(str(today)));theirs=bool(b.get(str(today)))
            day=today if mine and theirs else today-timedelta(days=1)
            while str(day)>=since and a.get(str(day)) and b.get(str(day)):
                common+=1;day-=timedelta(days=1)
        return dict(best=best,linked=bool(q('SELECT uid FROM tg_links WHERE login=?',name).fetchone()),code=code,friend=friend,common=common,mine=mine,theirs=theirs,opt=bool(opt),ready=bool(os.getenv('ZBR_TOKEN')))

def dispatch(now,send):
    with db() as q:
        rules=course(q)[1].get('rules',[])
        if not rules:return
        people=q('SELECT b.login,t.uid,b.partner,b.zone,p.progress FROM buddies b JOIN tg_links t ON t.login=b.login JOIN profiles p ON p.login=b.login WHERE b.opt=1').fetchall()
    for name,uid,friend,zone,progress in people:
        local=now+timedelta(minutes=zone)
        date=str(local.date());slot=local.strftime('%H:%M')
        done=bool(json.loads(progress)['days'].get(date))
        for rule in rules:
            case=rule['case']
            if rule['time']!=slot or not {'any':True,'done':done,'miss':not done,'team':friend and not done}[case]:continue
            with db() as q:
                if not q('INSERT INTO deliveries VALUES (?,?,?,?) ON CONFLICT DO NOTHING',name,date,slot,'pending').rowcount:break
            part=0 if 5<=local.hour<12 else 1 if 12<=local.hour<18 else 2 if 18<=local.hour<22 else 3
            base=40+part*2 if case=='team' else 20*int(done)+5*part
            pool=phrases[base:base+(2 if case=='team' else 5)]
            if case=='team':pool+=phrases[48:]
            text=phrases[rule['pick']] if rule['pick']>=0 else secrets.choice(pool)
            try:send(uid,text);status='sent'
            except Exception:status='failed'
            with db() as q:q('UPDATE deliveries SET status=? WHERE login=? AND day=? AND slot=?',status,name,date,slot)
            break

def scheduler():
    token=os.environ['ZBR_TOKEN']
    def send(uid,msg):
        req=urllib.request.Request('https://api.telegram.org/bot'+token+'/sendMessage',json.dumps(dict(chat_id=uid,text=msg)).encode(),{'Content-Type':'application/json'})
        with urllib.request.urlopen(req,timeout=8) as response:
            if not json.load(response)['ok']:raise ValueError()
    while True:
        try:dispatch(datetime.now(timezone.utc),send)
        except Exception:print('Notification cycle failed',flush=True)
        time.sleep(20)
if not test and os.getenv('ZBR_TOKEN'):threading.Thread(target=scheduler,daemon=True).start()
app.mount("/",StaticFiles(directory="web",html=True))
