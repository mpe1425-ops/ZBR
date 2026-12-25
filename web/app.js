"use strict";
const config=typeof ZBR_CONFIG==='undefined'?{brand:{title:"Твоя зона развития"},notice:{}}:ZBR_CONFIG;
if(config.brand.color)document.documentElement.style.setProperty('--green',config.brand.color);
const photo=u=>u?`<img style="display:block;max-width:100%;max-height:230px;margin:12px auto;border-radius:14px" src="${u}" alt="Иллюстрация">`:'';
function announcement(){
 const n=config.notice,d=dateKey();
 return n.text&&(!n.start||n.start<=d)&&(!n.end||n.end>=d)?`<aside class="wide-card" style="padding:18px;margin-bottom:18px;white-space:pre-wrap">${esc(n.text)}</aside>`:''
}
const $=s=>document.querySelector(s), app=$("#app");
const KEY="zbr-progress-v1";
const defaults=()=>({version:1,xp:0,answers:0,correct:0,days:{},modules:{},errors:[],settings:{dailyGoal:1,tone:"ironic",reminders:false,reminderTime:"19:00"}});
let state=defaults();
try{const saved=JSON.parse(localStorage.getItem(KEY));if(saved?.version===1)state={...state,...saved,settings:{...state.settings,...saved.settings}}}catch{}
const all=mixBank(ZBR_MODULES.map(m=>m.id));
const findModule=id=>ZBR_MODULES.find(m=>m.id===id);
const questionMap=new Map(all.map(q=>[q.id,q]));
const icons={
 home:'<path d="M3 10.5 12 3l9 7.5V21h-6v-7H9v7H3z"/>',
 modules:'<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
 review:'<path d="M3 12a9 9 0 1 1 2.6 6.4M3 12V5m0 7h7"/><path d="M12 7v5l3 2"/>',
 stats:'<path d="M4 20V12m8 8V4m8 16v-8"/><path d="M2 21h20"/>',
 settings:'<circle cx="12" cy="12" r="3"/><path d="m9 3-1 3-3 1-2 4 2 2-1 3 3 3 3-1 3 3 4-2 1-3 3-1v-5l-3-1-1-3-4-2-2 2z"/>',
 arrow:'<path d="M4 12h16m-6-6 6 6-6 6"/>',
 check:'<path d="m5 12 4 4L19 6"/>',
 close:'<path d="m6 6 12 12M18 6 6 18"/>',
 search:'<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
 bell:'<path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 8h18c0-1-3-1-3-8m-8 12a2 2 0 0 0 4 0"/>',
 chain:'<path d="M4 4 12 12 20 4M12 12v8M4 12h8l8 5"/><circle cx="4" cy="4" r="2"/><circle cx="20" cy="4" r="2"/><circle cx="12" cy="20" r="2"/><circle cx="20" cy="17" r="2"/>',
 book:'<path d="M12 5c-3-2-6-2-10-1v16c4-1 7-1 10 1 3-2 6-2 10-1V4c-4-1-7-1-10 1zM12 5v16"/>'
};
const icon=(name,size=21)=>'<svg width="'+size+'" height="'+size+'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'+(icons[name]||'')+'</svg>';
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const dateKey=(date=new Date())=>[date.getFullYear(),String(date.getMonth()+1).padStart(2,"0"),String(date.getDate()).padStart(2,"0")].join("-");
const dayAgo=n=>{const d=new Date();d.setDate(d.getDate()-n);return d};
const daysInRow=()=>{let n=0,i=state.days[dateKey()]?0:1;while(state.days[dateKey(dayAgo(i))]&&i<10000){n++;i++}return n};
const completeCount=()=>ZBR_MODULES.filter(m=>state.modules[m.id]?.completed>0).length;
const pct=(x,y)=>y?Math.round(x/y*100):0;
const todayCount=()=>state.days[dateKey()]||0;
const plural=(n,one,few,many)=>n%100>=11&&n%100<=14?many:n%10===1?one:n%10>=2&&n%10<=4?few:many;
const dayText=n=>n+" "+plural(n,"день","дня","дней");
const navs=[["home","Моя зона","home"],["modules","Разделы","modules"],["review","Повторение","review"],["stats","Статистика","stats"],["settings","Настройки","settings"]];
let session=null,toastTimer,query="";
function save(){if(window.cloudSave&&window.cloudSave()){updateTop();return}try{localStorage.setItem(KEY,JSON.stringify(state));}catch{toast("Не удалось сохранить прогресс в этом браузере.")}updateTop()}
function updateTop(){const streak=daysInRow();$("#top-streak").innerHTML=icon("chain",20)+" <strong>"+streak+"</strong><span> "+plural(streak,"день","дня","дней")+"</span>";$("#top-xp").innerHTML="<span class='bolt'>ϟ</span> <strong>"+state.xp+"</strong><span> XP</span>"}
function toast(message){$("#toast").textContent=message;$("#toast").classList.add("show");clearTimeout(toastTimer);toastTimer=setTimeout(()=>$("#toast").classList.remove("show"),3200)}
function current(){if(location.hash.includes("tgWebAppData="))return "home";return location.hash.slice(1).split("/")[0]||"home"}
function go(page){if(location.hash==="#"+page)render();else location.hash=page}
function navMarkup(active){return navs.map(([id,label,ico])=>`<button data-nav="${id}" class="nav-link ${active===id?"active":""}" ${active===id?'aria-current="page"':''}>${icon(ico)}<span>${label}</span>${id==="review"&&state.errors.length?'<b class="nav-count">'+state.errors.length+'</b>':""}</button>`).join("")}
function navigate(page){if(session&&(current()==="quiz"||current()==="result")&&page!=="quiz"&&current()!=="result"){confirmDialog("Прервать занятие?","Ответы в незавершённом занятии не будут засчитаны.",()=>{session=null;go(page)})}else{session=null;go(page)}}
function confirmDialog(title,message,callback){const dialog=$("#modal");dialog.innerHTML=`<div class="modal-inner"><h2>${esc(title)}</h2><p>${esc(message)}</p><div class="modal-buttons"><button class="btn secondary" data-cancel>Отмена</button><button class="btn primary" data-confirm>Подтвердить</button></div></div>`;dialog.querySelector("[data-cancel]").onclick=()=>dialog.close();dialog.querySelector("[data-confirm]").onclick=()=>{dialog.close();callback()};dialog.showModal()}
const irMessage=[
"Твой механизм избегания впечатляет. Но госы всё ещё существуют.",
"Фрейд назвал бы это сопротивлением. Я — поводом открыть урок.",
"Зона ближайшего развития не расширится сама.",
"Даже психологу иногда стоит осознавать свою прокрастинацию.",
"Экзамен не исчезнет, если его вытеснить."
];
const gentle=["Пять минут сегодня — ещё один шаг вперёд.","Твоя зона развития ждёт. Начнём с малого.","Небольшое повторение помогает закрепить знания."];
const neutral=["Время ежедневного занятия по психологии.","Пройдите одно занятие, чтобы сохранить серию.","Время повторить учебный материал."];
const reminder=()=>{const list=state.settings.tone==="gentle"?gentle:state.settings.tone==="neutral"?neutral:irMessage;return list[new Date().getDate()%list.length]};
function moduleCard(m){const done=!!state.modules[m.id]?.completed, best=state.modules[m.id]?.best||0;return `<button class="module-card" data-module="${m.id}"><span class="module-icon ${m.theme}">${esc(m.symbol)}</span><span class="module-info"><strong>${esc(m.title)}</strong><span>${esc(m.description)}</span><span class="module-foot"><span>Вопросов — ${m.questions.length}</span><span class="mini-progress"><i style="width:${best}%"></i></span></span></span><span class="module-arrow">${done?'<span class="done-marker">'+icon("check",17)+'</span>':icon("arrow",19)}</span></button>`}
function week(){const now=new Date(),start=new Date(now);const offset=(now.getDay()+6)%7;start.setDate(now.getDate()-offset);const names=["Пн","Вт","Ср","Чт","Пт","Сб","Вс"];return names.map((name,i)=>{const d=new Date(start);d.setDate(start.getDate()+i);let cls=state.days[dateKey(d)]?"filled":dateKey(d)===dateKey()?"current":d>now?"future":"";return `<div class="week-day"><span>${name}</span><span class="day-node ${cls}">${cls==="filled"?"✓":cls==="current"?"✳":""}</span><small>${d.getDate()}</small></div>`}).join("")}
let duo=null
function mixBank(ids){
 const pool=new Map()
 for(const m of ZBR_MODULES)if(ids.includes(m.id))for(const x of m.questions)if(!pool.has(x.id))pool.set(x.id,{...x,moduleId:m.id,moduleTitle:m.title})
 return [...pool.values()]
}
function shuffled(items){
 const a=items.slice()
 for(let i=a.length-1;i>0;i--){const j=Math.floor(Math.random()*(i+1));[a[i],a[j]]=[a[j],a[i]]}
 return a
}
function bestDays(){
 let last=null,best=0,n=0
 for(const key of Object.keys(state.days).sort()){
 if(!state.days[key])continue
 const t=Date.parse(key)
 n=t-last===86400000?n+1:1;best=Math.max(best,n);last=t
 }
 return best
}
function badges(){
 const groups=[
 ['Уроки',Object.values(state.days).reduce((a,b)=>a+b,0),[1,10,25,50,100],'0 0'],
 ['Верно подряд',Number(state.perfectBest)||0,[5,10,25,50,100],'100% 0'],
 ['Дней подряд',bestDays(),[3,7,14,30,100],'0 100%'],
 ['Вместе, дней',Math.max(Number(state.teamBest)||0,duo?.best||0),[1,3,7,14,30],'100% 100%']]
 let won=0
 const items=groups.map(([name,value,limits,pos])=>`<h3>${name} · ${value}</h3><div class="trophies">${limits.map(limit=>{
 const got=value>=limit;if(got)won++
 return `<div class="${got?'':'locked'}"><div class="art" style="background-position:${pos}"></div><strong>${got?'✓ ':''}${limit}</strong><progress value="${Math.min(limit,value)}" max="${limit}"></progress></div>`
 }).join('')}</div>`).join('')
 return `<details><summary>Медали · ${won} из 20</summary>${items}<small>Серия ответов считается по завершённым урокам с версии 3.</small></details>`
}
function socialBox(){
 if(!duo)return '<p>Для приглашений и рассылки войди в профиль и обнови статус.</p>'
 const tag=(k,t)=>`<button class="btn outline" data-duo="${k}">${t}</button>`
 const team=duo.friend?`<p>Вы и <b>${esc(duo.friend)}</b> · серия ${duo.common} дн.</p><p>Сегодня · ты ${duo.mine?'✓':'—'} · друг ${duo.theirs?'✓':'—'}</p>${tag('leave','Завершить забег')}`:
 `<p>Поделись кодом лично. Оба увидят логины и выполнение задания.</p>${duo.code?'<p>Код <b style="user-select:all">'+esc(duo.code)+'</b></p>'+tag('leave','Отозвать код'):tag('invite','Создать код')}<p>Или введи код друга</p><input id="friend-code" placeholder="Код приглашения" maxlength="10">${tag('join','Вступить')}`
 return team+`<h3>Напоминания в Telegram</h3>${duo.ready&&duo.linked?`<p>Расписание задаёт команда ЗБР. Время твоего устройства. Открой чат с ботом и нажми «Старт».</p>${tag('prefs',duo.opt?'Отписаться':'Подписаться')}`:'<p>Нужно подключить бота и привязать профиль Telegram.</p>'}`
}
function mainPlay(){
 const ids=state.settings.mix
 return `<section class="practice"><small>ОСНОВНОЙ РЕЖИМ</small><h2>Психология вразброс</h2><p>Без повторов в одном уроке</p><button class="btn primary" data-mix>Начать урок</button>
 <details><summary>Настроить урок</summary><label>Вопросов <select id="mixCount">${[5,10,15,20].map(n=>`<option ${n===(state.settings.lengthMix||10)?'selected':''}>${n}</option>`).join('')}</select></label>
 <label><input id="mixAll" type="checkbox" ${Array.isArray(ids)?'':'checked'}> Все разделы</label>
 ${ZBR_MODULES.map(m=>`<label><input class="mixItem" type="checkbox" value="${m.id}" ${!Array.isArray(ids)||ids.includes(m.id)?'checked':''}> ${esc(m.title)}</label>`).join('')}<small>Выбор сохраняется автоматически. Если вопросов меньше, урок будет короче.</small></details>
 <div id="medalBox">${badges()}</div><details><summary>Забег с другом и Telegram</summary><p>Каждый проходит любой урок в один и тот же календарный день. Пропущенный день обнуляет общую серию.</p><div id="duobox">${socialBox()}</div><button class="btn outline" data-duo="status">Обновить статус</button></details></section>`
}
document.addEventListener('change',e=>{
 if(!e.target.matches('#mixAll,.mixItem,#mixCount'))return
 const items=[...document.querySelectorAll('.mixItem')]
 if(e.target.id==='mixAll')items.forEach(el=>el.checked=e.target.checked)
 const picked=items.filter(el=>el.checked)
 $('#mixAll').checked=picked.length===items.length
 state.settings.mix=$('#mixAll').checked?null:picked.map(el=>el.value)
 state.settings.lengthMix=+$('#mixCount').value
 save()
})
async function refreshDuo(op='status'){
 try{
 const res=await fetch('/api/social/'+op,{method:'POST',headers:{'Content-Type':'application/json',Authorization:'Bearer '+sessionStorage.getItem('zbr-session')},body:JSON.stringify({code:$('#friend-code')?.value.trim().toLowerCase(),opt:!duo?.opt,zone:-new Date().getTimezoneOffset()})})
 const info=await res.json()
 if(!res.ok)throw Error(info.detail)
 duo=info
 if(duo.best>(state.teamBest||0)){state.teamBest=duo.best;save()}
 if($('#medalBox')&&!$('#medalBox details')?.open)$('#medalBox').innerHTML=badges()
 if($('#duobox'))$('#duobox').innerHTML=socialBox()
 }catch(err){toast(err.message)}
}
document.addEventListener('click',e=>{
 const b=e.target.closest('button')
 if(!b)return
 if(b.hasAttribute('data-mix')){
 const pool=mixBank(state.settings.mix??ZBR_MODULES.map(m=>m.id))
 if(!pool.length)return toast('Выбери хотя бы один раздел в настройках урока')
 startSession('Психология вразброс',shuffled(pool).slice(0,state.settings.lengthMix||10),'mix')
 }
 if(b.dataset.duo){
 if(b.dataset.duo==='leave'&&!confirm('Завершить забег или отозвать приглашение?'))return
 b.disabled=true;refreshDuo(b.dataset.duo).finally(()=>b.disabled=false)
 }
})

