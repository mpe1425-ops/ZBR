import os
os.environ['ZBR_BOT_ID']='123456789'
from verify import *
import server, time, json,base64
from urllib.parse import urlencode
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
priv=Ed25519PrivateKey.generate()
server.telegram_key=priv.public_key()
def launch(uid,age=0):
    d=dict(user=json.dumps(dict(id=uid,first_name='Test')),auth_date=str(int(time.time())-age),query_id=os.urandom(8).hex())
    raw=server.bot_id+':WebAppData\n'+'\n'.join(k+'='+d[k] for k in sorted(d))
    d['signature']=base64.urlsafe_b64encode(priv.sign(raw.encode())).decode().rstrip('=')
    return dict(initData=urlencode(d))
d=launch(777)
api('telegram',launch(777,600),code=401)
api('telegram',dict(initData=d['initData'].replace('Test','Fake')),code=401)
ticket=api('telegram',d)['ticket']
api('telegram',d,code=409)
api('login',dict(a,ticket=ticket,password='wrong-password'),code=401)
assert api('login',dict(a,ticket=ticket))['state']==s
assert api('telegram',launch(777))['state']==s
ticket=api('telegram',launch(888))['ticket']
api('login',dict(a,ticket=ticket),code=409)
api('register',dict(a,login='second',state=s,ticket=ticket))
assert api('telegram',launch(888))['login']=='second'
print('Telegram OK')
