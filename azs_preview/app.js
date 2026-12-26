"use strict";
(() => {
  const $ = id => document.getElementById(id);
  const sections = ["login-view", "map-view", "quiz-view", "done-view", "admin-view","history-view"];
  let token = "", view = null, pending = null, busy = false, explanation = null;
  let generation = 0;
  const node = (tag, text, cls) => {const e = document.createElement(tag); if (text !== undefined) e.textContent = text; if (cls) e.className = cls; return e;};
  function show(id) { sections.forEach(s => $(s).hidden = s !== id); $("error").hidden = true; }
  function error(message) { $("error").textContent = message; $("error").hidden = false; }
  function logout() { location.reload(); generation++; token = ""; view = pending = explanation = null; busy = false; $("token").value = ""; $("logout").hidden = true; show("login-view"); }
  class ApiError extends Error {constructor(status, detail) {super(typeof detail === "string" ? detail : "Запрос не выполнен"); this.status = status; this.detail = detail;}}
  async function api(path, body) {
    const g = generation;
    const res = await fetch(path, {method: body === undefined ? "GET" : "POST", cache: "no-store", credentials: "omit", headers: {Authorization: `Bearer ${token}`, ...(body === undefined ? {} : {"Content-Type":"application/json"})}, ...(body === undefined ? {} : {body:JSON.stringify(body)})});
    const data = await res.json();
    if (g !== generation) throw new ApiError(0, "Сессия изменена");
    if (!res.ok) throw new ApiError(res.status, data.detail);
    return data;
  }
  function handle(err) {
    if (err instanceof ApiError && err.status === 401) {logout(); error("Сессия истекла или ключ неверен. Введи действующий тестовый ключ."); return;}
    if(err instanceof ApiError && err.status===400){error(err.message);$("error").scrollIntoView();return;}
    if (err instanceof ApiError && err.status === 0) return;
    if (err instanceof ApiError && err.detail?.code === "INSUFFICIENT_QUESTIONS") error("В банке недостаточно вопросов для уровня 10 / 3 / 2.");
    else if (err instanceof ApiError && err.status === 409) error("Состояние изменилось. Вернись на карту и продолжи уровень.");
    else error("Не удалось выполнить запрос. Проверь подключение и повтори.");
  }
  function locked(value) {busy = value; $("logout").disabled = value; $("back").disabled = value; $("check").disabled = value; $("next").disabled = value; $("retry").disabled = value; $("done-back").disabled = value; $("login-form").querySelector("button").disabled = value; $("levels").querySelectorAll("button").forEach(b => b.disabled = value); ["bank-open","admin-back","bank-refresh","bank-sync"].forEach(id=>$(id).disabled=value); $("bank-questions").querySelectorAll("button,select").forEach(el=>{el.disabled=value || el.dataset.stale==="1";});}
  async function run(fn) {if (busy) return; locked(true); $("error").hidden = true; try {await fn();} catch(err) {handle(err);} finally {locked(false);}}
  const uuid = () => crypto.randomUUID();
  function stat(n, title) {const el = node("div",undefined,"stat"); el.append(node("strong",String(n)),node("span",title)); return el;}
  function pages(items, root, size, start, draw) {
    const total=Math.ceil(items.length/size);
    let page=Math.max(0,Math.floor(start/size));
    function paint(){
      const nav=node("div",undefined,"pager");
      const prev=node("button","←","quiet"),next=node("button","→","quiet");
      const pick=node("select");pick.setAttribute("aria-label","Диапазон");
      for(let i=0;i<total;i++)pick.add(new Option((i*size+1)+" – "+Math.min((i+1)*size,items.length),String(i)));
      pick.value=String(page);
      prev.disabled=page===0;next.disabled=page>=total-1;
      prev.onclick=()=>{if(page>0){page--;paint();}};
      next.onclick=()=>{if(page+1<total){page++;paint();}};
      pick.onchange=()=>{page=Number(pick.value);paint();};
      nav.append(prev,pick,next);
      root.replaceChildren(...(total>1?[nav]:[]),...items.slice(page*size,(page+1)*size).map(draw));
    }
    paint();
  }
  async function historyScreen(){
    const data=await api("/api/azs/history");
    const box=$("history-list");box.replaceChildren();
    if(!data.levels.length)box.append(node("p","Начни первый уровень, чтобы увидеть статистику."));
    for(const l of data.levels){
      const row=node("article",undefined,"bank-question");
      row.append(node("strong","Уровень "+l.level_number+" · "+l.mastered+"/15"),
        node("p","С первой попытки: "+l.first_try+" · Ошибок: "+l.mistakes+" · "+l.xp+" XP"));
      box.append(row);
    }
    if(data.review.length)box.append(node("h2","Повторить после завершённых уровней"));
    for(const r of data.review){
      const item=node("details",undefined,"bank-question");
      item.append(node("summary",r.question_text+" · Ошибок: "+r.mistakes),node("p",r.explanation||"Пояснения пока нет."));
      box.append(item);
    }
    show("history-view");
  }
  $("history-open").onclick=()=>run(historyScreen);
  $("history-back").onclick=()=>run(map);
  function setupEditor(course){
    const select=$("section");
    const old=select.value;
    select.replaceChildren(...course.modules.map(m=>new Option(m.title,m.id)));
    if(course.modules.some(m=>m.id===old))select.value=old;
    const list=$("edit-list");
    const choices=()=>["single","odd","multi"].includes($("kind").value);
    const lines=id=>$(id).value.split(/\r?\n/).map(x=>x.trim()).filter(Boolean);
    const hint=()=>{
      $("answer-hint").textContent=choices()?"Номера верных вариантов с единицы, каждый с новой строки":
        $("kind").value==="match"?"Правые части пар по порядку, каждая с новой строки":
        $("kind").value==="gap"?"Для каждого ___ укажи ответ на отдельной строке":"Допустимые ответы, каждый с новой строки";
      $("variants").disabled=["gap","text"].includes($("kind").value);
    };
    $("kind").onchange=hint;
    function populate(){
      const q=course.modules.flatMap(m=>m.questions).find(x=>x.id===list.value);
      $("kind").value=q?.type||"single";hint();
      $("edit-level").value=String(q?.level||1);
      $("topic").value=q?.topic||"";
      $("wording").value=q?.question||"";
      $("variants").value=(q?.options||[]).join("\n");
      $("solutions").value=(q?.answer||[]).map(x=>choices()?x+1:x).join("\n");
      $("why").value=q?.explanation||"";
      $("archive").disabled=!q;
      if(q)select.value=course.modules.find(m=>m.questions.includes(q)).id;
    }
    const search=()=>{
      const term=$("search").value.toLowerCase();
      const items=course.modules.flatMap(m=>m.questions).filter(q=>(q.question+" "+(q.topic||"")).toLowerCase().includes(term));
      list.replaceChildren(new Option("Создать новый вопрос",""),...items.map(q=>new Option(q.question.slice(0,100),q.id)));
      if(term&&items.length)list.selectedIndex=1;
      populate();
    };
    $("search").oninput=search;list.onchange=populate;search();
    async function save(change){
      const result=await api("/api/azs/admin/edit",{revision:course.revision,...change});
      await adminMap();
      $("saved").textContent="Сохранено · Ревизия "+result.revision+(result.count!==undefined?" · Добавлено: "+result.count+" · Пропущено: "+result.skipped:"");
    }
    $("save-question").onclick=()=>run(()=>save({op:"save",id:list.value||null,section:select.value,fields:{
      question:$("wording").value.trim(),topic:$("topic").value.trim(),explanation:$("why").value.trim(),
      type:$("kind").value,level:Number($("edit-level").value),options:$("variants").disabled?[]:lines("variants"),
      answer:lines("solutions").map(v=>choices()?Number(v)-1:v)}}));
    $("archive").onclick=()=>{if(list.value&&confirm("Убрать выбранный вопрос из новых заданий?"))run(()=>save({op:"archive",id:list.value}));};
    $("new-section").onclick=()=>{const title=prompt("Название нового раздела");if(title)run(()=>save({op:"section",title}));};
    $("import").onclick=()=>run(async()=>{
      const file=$("document").files[0];
      if(!file||file.size>1000000){error("Выбери DOCX или XLSX до 1 МБ");return;}
      const bytes=new Uint8Array(await file.arrayBuffer());let binary="";
      for(let i=0;i<bytes.length;i+=8192)binary+=String.fromCharCode(...bytes.subarray(i,i+8192));
      const change={op:"import",section:select.value,file:btoa(binary)};
      const summary=await api("/api/azs/admin/edit",{revision:course.revision,...change,preview:true});
      if(confirm("Добавить вопросов: "+summary.count+"? Дубликатов пропущено: "+summary.skipped))await save(change);
    });
  }
  async function map() {
    const [data, stats] = await Promise.all([api("/api/azs/levels"), api("/api/azs/progress")]);
    pending = explanation = view = null;
    $("stats").replaceChildren(stat(stats.verified_xp,"Подтверждённый XP"), stat(data.levels.filter(l=>l.status==="passed").length,"Уровней освоено"),stat(stats.current_correct_streak,"Серия ответов"));
    $("bank-open").hidden = !data.can_manage_bank;
    $("bank-notice").hidden = data.content_ready;
    if (!data.content_ready) $("bank-notice").textContent = data.bank_fresh ? `Пока недостаточно вопросов: лёгких ${data.bank_available[1]}/10, средних ${data.bank_available[2]}/3, сложных ${data.bank_available[3]}/2.` : "Банк вопросов ожидает синхронизации. Новые уровни временно недоступны.";
    $("map-count").textContent = `Подготовлено уровней: ${data.levels.length} из ${data.max_levels}`;
    const labels = {passed:"Освоен · 15/15",available:data.content_ready?"Готов к прохождению":"Ожидает банк вопросов",in_progress:"В процессе",locked:"Откроется после предыдущего",disabled:"Ещё не подготовлен"};
    pages(data.levels,$("levels"),20,data.levels.findIndex(l=>l.can_resume||l.status==="available"),l=>{
      const row = node("article",undefined,"level"); row.dataset.state = l.status;
      const number = node("div",l.status==="passed"?"✓":String(l.level_number),"level-number");
      const info = node("div",undefined,"level-info"); info.append(node("strong",l.title),node("span",labels[l.status]||"Недоступен")); row.append(number,info);
      if(l.can_start || l.can_resume || l.status==="passed") {
        const button = node("button",l.can_resume?"Продолжить":l.can_start?"Начать":"Результат","primary level-action"); button.type="button";
        button.addEventListener("click",()=>run(async()=>{
          const next = l.can_start ? await api(`/api/azs/levels/${l.level_number}/attempts`,{request_id:uuid()}) : await api(`/api/azs/attempts/${l.attempt_id}`);
          render(next);
        })); row.append(button);
      } return row;
    }); show("map-view"); $("logout").hidden = false;
  }
  async function adminMap() {
    const data=await api("/api/azs/admin/bank");
    $("saved").textContent="";
    $("editor").hidden=!data.fresh;
    if(data.fresh){
      const source=await api("/api/azs/admin/course");
      if(source.revision!==data.revision)throw new ApiError(409,"Refresh");
      setupEditor(source);
    }
    $("bank-rev").textContent=`Ревизия курса ${data.revision} · Ревизия банка ${data.bank_revision}`;
    $("bank-counts").replaceChildren(...[1,2,3].map((n)=>stat(`${data.counts[n]} / ${data.required[n]}`, ["","Лёгкие","Средние","Сложные"][n])));
    $("bank-status").className="bank-notice"+(data.content_ready?" ready":"");
    $("bank-status").textContent=!data.fresh?"Курс изменился. Синхронизируй банк перед редактированием.":data.content_ready?"Банк готов: достаточно вопросов всех трёх уровней сложности.":`Не хватает: лёгких ${data.deficit[1]}, средних ${data.deficit[2]}, сложных ${data.deficit[3]}. Новые уровни пока недоступны.`;
    $("bank-sync").hidden=data.fresh;
    $("bank-sync").onclick=()=>run(async()=>{await api("/api/azs/admin/bank/sync",{revision:data.revision});await adminMap();});
    $("bank-questions").replaceChildren(...data.questions.map(q=>{
      const card=node("article",undefined,"bank-question");
      card.append(node("h3",q.question_text),node("p",`${q.section} · ${q.kind} · Версия ${q.current_version}`));
      const controls=node("div",undefined,"bank-controls"), select=node("select");
      ["Лёгкий","Средний","Сложный"].forEach((label,i)=>{const option=node("option",label);option.value=String(i+1);select.append(option);});
      select.value=String(q.difficulty);select.dataset.stale=data.fresh?"0":"1";
      const button=node("button","Сохранить","primary");button.type="button";button.dataset.stale=select.dataset.stale;
      button.onclick=()=>run(async()=>{await api("/api/azs/admin/bank/difficulty",{revision:data.revision,question_id:q.id,difficulty:Number(select.value)});await adminMap();});
      controls.append(field("Сложность",select),button);card.append(controls);return card;
    })); show("admin-view");
  }
  $("bank-open").addEventListener("click",()=>run(adminMap));
  $("bank-refresh").addEventListener("click",()=>run(adminMap));
  $("admin-back").addEventListener("click",()=>run(map));
  function setProgress(value,total=15) {$("progress").setAttribute("aria-valuenow",String(value)); $("progress-fill").style.width=`${100*value/total}%`; $("progress-label").textContent=`${value} / ${total}`;}
  function field(label, input) {const el = node("label",undefined,"field"); el.append(node("span",label),input); return el;}
  function textInput() {const el=node("input");el.type="text"; el.maxLength=500;el.required=true;el.autocomplete="off";return el;}
  function render(next) {
    view=next; pending=explanation=null; $("next").hidden=$("retry").hidden=$("feedback").hidden=true; $("check").hidden=false; $("answers").disabled=false;
    if (next.status==="completed") {$("earned").textContent=`+${next.attempt_xp} XP за уровень`;show("done-view");return;}
    if(next.status!=="active" || next.mode!=="level" || !next.question) throw new Error("Invalid attempt");
    const q=next.question; $("level-label").textContent=`Уровень ${next.level.level_number}`; setProgress(next.correct_count,next.total); $("attempt-label").textContent=`Вопрос ${q.ordinal} из ${next.total} · Попытка ${next.try_number}`;
    $("difficulty").textContent=["","Лёгкий вопрос","Средний вопрос","Сложный вопрос"][q.difficulty]||"Вопрос"; $("question").textContent=q.question_text;
    const fields=$("answer-fields"); fields.replaceChildren();
    const instruction={single:"Выбери один ответ",multi:"Выбери все верные ответы",odd:"Найди лишнее",text:"Введи ответ",gap:"Заполни пропуски по порядку",match:"Подбери пару для каждой строки"};
    $("answer-instruction").textContent=instruction[q.kind]||"Ответ";
    if(["single","multi","odd"].includes(q.kind)) q.options.forEach((value,i)=>{const label=node("label",undefined,"option");const input=node("input");input.name="choice";input.type=q.kind==="multi"?"checkbox":"radio";input.value=String(i);if(q.kind!=="multi") input.required=true;label.append(input,node("span",String(value)));fields.append(label);});
    else if (q.kind==="text") fields.append(field("Твой ответ",textInput()));
    else if (q.kind==="gap") {const n=q.question_text.split("___").length-1;if(n<1)throw new Error("Invalid gap");for(let i=0;i<n;i++)fields.append(field(`Пропуск ${i+1}`,textInput()));}
    else if (q.kind==="match") q.options.forEach(value=>{const select=node("select");select.required=true;const empty=node("option","Выбери пару");empty.value="";select.append(empty);q.match_options.forEach(v=>{const option=node("option",String(v));option.value=String(v);select.append(option);});fields.append(field(String(value),select));});
    else throw new Error("Unsupported question");
    show("quiz-view"); $("question").focus();
  }
  function readAnswer() {
    const q=view.question;
    if(["single","multi","odd"].includes(q.kind)) {const answer=[...$("answer-fields").querySelectorAll("input:checked")].map(e=>Number(e.value));if(!answer.length)throw new Error("Выбери ответ.");return answer;}
    const values=[...$("answer-fields").querySelectorAll("input,select")].map(e=>e.value.trim());
    if(values.some(v=>!v))throw new Error("Заполни все ответы.");
    if(q.kind==="match"&&new Set(values).size!==values.length)throw new Error("Каждая пара должна быть использована один раз.");
    return q.kind==="text"?values[0]:values;
  }
  const path = () => `/api/azs/attempts/${view.attempt_id}`;
  async function submitPending() {
    $("answers").disabled=true;$("check").hidden=true;$("retry").hidden=true;
    try {
      const result=await api(`${path()}/answers`,pending); pending=null;
      explanation=result; setProgress(result.mastered,result.total);
      $("feedback").className="feedback"+(result.correct?"":" bad");
      $("feedback").textContent=result.correct ? `Верно!${result.explanation?`\n${result.explanation}`:""}` : "Пока неверно. Этот же вопрос нужно решить правильно.";
      $("feedback").hidden=false; $("next").textContent=result.passed?"Завершить уровень":result.correct?"Следующий вопрос":"Попробовать ещё раз";$("next").hidden=false;
    } catch(err) {
      if(err instanceof ApiError && err.status===400) {pending=null;$("answers").disabled=false;$("check").hidden=false;error("Проверь формат ответа и попробуй снова.");return;}
      if(err instanceof ApiError && err.status===409) {pending=null;$("retry").hidden=true;throw err;}
      $("retry").hidden=false;throw err;
    }
  }
  $("login-form").addEventListener("submit",e=>{e.preventDefault();run(async()=>{token=$("token").value.trim();$("token").value="";await map();});});
  $("logout").addEventListener("click",logout);
  $("back").addEventListener("click",()=>run(map)); $("done-back").addEventListener("click",()=>run(map));
  $("answer-form").addEventListener("submit",e=>{e.preventDefault();if(busy||pending||explanation||!view?.question)return;let answer;try{answer=readAnswer();}catch(err){error(err.message);return;}pending={ordinal:view.question.ordinal,answer,submission_id:uuid()};run(submitPending);});
  $("retry").addEventListener("click",()=>{if(pending)run(submitPending);});
  $("next").addEventListener("click",()=>run(async()=>{const next=await api(path());render(next);}));
})();
