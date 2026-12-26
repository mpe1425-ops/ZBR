"""Optional UI regression with intercepted deterministic API, no DB or real credentials.
Run from the repo root: python tools/test_preview_browser.py
Requires Playwright and Chromium (set AZS_TEST_CHROMIUM to a system executable if needed).
"""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.request import urlopen

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tools.seed_preview import preview_course
from azs_attempts import check_answer
from playwright.sync_api import sync_playwright, expect


def main():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0)); port=sock.getsockname()[1]
    url=f"http://127.0.0.1:{port}"
    env={**os.environ,"AZS_PREVIEW_ENABLED":"1","AZS_PRACTICE_ENABLED":"1"}
    env.pop("AZS_DATABASE_URL",None)
    process=subprocess.Popen([sys.executable,"-m","uvicorn","azs_attempts:app","--host","127.0.0.1","--port",str(port),"--log-level","warning"],cwd=ROOT,env=env)
    try:
        for _ in range(50):
            try:
                urlopen(url+"/azs-preview/",timeout=1).close();break
            except OSError: time.sleep(.1)
        else: raise RuntimeError("Preview did not start")
        questions=preview_course()["modules"][0]["questions"]
        state=dict(started=False,mastered=0,tries=1,replays={},lost=False)
        aid="00000000-0000-4000-8000-000000000001"
        def view():
            q=questions[state["mastered"]] if state["mastered"]<15 else None
            public={"ordinal":state["mastered"]+1,"question_id":q["id"],"question_version":1,"difficulty":q["level"],"question_text":q["question"],"kind":q["type"],"options":q["options"],"match_options":list(reversed(q["answer"])) if q["type"]=="match" else []} if q else None
            return dict(attempt_id=aid,mode="level",status="active" if q else "completed",total=15,answered=state["mastered"],correct_count=state["mastered"],attempt_xp=0 if q else 155,question=public,try_number=state["tries"],level=dict(level_number=1,required_correct=15,passed=not q))
        def route(r):
            assert r.request.headers.get("authorization")=="Bearer "+"a"*43
            path=r.request.url.split("/api/azs/",1)[1]
            if path=="levels":
                done=state["mastered"]==15
                data=dict(max_levels=1000,question_mix={1:10,2:3,3:2},bank_available={1:10,2:3,3:2},bank_fresh=True,content_ready=True,levels=[dict(level_number=1,title="Уровень 1",status="passed" if done else "in_progress" if state["started"] else "available",can_start=not state["started"],can_resume=state["started"] and not done,attempt_id=aid if state["started"] else None),dict(level_number=2,title="Уровень 2",status="available" if done else "locked",can_start=done,can_resume=False,attempt_id=None),dict(level_number=3,title="Уровень 3",status="locked",can_start=False,can_resume=False,attempt_id=None)])
            elif path=="progress": data=dict(verified_xp=155 if state["mastered"]==15 else 0,current_correct_streak=state["mastered"])
            elif path=="levels/1/attempts": state["started"]=True;data=view()
            elif path==f"attempts/{aid}": data=view()
            elif path==f"attempts/{aid}/answers":
                body=r.request.post_data_json; ident=body["submission_id"]
                if ident in state["replays"]:
                    oldbody,data=state["replays"][ident];assert oldbody==body
                else:
                    q=questions[state["mastered"]]; assert body["ordinal"]==state["mastered"]+1
                    correct=check_answer(q["type"],q["options"],q["answer"],body["answer"],q["answer"])
                    if correct:state["mastered"]+=1;state["tries"]=1
                    else:state["tries"]+=1
                    data=dict(correct=correct,mastered=state["mastered"],total=15,passed=state["mastered"]==15,repeat=not correct)
                    if correct:data["explanation"]=q["explanation"]
                    state["replays"][ident]=(body,data)
                    if not state["lost"]:state["lost"]=True;r.abort();return
            else:raise AssertionError(path)
            r.fulfill(status=200,content_type="application/json",body=json.dumps(data,ensure_ascii=False))
        with sync_playwright() as p:
            launch={"headless":True,"args":["--no-sandbox"]}
            if os.environ.get("AZS_TEST_CHROMIUM"): launch["executable_path"]=os.environ["AZS_TEST_CHROMIUM"]
            browser=p.chromium.launch(**launch)
            page=browser.new_page(viewport={"width":390,"height":844})
            page_errors=[]; page.on("pageerror",lambda e:page_errors.append(str(e)))
            page.route("**/api/azs/**",route)
            page.goto(url+"/azs-preview/")
            page.locator("#token").fill("a"*43); page.get_by_role("button",name="Открыть карту").click()
            expect(page.locator(".level[data-state=locked]")).to_have_count(2)
            page.get_by_role("button",name="Начать").click()
            expect(page.locator("#progress-label")).to_have_text("0 / 15")
            page.locator("input[value='0']").check();page.locator("#check").click()
            expect(page.locator("#retry")).to_be_visible();page.locator("#retry").click()
            expect(page.locator("#feedback")).to_contain_text("Пока неверно")
            expect(page.locator("#progress-label")).to_have_text("0 / 15")
            page.locator("#next").click();expect(page.locator("#attempt-label")).to_contain_text("Попытка 2")
            expect(page.locator("#question")).to_have_text(questions[0]["question"])
            assert len(state["replays"])==1
            for i,q in enumerate(questions):
                expect(page.locator("#question")).to_have_text(q["question"])
                if q["type"] in ("single","multi","odd"):
                    for v in q["answer"]:page.locator(f"input[value='{v}']").check()
                elif q["type"]=="text":page.locator("#answer-fields input").fill(q["answer"][0])
                elif q["type"]=="gap":
                    for j,v in enumerate(q["answer"]):page.locator("#answer-fields input").nth(j).fill(v)
                elif q["type"]=="match":
                    for j,v in enumerate(q["answer"]):page.locator("#answer-fields select").nth(j).select_option(v)
                page.locator("#check").click();expect(page.locator("#feedback")).to_contain_text("Верно!")
                expect(page.locator("#progress-label")).to_have_text(f"{i+1} / 15")
                if i==4:
                    page.locator("#back").click();page.get_by_role("button",name="Продолжить").click()
                    continue
                page.locator("#next").click()
            expect(page.locator("#done-view")).to_be_visible();expect(page.locator("#earned")).to_have_text("+155 XP за уровень")
            page.locator("#done-back").click();expect(page.locator(".level[data-state=passed]")).to_have_count(1);expect(page.locator(".level[data-state=available]")).to_have_count(1)
            assert len(state["replays"])==16
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert not page_errors,page_errors
            assert page.evaluate("localStorage.length + sessionStorage.length")==0
            browser.close()
        print("PREVIEW_BROWSER_OK")
    finally:
        process.terminate();process.wait(timeout=10)

if __name__=="__main__":main()
