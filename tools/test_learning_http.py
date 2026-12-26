"""Live HTTP checks; test credentials are read from stdin, never argv."""
import json
import sys
import urllib.request
import urllib.error
from uuid import uuid4

admin,teacher,student=sys.stdin.read().splitlines()
BASE="http://127.0.0.1:18080"


def call(key,path,body=None,status=200):
    req=urllib.request.Request(BASE+path,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization":"Bearer "+key,"Content-Type":"application/json"} if key else {})
    try:
        with urllib.request.urlopen(req,timeout=15) as result:
            assert result.status==status,(path,result.status,status)
            return json.load(result)
    except urllib.error.HTTPError as error:
        assert error.code==status,(path,error.code,status)
        return None


assert call("", "/api/azs/me",status=401) is None
a=call(admin,"/api/azs/me")
t=call(teacher,"/api/azs/me")
s=call(student,"/api/azs/me")
assert (a["role"],t["role"],s["role"])==("admin","teacher","student")
assert all(len(p["daily"])==14 and p["verified"]["verified_xp"]==0 for p in (a,t,s))
assert s["groups"][0]["title"]=="Демо-группа" and s["stats"]["first_accuracy"] is None
assert call(student,"/api/azs/review")=={"total":0,"items":[]}
call(student,"/api/azs/review/preview-1/1",status=404)
call(student,"/api/azs/review/preview-1/1",dict(submission_id=str(uuid4()),answer=[1]),status=404)
groups=call(teacher,"/api/azs/teaching")
assert not groups["can_manage"] and len(groups["groups"])==1
gid=groups["groups"][0]["id"]
detail=call(teacher,"/api/azs/teaching/"+gid)
assert detail["members"]==1 and detail["learners"][0]["login"]=="preview-learner"
call(teacher,"/api/azs/teaching/"+str(uuid4()),status=404)
call(student,"/api/azs/teaching/"+gid,status=403)
call(student,"/api/azs/teaching",status=403)
for key in (student,teacher):
    call(key,"/api/azs/manage/accounts",status=403)
    call(key,"/api/azs/manage/role",dict(login="preview-learner",role="editor"),status=403)
    call(key,"/api/azs/manage/member",dict(group_id=gid,login="preview-learner",member=False),status=403)
    call(key,"/api/azs/admin/course",status=403)
assert len(call(admin,"/api/azs/manage/accounts")["accounts"])==4
assert call(admin,"/api/azs/teaching")["can_manage"]
assert call(admin,"/api/azs/manage/member",dict(group_id=gid,login="preview-learner",member=True))["member"]
assert call(admin,"/api/azs/levels")["can_manage_bank"]
assert call(teacher,"/api/azs/levels")["can_teach"]
assert not call(student,"/api/azs/levels")["can_teach"]
assert len(call(student,"/api/azs/levels")["levels"])==1000
assert call(admin,"/api/azs/history")=={"levels":[],"review":[]}
bank=call(admin,"/api/azs/admin/bank")
assert bank["fresh"] and bank["content_ready"] and len(bank["questions"])==15
assert all("answer_key" not in q and "answer" not in q for q in bank["questions"])
assert call(admin,"/api/azs/admin/bank/difficulty",{"revision":1,"question_id":"preview-1","difficulty":1})=={"revision":1,"new_versions":0,"changed":False}
print("LEARNING_HTTP_OK")
print("LEARNING_ACCESS_CONTROL_OK")
assert call(student,"/api/azs/studio")["dates"]==[]
call(student,"/api/azs/report/"+gid,status=403)
import base64,io,openpyxl
sheet_data=base64.b64decode(call(teacher,"/api/azs/report/"+gid)["file"],validate=True)
book=openpyxl.load_workbook(io.BytesIO(sheet_data),read_only=True)
assert book.sheetnames==["Ученики","Динамика","Темы","Задания"]
assert book.worksheets[0]["A2"].value=="preview-learner"
book.close()
print("EXCEL_HTTP_OK")
task=dict(group=gid,login="preview-learner",task="Повтори материал первого уровня")
call(student,"/api/azs/tasks",task,status=403)
call(teacher,"/api/azs/tasks",{**task,"login":"preview-outsider"},status=404)
tid=call(teacher,"/api/azs/tasks",task)["id"]
assert call(student,"/api/azs/studio")["tasks"][0]["id"]==tid
call(teacher,"/api/azs/tasks/"+tid+"/done",{},status=404)
print("STUDIO_HTTP_OK")
