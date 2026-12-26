"use strict";
(() => {
  const $ = id => document.getElementById(id);
  const sections = ["login-view", "map-view", "quiz-view", "done-view"];
  let token = "", view = null, pending = null, busy = false, explanation = null;
  let generation = 0;
  const node = (tag, text, cls) => {const e = document.createElement(tag); if (text !== undefined) e.textContent = text; if (cls) e.className = cls; return e;};
  function show(id) { sections.forEach(s => $(s).hidden = s !== id); $("error").hidden = true; }
  function error(message) { $("error").textContent = message; $("error").hidden = false; }
  function logout() { generation++; token = ""; view = pending = explanation = null; busy = false; $("token").value = ""; $("logout").hidden = true; show("login-view"); }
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
    if (err instanceof ApiError && err.status === 0) return;
    if (err instanceof ApiError && err.detail?.code === "INSUFFICIENT_QUESTIONS") error("В банке недостаточно вопросов для уровня 10 / 3 / 2.");
    else if (err instanceof ApiError && err.status === 409) error("Состояние изменилось. Вернись на карту и продолжи уровень.");
    else error("Не удалось выполнить запрос. Проверь подключение и повтори.");
  }
  function locked(value) {busy = value; $("logout").disabled = value; $("back").disabled = value; $("check").disabled = value; $("next").disabled = value; $("retry").disabled = value; $("done-back").disabled = value; $("login-form").querySelector("button").disabled = value; $("levels").querySelectorAll("button").forEach(b => b.disabled = value);}
  async function run(fn) {if (busy) return; locked(true); $("error").hidden = true; try {await fn();} catch(err) {handle(err);} finally {locked(false);}}
  const uuid = () => crypto.randomUUID();
  function stat(n, title) {const el = node("div",undefined,"stat"); el.append(node("strong",String(n)),node("span",title)); return el;}
  async function map() {
    const [data, stats] = await Promise.all([api("/api/azs/levels"), api("/api/azs/progress")]);
    pending = explanation = view = null;
    $("stats").replaceChildren(stat(stats.verified_xp,"Подтверждённый XP"), stat(data.levels.filter(l=>l.status==="passed").length,"Уровней освоено"),stat(stats.current_correct_streak,"Серия ответов"));
    $("bank-notice").hidden = data.content_ready;
    if (!data.content_ready) $("bank-notice").textContent = data.bank_fresh ? `Пока недостаточно вопросов: лёгких ${data.bank_available[1]}/10, средних ${data.bank_available[2]}/3, сложных ${data.bank_available[3]}/2.` : "Банк вопросов ожидает синхронизации. Новые уровни временно недоступны.";
    $("map-count").textContent = `Подготовлено уровней: ${data.levels.length} из ${data.max_levels}`;
    const labels = {passed:"Освоен · 15/15",available:data.content_ready?"Готов к прохождению":"Ожидает банк вопросов",in_progress:"В процессе",locked:"Откроется после предыдущего",disabled:"Ещё не подготовлен"};
    $("levels").replaceChildren(...data.levels.map(l=>{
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
    })); show("map-view"); $("logout").hidden = false;
  }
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