function home(){const streak=daysInRow(),goal=state.settings.dailyGoal,today=todayCount(),next=ZBR_MODULES.find(m=>!state.modules[m.id]?.completed)||ZBR_MODULES[0];return `${announcement()}${mainPlay()}<div class="dashboard"><section class="greeting"><div><p class="date-line">${new Intl.DateTimeFormat("ru",{weekday:"long",day:"numeric",month:"long"}).format(new Date())}</p><h1>${esc(config.brand.title)}<span>.</span></h1><p>Готовимся к госам по психологии — по одному шагу за раз.</p></div><div class="greeting-chip">Ψ <span>Учебная демоверсия</span></div></section>
<div class="dashboard-grid"><div class="main-column"><section class="hero"><div class="hero-content"><div class="hero-tag"><span class="status-dot"></span> Следующее занятие</div><h2>${esc(next.title)}</h2><p>${esc(next.description)}. Всего несколько минут — и ещё одна связь в твоей цепи.</p><button class="btn primary" data-module="${next.id}">${state.modules[next.id]?.completed?"Повторить занятие":"Начать занятие"} ${icon("arrow",19)}</button><div class="hero-meta">3 вопроса · ~3 мин</div></div><div class="hero-art"><div class="hero-orbit"></div><img src="${config.brand.image||'assets/vygotsky.webp'}" alt="Мультяшный Лев Выготский с книгой"><span class="mascot-label">Л. С. Выготский</span></div></section>
<section class="section-block"><div class="section-head"><div><h2>Разделы психологии</h2><p>Выбери тему для подготовки</p></div><button class="text-btn" data-nav="modules">Все ${ZBR_MODULES.length} ${icon("arrow",17)}</button></div><div class="module-grid">${ZBR_MODULES.slice(0,6).map(moduleCard).join("")}</div></section>
<section class="exam-card"><div class="exam-icon">${icon("book",28)}</div><div><h3>Пробный госэкзамен</h3><p>По одному вопросу из каждого раздела. Проверь себя.</p></div><button class="btn outline" data-exam>Начать ${icon("arrow",16)}</button></section>
</div><aside class="right-column"><section class="side-card streak-card"><div class="card-title"><span class="side-icon">${icon("chain",23)}</span><h2>Цепь развития</h2></div><div class="streak-number">${streak} <span>${plural(streak,"день","дня","дней")} подряд</span></div><p>${streak?"Продолжай укреплять цепь занятий.":"Пройди первое занятие, чтобы начать серию."}</p><div class="week">${week()}</div></section>
<section class="side-card goal-card"><div class="card-title"><span class="side-icon orange">◎</span><h2>Цель на сегодня</h2></div><div class="goal-line"><strong>${Math.min(today,goal)} из ${goal}</strong><span>${plural(goal,"занятие","занятия","занятий")}</span></div><div class="goal-track"><i style="width:${Math.min(100,pct(today,goal))}%"></i></div><p>${today>=goal?"Цель выполнена!":"Закрепи знания и получи XP."}</p></section>
<section class="quote-card"><span class="quote-mark">“</span><p>${esc(reminder())}</p><div class="quote-author"><span class="portrait-small"><img src="${config.brand.image||'assets/vygotsky.webp'}" alt=""></span><div><strong>Выготский</strong><small>Игровой персонаж</small></div></div></section>
<section class="side-card progress-card"><div class="card-title"><span class="side-icon">${icon("stats",22)}</span><h2>Твой прогресс</h2></div><div class="progress-score"><strong>${completeCount()}<small>/12</small></strong><span>разделов пройдено</span></div><div class="goal-track"><i style="width:${pct(completeCount(),12)}%"></i></div><button class="text-btn" data-nav="stats">Подробнее ${icon("arrow",17)}</button></section>
</aside></div></div>`}
function modules(){const filtered=ZBR_MODULES.filter(m=>(m.title+" "+m.description).toLowerCase().includes(query.toLowerCase()));return `<section class="page-header"><div><h1>Разделы психологии<span>.</span></h1><p>Разделов — ${ZBR_MODULES.length} · вопросов — ${all.length}</p></div><label class="search">${icon("search")}<input type="search" id="search-modules" value="${esc(query)}" placeholder="Поиск раздела" aria-label="Поиск разделов"></label></section><div class="module-grid all-modules" id="module-list">${filtered.map(moduleCard).join("")||'<p class="empty-message">По запросу ничего не найдено.</p>'}</div><section class="exam-card"><div class="exam-icon">${icon("book",28)}</div><div><h3>Пробный госэкзамен</h3><p>По одному вопросу из каждого раздела.</p></div><button class="btn outline" data-exam>Начать ${icon("arrow",16)}</button></section>`}
function review(){const questions=state.errors.map(id=>questionMap.get(id)).filter(Boolean);return `<section class="page-header"><div><h1>Повторение<span>.</span></h1><p>Ошибки — часть обучения. Вернись к непростым вопросам.</p></div></section><section class="wide-card empty-state"><span class="empty-icon">${icon("review",42)}</span><h2>${questions.length?questions.length+" "+plural(questions.length,"вопрос для повторения","вопроса для повторения","вопросов для повторения"):"Пока ошибок нет"}</h2><p>${questions.length?"Пройди вопросы ещё раз. Правильные ответы исчезнут из списка повторения.":"Когда ты допустишь ошибку, вопрос автоматически появится здесь."}</p><button class="btn primary" ${questions.length?'data-review':'data-nav="modules"'}>${questions.length?"Начать повторение":"Перейти к разделам"} ${icon("arrow",18)}</button></section>${questions.length?'<section class="wide-card review-list"><h2>Вопросы</h2>'+questions.map(q=>'<div class="review-item"><span>'+esc(q.moduleTitle)+'</span><strong>'+esc(q.question)+'</strong></div>').join("")+'</section>':""}`}
function stats(){const streak=daysInRow(),total=Object.values(state.days).reduce((a,b)=>a+b,0);const metrics=[["Цепь развития",dayText(streak),"✳"],["Опыт",state.xp+" XP","ϟ"],["Точность",pct(state.correct,state.answers)+"%","◎"],["Занятий",total,"✓"]];const achievements=[["Первый шаг","Пройди первое занятие",total>=1],["В зоне развития","Занимайся 3 дня подряд",streak>=3],["Психолог-практик","Ответь верно 20 раз",state.correct>=20],["Госы не страшны","Пройди пробный экзамен",(state.examCount||0)>0]];return `<section class="page-header"><div><h1>Статистика<span>.</span></h1><p>Весь твой путь в ЗБР.</p></div></section><div class="metric-grid">${metrics.map(([l,v,s])=>`<div class="wide-card metric"><span>${s}</span><strong>${v}</strong><small>${l}</small></div>`).join("")}</div><section class="wide-card stat-section"><h2>Успехи по разделам</h2>${ZBR_MODULES.map(m=>`<div class="stat-module"><span class="module-icon tiny ${m.theme}">${esc(m.symbol)}</span><strong>${esc(m.title)}</strong><div class="goal-track"><i style="width:${state.modules[m.id]?.best||0}%"></i></div><span>${state.modules[m.id]?.best||0}%</span></div>`).join("")}</section><section class="wide-card stat-section"><h2>Достижения</h2><div class="achievement-grid">${achievements.map(([name,desc,yes])=>`<div class="achievement ${yes?'unlocked':''}"><span>${yes?"✳":"◌"}</span><div><strong>${name}</strong><small>${desc}</small></div></div>`).join("")}</div></section>`}
function settings(){return `<section class="page-header"><div><h1>Настройки<span>.</span></h1><p>Подстрой обучение под себя.</p></div></section><div id="account"></div><section class="wide-card settings-section"><h2>Ежедневная цель</h2><p>Сколько занятий ты хочешь проходить каждый день?</p><div class="option-row">${[1,2,3,5].map(n=>`<button class="setting-chip ${state.settings.dailyGoal===n?'selected':''}" data-goal="${n}">${n} ${plural(n,"занятие","занятия","занятий")}</button>`).join("")}</div></section><section class="wide-card settings-section"><h2>Голос Выготского</h2><p>Выбери характер напоминаний.</p><div class="option-row">${[["gentle","Мягкий"],["ironic","Саркастичный"],["neutral","Нейтральный"]].map(([id,label])=>`<button class="setting-chip ${state.settings.tone===id?'selected':''}" data-tone="${id}">${label}</button>`).join("")}</div><div class="reminder-preview"><span class="portrait-small"><img src="${config.brand.image||'assets/vygotsky.webp'}" alt=""></span><div><strong>ЗБР · Выготский</strong><p>${esc(reminder())}</p></div></div><div class="option-row"><button class="btn outline" data-notification>${icon("bell",18)} Тест уведомления</button></div><p class="fineprint">Тест покажет системное уведомление при поддержке браузером и наличии разрешения, либо сообщение здесь. Автоматические уведомления при закрытом сайте пока не включены.</p></section><section class="wide-card settings-section"><h2>Данные и прогресс</h2><p>Скачай копию перед переносом или сбросом данных.</p><div class="option-row"><button class="btn outline" data-export>Экспорт прогресса</button><button class="btn outline danger" data-reset>Сбросить прогресс</button></div></section>`}
function startSession(title,questions,kind,moduleId=null){if(!questions.length)return;session={title,questions,index:0,selected:[],typed:"",checked:false,results:[],kind,moduleId};go("quiz")}
function startModule(id){const m=findModule(id);if(m)startSession(m.title,m.questions.map(q=>({...q,moduleId:id,moduleTitle:m.title})),"module",id)}
function startExam(){const used=new Set(),questions=[];for(const m of ZBR_MODULES){const q=shuffled(m.questions).find(x=>!used.has(x.id));if(q){questions.push({...q,moduleId:m.id,moduleTitle:m.title});used.add(q.id)}}startSession("Пробный госэкзамен",questions,"exam")}
const normalized=s=>s.toLowerCase().trim().replace(/ё/g,"е").replace(/[.!?]+$/g,"").replace(/\s+/g," ");
const compound=q=>['match','gap'].includes(q.type)
function complete(q){
 if(compound(q))return q.answer.every((_,i)=>session.selected[i]?.trim())
 return q.type==='text'?!!session.typed.trim():!!session.selected.length
}
function compoundView(q){
 const checked=session.checked,values=session.selected
 if(q.type==='gap'){
 return '<div class="gapline">'+q.question.split('___').map((part,i)=>esc(part)+(i<q.answer.length?`<input data-piece="${i}" aria-label="Пропуск ${i+1}" placeholder="${i+1}. …" autocomplete="off" value="${esc(values[i])}" ${checked?'disabled':''}>`:'')).join('')+'</div>'
 }
 if(!session.order){
 const order=q.answer.map((_,i)=>i)
 for(let i=order.length-1;i>0;i--){const j=Math.floor(Math.random()*(i+1));[order[i],order[j]]=[order[j],order[i]]}
 if(order.every((v,i)=>i===v))order.push(order.shift())
 session.order=order
 }
 return q.options.map((left,i)=>`<label class="pairline"><b>${esc(left)}</b><select data-piece="${i}" ${checked?'disabled':''}><option value="">Выбери пару</option>${session.order.map(j=>`<option value="${esc(q.answer[j])}" ${values[i]===q.answer[j]?'selected':values.includes(q.answer[j])?'disabled':''}>${esc(q.answer[j])}</option>`).join('')}</select>${checked?esc(q.answer[i]):''}</label>`).join('')
}
document.addEventListener('input',e=>{
 if(e.target.dataset.piece===undefined||!session||session.checked)return
 const q=session.questions[session.index]
 session.selected[+e.target.dataset.piece]=e.target.value
 if(q.type==='match')render()
 else $('[data-check]').disabled=!complete(q)
})
function answerCorrect(q){
 if(q.type==='match')return q.answer.every((v,i)=>v===session.selected[i])
 if(q.type==='gap')return q.answer.every((v,i)=>normalized(v)===normalized(session.selected[i]))
 return q.type==="text"?q.answer.some(a=>normalized(a)===normalized(session.typed)):q.answer.length===session.selected.length&&q.answer.every(a=>session.selected.includes(a))}
