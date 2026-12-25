from test_quiz2 import *
from datetime import datetime,timezone,timedelta
assert len(set(server.phrases))==50
p=api('panel/load',{},t)
for ext in ('docx','xlsx'):
 payload=dict(rev=p['rev'],target='social',file=base64.b64encode(open('web/vertical.'+ext,'rb').read()).decode())
 r=api('panel/import',payload,t)
 assert r['count']==2
 assert [x['answer'] for x in r['modules'][2]['questions'][-2:]]==[[0],[0,2]]
d=p['course'];x=d['modules'][0]['questions'][0];x['also']=['social']
d['rules']=[dict(time='22:00',case='miss',pick=-1),dict(time='22:01',case='done',pick=-1),dict(time='22:02',case='team',pick=-1)]
api('panel/save',p,t)
assert c.get('/questions.js').text.count('"id": "'+x['id']+'"')==2
assert api('panel/load',{},t)['course']['modules'][0]['questions'][0]['also']==['social']
key=api('social/invite',{},t)['code']
api('social/join',dict(code=key),t,400)
assert api('social/join',dict(code=key),e)['friend']=='student'
api('social/join',dict(code=key),e,400)
sent=[]
def send(uid,text):sent.append(text)
now=datetime.now(timezone.utc).replace(hour=10,minute=0)
server.dispatch(now,send);assert not sent
api('social/prefs',dict(opt=True,zone=720),t)
for minute in [0,0,1,2]:server.dispatch(now+timedelta(minutes=minute),send)
assert len(sent)==2 and sent[0] in server.phrases[15:20] and sent[1] in server.phrases[40:]
date=(datetime.now(timezone.utc)+timedelta(hours=12)).date()
with server.db() as q:
 s['days']={str(date):1,str((now+timedelta(hours=12)).date()):1}
 q('UPDATE profiles SET progress=?',server.json.dumps(s))
assert api('social/status',{},e)['common']==1
server.dispatch(now+timedelta(minutes=1),send)
assert len(sent)==3 and sent[-1] in server.phrases[35:40]
api('social/leave',{},e)
assert not api('social/status',{},t)['friend']
print('Vertical import, shared questions, teams, opt-in and schedules OK')
