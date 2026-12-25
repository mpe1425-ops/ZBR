import os,tempfile
os.environ['ZBR_TEST_DB']=tempfile.mktemp()
from server import app
from fastapi.testclient import TestClient
c=TestClient(app)
s=dict(version=1,xp=0,answers=0,correct=0,days={},modules={},errors=[],settings=dict(dailyGoal=1,tone="ironic",reminders=False,reminderTime="19:00"))
def api(action,d={},t='',code=200):
    r=c.post('/api/'+action,json=d,headers={'Authorization':'Bearer '+t})
    assert r.status_code==code,r.text
    return r.json()
a=dict(login="student",password="test-example-only")
p=api("register",dict(**a,state=s))
t=p["token"]
api('register',dict(**a,state=s),code=409)
api('login',dict(a,password="incorrect-example"),code=401)
api('me',code=401)
s.update(xp=35,answers=3,correct=3,modules={'general':dict(best=100,completed=1)})
api('save',dict(state=s,rev=0),t)
api('save',dict(state=s,rev=0),t,409)
assert api("login",a)["state"]==s
api("logout",{},t)
api("me",{},t,401)
assert c.get('/health').json()['database']
assert c.get('/').status_code==200
print('API OK')
