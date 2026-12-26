"""Restricted staging course edits, one source revision per transaction."""
import io
import json
import re
import secrets
import zipfile
import base64

from azs_bank_admin import (BankError, BankConflict, lock_source, state_row,
                            same_source, sync_locked, validate_course)


def require(ok, message):
    if not ok:
        raise BankError(message)


def check_course(course):
    validate_course(course, 0)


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

def import_rows(raw):
    require(0 < len(raw) <= 1000000, 'Лимит файла 1 МБ')
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        require(len(archive.infolist()) <= 500 and sum(i.file_size for i in archive.infolist()) < 12000000,
                'Слишком большой документ')
        if 'word/document.xml' in archive.namelist():
            from lxml.etree import fromstring, XMLParser
            root = fromstring(archive.read('word/document.xml'), parser=XMLParser(resolve_entities=False,no_network=True,load_dtd=False))
            table = root.find('.//{*}tbl')
            require(table is not None, 'Не найдена таблица Word')
            return [[''.join(t.text or '' for t in cell.findall('.//{*}t'))
                     for cell in row.findall('{*}tc')] for row in table.findall('{*}tr')]
        require('xl/workbook.xml' in archive.namelist(), 'Нужен DOCX или XLSX')
    import openpyxl
    book = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True, keep_links=False)
    try:
        require(book.active.max_row is not None and book.active.max_row <= 30000 and
                book.active.max_column <= 24, 'До 24 столбцов и 30000 строк')
        return list(book.active.iter_rows(values_only=True))
    finally:
        book.close()


def apply_edit(course, data):
    modules = course['modules']
    op = data.get('op')
    section = next((m for m in modules if m['id'] == data.get('section')), None)
    if op == 'section':
        title = data.get('title')
        require(isinstance(title,str) and 0 < len(title.strip()) <= 100, 'Проверь название')
        require(all(m['title'].strip().casefold()!=title.strip().casefold() for m in modules),
                'Такой раздел уже существует')
        modules.append(dict(id='s'+secrets.token_hex(8),title=title.strip(),description='',
                            symbol='A',theme='sage',questions=[]))
    elif op == 'import':
        require(section is not None, 'Выбери раздел')
        try:
            rows = import_rows(base64.b64decode(data['file'],validate=True))
            result = simple_import(course,iter(rows),section['id'])
        except BankError:
            raise
        except Exception as exc:
            raise BankError('Проверь формат документа и заголовки таблицы') from exc
        return {k:result[k] for k in ('count','skipped')}
    elif op in ('save','archive'):
        qid = data.get('id')
        found = next(((m,q) for m in modules for q in m['questions'] if q['id']==qid),None)
        require(qid is None or found is not None, 'Вопрос не найден')
        if op == 'archive':
            require(found is not None, 'Вопрос не найден')
            found[0]['questions'].remove(found[1])
        else:
            require(section is not None, 'Выбери раздел')
            fields = data.get('fields')
            require(isinstance(fields,dict) and set(fields)=={'question','answer','options','level','type','explanation','topic'},
                    'Проверь поля вопроса')
            if found:
                old,q = found
                if old is not section:
                    old['questions'].remove(q)
                    section['questions'].append(q)
                    q['also']=[x for x in q.get('also',[]) if x!=section['id']]
            else:
                q = {'id':'q'+secrets.token_hex(8)}
                section['questions'].append(q)
            q.update(fields)
    else:
        raise BankError('Неизвестная операция')
    return {}


def edit(conn,data):
    source = lock_source(conn,data.get('revision'))
    if not same_source(source,state_row(conn)):
        raise BankConflict('Обнови банк')
    course=json.loads(source['content'])
    result=apply_edit(course,data)
    validate_course(course,source['rev'])
    content=json.dumps(course,ensure_ascii=False,allow_nan=False)
    require(len(content.encode())<1450000,'Курс превышает 1,45 МБ')
    if course==json.loads(source['content']) or data.get('preview') is True:
        return dict(result,revision=source['rev'],changed=False)
    updated=conn.execute('UPDATE zbr_web.zbr_course SET rev=rev+1,content=%s WHERE id=1 AND rev=%s RETURNING rev,content',
                         (content,source['rev'])).fetchone()
    if not updated:
        raise BankConflict('Обнови банк')
    return {**result,**sync_locked(conn,updated)}
