import os,base64
os.environ['ZBR_OWNER_ID']='123456'
from verify import *
import server
t=api('login',a)['token']
api('panel/load',code=401)
api('panel/load',{},t,403)
with server.db() as q:q("INSERT INTO tg_links VALUES (?,?)",123456,'student')
p=api('panel/load',{},t)
assert p['role']=='owner'
api('panel/save',p,t)
api('panel/save',p,t,409)
headers={'Authorization':'Bearer '+t}
raw=c.post('/api/panel/export',json={},headers=headers).content
r=api('panel/import',dict(rev=1,file=base64.b64encode(raw).decode()),t)
assert r['count']==36
url=api('panel/image',dict(file=base64.b64encode(open('web/assets/icon.png','rb').read()).decode()),t)['url']
assert c.get(url).content[:4]==b'RIFF'
e=api('register',dict(login='other',password=a['password'],state=s))['token']
api('panel/role',dict(login='other',role='editor'),t)
ed=api('panel/load',{},e)
assert ed['users']==[]
api('panel/role',dict(login='other',role='admin'),e,403)
ed['course']['notice']['text']='blocked'
api('panel/save',ed,e)
assert not api('panel/load',{},t)['course']['notice']['text']
assert api('me',{},t)['state']==s
print('Panel OK')