function answerLabel(q){
 if(q.type==='match')return q.options.map((v,i)=>v+' → '+q.answer[i]).join('; ')
 if(q.type==='gap')return q.answer.join(' · ')
 return q.type==="text"?q.answer[0]:q.answer.map(i=>q.options[i]).join("; ")}
function quiz(){if(!session){return '<section class="wide-card empty-state"><h2>Нет активного занятия</h2><button class="btn primary" data-nav="modules">Выбрать раздел</button></section>'}const {index,questions,checked,selected,typed}=session,q=questions[index],correct=checked&&session.results[index]?.correct;return `<div class="quiz-wrap"><div class="quiz-top"><button class="icon-button" data-quit aria-label="Выйти из занятия">${icon("close",23)}</button><div class="quiz-progress"><i style="width:${pct(index+(checked?1:0),questions.length)}%"></i></div><strong>${index+1}/${questions.length}</strong></div><div class="quiz-heading"><span class="quiz-category">${esc(q.moduleTitle)}</span><span class="quiz-type">${q.type==="odd"?"Убери лишнее":q.type==="gap"?"Заполни пропуск в тексте":q.type==="match"?"Найди пару":q.type==="text"?"Введи ответ":q.type==="multi"?"Выбери все верные ответы":"Выбери один ответ"}</span><h1>${q.type==="gap"?"Вставь пропущенные слова":esc(q.question)}</h1><p>${esc(q.topic)} · Уровень ${q.level||1}</p>${photo(q.image)}</div><div class="answers ${checked?"checked":""}">${compound(q)?compoundView(q):q.type==="text"?`<label class="text-answer-label" for="typed-answer">Твой ответ</label><input id="typed-answer" class="text-answer ${checked?(correct?'correct':'wrong'):''}" autocomplete="off" placeholder="Напиши термин…" value="${esc(typed)}" ${checked?"disabled":""}>`:q.options.map((o,i)=>`<button class="answer-option ${selected.includes(i)?"selected":""} ${checked&&q.answer.includes(i)?"correct":""} ${checked&&selected.includes(i)&&!q.answer.includes(i)?"wrong":""}" data-answer="${i}" ${checked?"disabled":""} aria-pressed="${selected.includes(i)}"><span class="answer-key ${q.type==="multi"?"square":""}">${selected.includes(i)&&q.type==="multi"?"✓":String.fromCharCode(65+i)}</span><strong>${esc(o)}${photo(q.pictures?.[i])}</strong>${checked&&q.answer.includes(i)?icon("check",20):""}</button>`).join("")}</div>${checked?`<div class="feedback ${correct?'good':'bad'}"><div class="feedback-avatar"><img src="${config.brand.image||'assets/vygotsky.webp'}" alt=""></div><div><h3>${correct?"Верно! Отличная работа.":"Почти. Разберёмся!"}</h3>${!correct?'<strong>Правильный ответ: '+esc(answerLabel(q))+'</strong>':""}<p>${esc(q.explanation)}</p></div></div>`:""}<div class="quiz-footer"><button class="btn ${checked?"primary":"outline"}" data-check ${!checked&&(!complete(q))?"disabled":""}>${checked?(index===questions.length-1?"Завершить занятие":"Следующий вопрос"):"Проверить ответ"} ${icon("arrow",18)}</button></div></div>`}
function checkAnswer(){if(!session||session.checked)return;const q=session.questions[session.index];if(!complete(q))return;session.results.push({id:q.id,correct:answerCorrect(q)});session.checked=true;render()}
function finish(){const results=session.results,correct=results.filter(r=>r.correct).length,xp=correct*10+5;for(const r of results){state.perfect=r.correct?(Number(state.perfect)||0)+1:0;state.perfectBest=Math.max(Number(state.perfectBest)||0,state.perfect)}state.xp+=xp;state.answers+=results.length;state.correct+=correct;state.days[dateKey()]=todayCount()+1;const errorSet=new Set(state.errors);for(const r of results){if(r.correct)errorSet.delete(r.id);else errorSet.add(r.id)}state.errors=[...errorSet];if(session.kind==="module"){const m=state.modules[session.moduleId]||{completed:0,best:0};state.modules[session.moduleId]={completed:m.completed+1,best:Math.max(m.best,pct(correct,results.length))}}if(session.kind==="exam")state.examCount=(state.examCount||0)+1;session.summary={correct,xp,total:results.length};save();go("result")}
function nextQuestion(){if(!session.checked)return checkAnswer();if(session.index===session.questions.length-1)return finish();session.index++;session.order=null;session.selected=[];session.typed="";session.checked=false;render()}
function result(){if(!session?.summary)return '<section class="wide-card empty-state"><h2>Занятие завершено</h2><button class="btn primary" data-nav="home">На главную</button></section>';const {correct,total,xp}=session.summary;return `<div class="result-wrap"><section class="result-card"><div class="result-mascot"><img src="${config.brand.image||'assets/vygotsky.webp'}" alt="Выготский"></div><span class="result-kicker">Занятие завершено</span><h1>${correct===total?"Браво!":correct>0?"Хороший шаг!":"И это опыт!"}</h1><p>${correct===total?"Выготский доволен. Так держать!":"Ошибки помогают расширять зону ближайшего развития."}</p><div class="result-metrics"><div><strong>+${xp}</strong><span>XP</span></div><div><strong>${correct}/${total}</strong><span>Правильно</span></div><div><strong>${daysInRow()}</strong><span>Дней подряд</span></div></div><button class="btn primary" data-nav="home">Продолжить ${icon("arrow",18)}</button>${correct<total?'<button class="text-btn" data-nav="review">Разобрать ошибки</button>':""}</section></div>`}
async function notification(){const msg=reminder();try{if(!("Notification" in window))throw Error("unsupported");let permission=Notification.permission;if(permission==="default")permission=await Notification.requestPermission();if(permission!=="granted")throw Error("denied");const reg=await navigator.serviceWorker?.getRegistration();if(reg&&reg.active)await reg.showNotification("ЗБР · Выготский",{body:msg,icon:"assets/icon.png"});else new Notification("ЗБР · Выготский",{body:msg,icon:"assets/icon.png"});toast("Тестовое уведомление отправлено.")}catch{toast(msg)}}
function exportState(){const blob=new Blob([JSON.stringify(state,null,2)],{type:"application/json"}),a=document.createElement("a");a.href=URL.createObjectURL(blob);a.download="zbr-progress-"+dateKey()+".json";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);toast("Прогресс экспортирован")}
function render(){const page=current(),active=["quiz","result"].includes(page)?"modules":page;$("#navigation").innerHTML=navMarkup(active);$("#mobile-navigation").innerHTML=navMarkup(active);$("#breadcrumbs").textContent=navs.find(n=>n[0]===active)?.[1]||"ЗБР";updateTop();document.body.classList.toggle("quiz-mode",["quiz","result"].includes(page));const funcs={home,modules,review,stats,settings,quiz,result};app.innerHTML=(funcs[page]||home)();if(page==="settings")window.accountPanel?.();if(page==="modules"){const search=$("#search-modules");search.addEventListener("input",()=>{query=search.value;const filtered=ZBR_MODULES.filter(m=>(m.title+" "+m.description).toLowerCase().includes(query.toLowerCase()));$("#module-list").innerHTML=filtered.map(moduleCard).join("")||'<p class="empty-message">По запросу ничего не найдено.</p>'})}const typed=$("#typed-answer");if(typed&&!session.checked){typed.addEventListener("input",()=>{session.typed=typed.value;$("[data-check]").disabled=!typed.value.trim()});typed.addEventListener("keydown",e=>{if(e.key==="Enter"&&!$("[data-check]").disabled)checkAnswer()})}}
document.addEventListener("click",e=>{const b=e.target.closest("button");if(!b)return;if(b.dataset.nav){navigate(b.dataset.nav);return}if(b.dataset.module){startModule(b.dataset.module);return}if(b.hasAttribute("data-exam")){startExam();return}if(b.hasAttribute("data-review")){startSession("Повторение",state.errors.map(id=>questionMap.get(id)).filter(Boolean),"review");return}if(b.dataset.answer!==undefined&&!session?.checked){const i=+b.dataset.answer,q=session.questions[session.index];if(q.type==="single"||q.type==="odd")session.selected=[i];else session.selected=session.selected.includes(i)?session.selected.filter(n=>n!==i):[...session.selected,i];render();return}if(b.hasAttribute("data-check")){nextQuestion();return}if(b.hasAttribute("data-quit")){navigate("modules");return}if(b.dataset.goal){state.settings.dailyGoal=+b.dataset.goal;save();render();return}if(b.dataset.tone){state.settings.tone=b.dataset.tone;save();render();return}if(b.hasAttribute("data-notification")){notification();return}if(b.hasAttribute("data-export")){exportState();return}if(b.hasAttribute("data-reset")){confirmDialog("Сбросить прогресс?","История занятий, XP и настройки будут удалены из текущего профиля.",()=>{state=defaults();save();render();toast("Прогресс сброшен.")});return}if(b.id==="settings-button")navigate("settings");if(b.id==="top-streak"||b.id==="top-xp")navigate("stats")});
document.addEventListener("click",e=>{const a=e.target.closest("a[href='#home']");if(a&&current()==="quiz"){e.preventDefault();navigate("home")}});
window.addEventListener("hashchange",()=>{if(current()!=="quiz"&&current()!=="result")session=null;render();window.scrollTo(0,0)});
if(!location.hash)history.replaceState(null,"","#home");
render();
if("serviceWorker" in navigator&&location.protocol!=="file:")navigator.serviceWorker.register("./sw.js").catch(()=>{});
