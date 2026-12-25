from test_panel import *
import copy
for ext in ('docx','xlsx'):
 payload=dict(rev=2,target='general',file=base64.b64encode(open('web/questions.'+ext,'rb').read()).decode())
 r=api('panel/import',payload,t)
 assert r['count']==2
 assert [x['answer'] for x in r['modules'][0]['questions'][-2:]]==[[1],[0,2]]
 d=copy.deepcopy(server.initial);d['modules']=r['modules']
 assert server.parse_sheet(d,base64.b64decode(payload['file']),'general')['skipped']==2
for kind,question,o,answers in [('gap','___ и ___',[],['А','Б']),('match','Пары',['В','Г'],['Д','Е']),('odd','Лишнее',['А','Б','В'],[2])]:
 d['modules'][0]['questions'].append(dict(type=kind,id=kind,question=question,options=o,answer=answers,explanation=''))
api('panel/save',dict(rev=2,course=d),t)
out=c.post('/api/panel/export',json={},headers=headers).content
r=api('panel/import',dict(rev=3,file=base64.b64encode(out).decode()),t)
assert [x['answer'] for x in r['modules'][0]['questions'][-3:]]==[['А','Б'],['Д','Е'],[2]]
d['modules'][0]['questions'][-3]['answer']=['А']
api('panel/save',dict(rev=3,course=d),t,400)
print('Word, Excel, duplicates, 6 types, validation OK')
