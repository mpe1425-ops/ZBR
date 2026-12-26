"use strict";
(() => {
  const $ = id => document.getElementById(id);
  const sections = ["login-view", "map-view", "quiz-view", "done-view", "admin-view","history-view","profile-view","review-view","review-question-view","teaching-view"];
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
    else if (err instanceof ApiError && [403,404,409].includes(err.status)) error(typeof err.detail==="string"?err.detail:"Состояние изменилось. Обнови страницу.");
    else error("Не удалось выполнить запрос. Проверь подключение и повтори.");
  }
  function locked(value) {busy = value; $("logout").disabled = value; $("back").disabled = value; $("check").disabled = value; $("next").disabled = value; $("retry").disabled = value; $("done-back").disabled = value; $("login-form").querySelector("button").disabled = value; $("levels").querySelectorAll("button").forEach(b => b.disabled = value); ["bank-open","admin-back","bank-refresh","bank-sync","profile-open","profile-back","profile-review","history-open","history-back","review-open","review-back","review-question-back","review-continue","review-check","teaching-open","teaching-back","teaching-refresh","teaching-group","group-save","group-new","member-add","member-remove","role-save"].forEach(id=>$(id).disabled=value); $("bank-questions").querySelectorAll("button,select").forEach(el=>{el.disabled=value || el.dataset.stale==="1";});}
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
  $("history-back").onclick=()=>run(profileScreen);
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
  // Perspective projection of branching 3-D filaments, shaded cores and axon pulses.
  const mentors=[
    ["Лев Выготский","Зона ближайшего развития","Выбери задачу, которая пока требует подсказки. Затем попробуй решить её самостоятельно.","Открыт с первого дня"],
    ["Зигмунд Фрейд","Психоанализ","Попробуй объяснить, чем осознанное намерение отличается от бессознательного мотива.","Психоанализ"],
    ["Жан Пиаже","Когнитивное развитие","Придумай пример, когда ребёнку приходится изменить привычный способ решения задачи.","Интеллект"],
    ["Абрахам Маслоу","Мотивация","Какие потребности могут стоять за одной и той же учебной целью? Запиши два варианта.","Мотивация"],
    ["Эрик Эриксон","Идентичность","Какие роли ты примеряешь, выбирая профессию? Подумай, как это связано с идентичностью.","Возрастная психология"]
  ];
  let monthIndex=0,studioData,mentorIndex=0,lastCount=null;
  function paintMentors(){
    const gallery=$("gallery");gallery.replaceChildren();
    const [name,topic,idea,area]=mentors[mentorIndex],open=!mentorIndex||studioData.unlocked[mentorIndex-1];
    $("bust").className="bust m"+mentorIndex+(open?"":" closed");
    $("bust").setAttribute("aria-label",name);
    $("branch").textContent=topic;
    $("scientist").textContent=name;
    $("idea").textContent=open?idea:"Чтобы открыть карточку, ответь верно с первой попытки на "+mentorIndex+" "+(mentorIndex===1?"вопрос":"разных вопроса")+" по теме «"+area+"» в завершённых занятиях.";
    $("challenge").textContent=open?(studioData.focus?"Повтори раздел «"+studioData.focus+"»":"Задание для размышления"):"В демо засчитывается тестовый раздел";
    mentors.forEach(([title],i)=>{
      const b=node("button"),pic=node("span",undefined,"mini m"+i);
      b.append(pic,node("span",title.split(" ").at(-1)));
      b.setAttribute("aria-pressed",String(i===mentorIndex));b.title=title;
      if(i&&!studioData.unlocked[i-1]){b.classList.add("closed");b.setAttribute("aria-label",title+" · закрыто");}
      b.onclick=()=>{mentorIndex=i;paintMentors();gallery.children[i].focus({preventScroll:true});};gallery.append(b);
    });
  }
  function calendar(){
    const {today,dates}=studioData,now=new Date(today+"T00:00:00Z");
    const start=new Date(Date.UTC(now.getUTCFullYear(),now.getUTCMonth()+monthIndex,1));
    $("month").textContent=start.toLocaleDateString("ru-RU",{month:"long",year:"numeric",timeZone:"UTC"});
    $("next-month").disabled=monthIndex===0;$("prev-month").disabled=monthIndex<=-36;
    const root=$("calendar");root.replaceChildren();
    for(const x of "Пн Вт Ср Чт Пт Сб Вс".split(" "))root.append(node("small",x));
    for(let i=0;i<(start.getUTCDay()+6)%7;i++)root.append(node("span"));
    const m=start.getUTCMonth(),active=new Set(dates);
    while(start.getUTCMonth()===m){
      const iso=start.toISOString().slice(0,10),el=node("span",start.getUTCDate(),active.has(iso)?"studied":"");
      if(iso===today)el.classList.add("today");
      el.title=iso+(active.has(iso)?" · занятие завершено":"");root.append(el);start.setUTCDate(start.getUTCDate()+1);
    }
    const week=dates.filter(x=>x<=today&&now-new Date(x)<7*86400000).length;
    $("target").textContent=(active.has(today)?"Цель дня выполнена":"Цель дня · 1 занятие")+" · За 7 дней "+week+" из 7";
  }
  $("prev-month").onclick=()=>{monthIndex--;calendar();};
  $("next-month").onclick=()=>{monthIndex++;calendar();};
  function download(name,blob){
    const a=node("a");a.href=URL.createObjectURL(blob);a.download=name;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(a.href),30000);
  }
  $("ics").onclick=()=>{
    if(!$("reminder").value)return;
    const dt=new Date(),pad=x=>String(x).padStart(2,"0"),date=dt.getFullYear()+pad(dt.getMonth()+1)+pad(dt.getDate());
    const lines=["BEGIN:VCALENDAR","VERSION:2.0","PRODID:-//AZS//Study//RU","BEGIN:VEVENT","UID:"+uuid()+"@azs","DTSTAMP:"+dt.toISOString().replace(/[-:]/g,"").split(".")[0]+"Z","DTSTART:"+date+"T"+$("reminder").value.replace(":","")+"00","DURATION:PT15M","RRULE:FREQ=DAILY","SUMMARY:AZS · Время занятия","BEGIN:VALARM","TRIGGER:PT0M","ACTION:DISPLAY","DESCRIPTION:Открой карту AZS","END:VALARM","END:VEVENT","END:VCALENDAR",""];
    download("AZS.ics",new Blob([lines.join("\r\n")],{type:"text/calendar;charset=utf-8"}));
  };
  function studio(d){
    studioData=d;monthIndex=0;paintMentors();calendar();
    const root=$("ribbons"),marks=[30,90,180,365,730,1095];root.replaceChildren();
    $("trophy-title").textContent="Достижения · "+marks.filter(n=>liveDays>=n).length+" из 6";
    for(const m of marks)root.append(node("span",m+" дн.",m<=liveDays?"earned":""));
    $("my-tasks").replaceChildren();
    for(const t of d.tasks){
      const card=node("article",undefined,"trophy");card.append(node("strong",t.title),node("p",t.task));
      if(t.done_at)card.append(node("small","Отмечено выполненным"));
      else{const b=node("button","Отметить выполненным","secondary");b.onclick=()=>run(async()=>{await api("/api/azs/tasks/"+t.id+"/done",{});await map();});card.append(b);}
      $("my-tasks").append(card);
    }
    if(lastCount!==null&&growth(liveDays).total>lastCount){
      $("daily").textContent="Новый нейрон! Сегодняшнее занятие засчитано.";
      if(!matchMedia("(prefers-reduced-motion: reduce)").matches)$("neural").animate?.([{opacity:.3,transform:"scale(.92)"},{opacity:1,transform:"scale(1)"}],{duration:950});
    }
    lastCount=growth(liveDays).total;
  }
  function teacherTools(d,root,id){
    const box=node("div",undefined,"trophy"),save=node("button","Скачать Excel","secondary");
    save.onclick=()=>run(async()=>{const r=await api("/api/azs/report/"+id);download("AZS.xlsx",new Blob([Uint8Array.from(atob(r.file),x=>x.charCodeAt(0))],{type:"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}));});
    box.append(save,node("h3","Точность с первой попытки · до 14 учебных дней"));
    for(const x of d.trend){
      const bar=node("progress");bar.max=Math.max(1,x.total);bar.value=x.correct;
      box.append(node("div",x.day+" · "+x.correct+" / "+x.total),bar);
    }
    box.append(table(["Тема","Ошибки"],d.topics.map(x=>[x.title,x.mistakes]),"Нет завершённых занятий"));
    if(d.learners.length&&d.group.active){
      const form=node("form"),select=node("select"),task=node("input"),send=node("button","Назначить","primary");
      select.setAttribute("aria-label","Ученик");task.placeholder="Индивидуальное задание";task.setAttribute("aria-label",task.placeholder);task.required=true;task.maxLength=240;
      d.learners.forEach(x=>select.append(new Option(x.login,x.login)));
      form.append(select,task,send);box.append(node("h3","Новое задание"),form);
      form.onsubmit=e=>{e.preventDefault();run(async()=>{await api("/api/azs/tasks",{group:id,login:select.value,task:task.value});await selectTeachingGroup();});};
    }
    box.append(table(["Ученик","Задание","Отметка"],d.tasks.map(t=>[t.login,t.task,t.done_at?"Выполнено":"В работе"]),"Пока нет заданий"));root.append(box);
  }
  function growth(value){
    const d=Math.min(1095,Math.max(0,Math.floor(value)));
    const year=Math.floor(Math.max(0,d-1)/365),offset=d-year*365;
    const week=d?Math.min(51,Math.floor((offset-1)/7)):0;
    const regular=d?year*52+week+1:0,bonus=Math.floor(d/30);
    const age=offset-week*7;
    return {d,regular,bonus,age,total:regular+bonus,branches:d+bonus*3,
      next:!d?1:week===51?366-offset:8-age};
  }
  function geometry(value){
    const g=growth(value),nodes=[],links=[],tips=[];
    // Stable positions by birth order. Pull the camera back as the colony expands.
    for(let i=0;i<g.regular;i++){
      const born=Math.floor(i/52)*365+i%52*7+1;
      nodes.push({born,bonus:false,arms:i===g.regular-1?g.age:i%52===51?8:7});
    }
    for(let i=1;i<=g.bonus;i++)nodes.push({born:i*30,bonus:true,arms:3});
    nodes.sort((a,b)=>a.born-b.born);
    const n=nodes.length,zoom=1/Math.sqrt(1+.58*Math.max(0,n-1));
    nodes.forEach((v,i)=>{
      const theta=2.399963*i+.76,r=Math.sqrt(i)*zoom;
      v.pos=[159*r*Math.cos(theta),97*r*Math.sin(theta),zoom*48*Math.sin(i*3.88)];
      v.size=23*zoom;
      const nearest=nodes.slice(0,i).map(u=>({u,d:Math.hypot(...u.pos.map((x,j)=>x-v.pos[j]))})).sort((a,b)=>a.d-b.d);
      for(const {u} of nearest.slice(0,v.bonus?3:1))links.push({v,u});
      for(let j=0;j<v.arms;j++){
        const a=i*1.72+j*2.399963-.4,length=v.size*(3.25+.7*Math.sin(i+j*3.81));
        const path=[v.pos];
        for(let l=1;l<=12;l++){
          const f=l/12,dir=a+.18*Math.sin(f*5+j)+.09*Math.sin(f*10+i+j);
          path.push([v.pos[0]+length*f*Math.cos(dir),v.pos[1]+length*f*Math.sin(dir),
            v.pos[2]+length*f*.44*Math.sin(j+2*i)]);
        }
        tips.push({path,v,hot:v.born>=g.d-6||(!v.bonus&&v.born+j>=g.d-6)});
      }
    });
    return {nodes,links,tips};
  }
  function synapse(canvas){
    const c=canvas.getContext("2d"),reduce=matchMedia("(prefers-reduced-motion: reduce)");
    let zoomView=1,yaw=0,grab=null;let model=geometry(0),day=0,visible=false,paused=reduce.matches,frame=0,last=0,time=0,tilt=0,aim=0;
    const pi=Math.PI,sin=Math.sin,cos=Math.cos;
    function draw(){
      if(!canvas.clientWidth||!c)return;
      const w=canvas.clientWidth,h=canvas.clientHeight,d=Math.min(devicePixelRatio,1.65);
      if(canvas.width!==Math.round(w*d)||canvas.height!==Math.round(h*d)){
        canvas.width=Math.round(w*d);canvas.height=Math.round(h*d);
      }
      c.setTransform(d,0,0,d,0,0);c.clearRect(0,0,w,h);
      const scale=zoomView*Math.min(w/510,h/320),angle=yaw+.2*sin(time*.45)+tilt;
      let seed=414;
      const rnd=()=>((seed=Math.imul(seed,1664525)+1013904223>>>0)/4294967296);
      function project([x,y,z]){
        const depth=z*cos(angle)-x*sin(angle),k=scale*650/(650-depth);
        return [w/2+k*(x*cos(angle)+z*sin(angle)),h/2+k*(y+depth*.09*cos(time*.4)),k,depth];
      }
      function glow([x,y],r,color,a){
        const g=c.createRadialGradient(x,y,0,x,y,r);
        g.addColorStop(0,'rgba('+color+','+a+')');g.addColorStop(1,'rgba('+color+',0)');
        c.fillStyle=g;c.fillRect(x-r,y-r,2*r,2*r);
      }
      const fire='255,93,15',ice='54,139,255';
      glow([w*.5,h*.47],h*.8,ice,.19);
      c.globalCompositeOperation="lighter";
      for(let i=0;i<195;i++){
        const p=project([(rnd()-.5)*760,(rnd()-.5)*530+8*sin(time*.4+i),rnd()*370-210]);
        const r=(.4+rnd()*1.5)*p[2];
        glow(p,r*2.7,i%5?ice:fire,.24+.19*sin(i+time));
      }
      const {nodes,links,tips}=model,n=nodes.length;
      const cores=nodes.map(v=>({p:project(v.pos),R:v.size,bonus:v.bonus,active:v.born===model.latest}));
      if(!n)cores.push({p:project([0,0,0]),R:23,active:true,bonus:false});
      c.lineCap="round";
      function trace(points,color,width){
        c.beginPath();c.moveTo(points[0][0],points[0][1]);
        for(let j=1;j<points.length;j++)c.lineTo(points[j][0],points[j][1]);
        c.lineWidth=Math.max(.35,width);c.strokeStyle=color;c.stroke();
      }
      for(const {v,u} of links){
        const at=t=>project(v.pos.map((x,k)=>x+(u.pos[k]-x)*t+sin(pi*t)*[5,12*cos(v.born),26][k]));
        const p=Array.from({length:15},(_,j)=>at(j/14));
        trace(p,v.bonus?'#ff8b194a':'#257cfa48',scale*(n>50?3:7));
        trace(p,v.bonus?'#ffc475':'#83c6ff',scale*(n>50?.9:1.6));
        glow(at((time*.28+.37*u.born)%1),scale*(n>50?4:8),v.bonus?fire:ice,1);
      }
      for(const {path,v,hot} of tips){
        const points=(n>48?path.filter((_,k)=>k%3===0):path).map(project);
        const size=v.size*points[0][2],tip=points.at(-1);
        trace(points,hot?'#ff63173d':'#267cf439',size*.24);
        trace(points,hot?'#ff954dcc':'#3577c6ba',size*.064);
        if(n<25){
          trace(points.slice(0,4),hot?'#ff601e97':'#318dee99',size*.17);
          glow(points[Math.floor((time*.48+v.born*.31)%1*(points.length-1))],size*.25,hot?fire:ice,.9);
        }
        const rr=Math.max(.78,size*.116);
        if(n<45||hot)glow(tip,rr*4,hot?fire:ice,.84);
        c.beginPath();c.arc(tip[0],tip[1],rr,0,pi*2);c.fillStyle=hot?'#ffcf89':'#94dfff';c.fill();
      }
      for(const {p,R,active,bonus} of cores.sort((a,b)=>a.p[3]-b.p[3])){
        const [x,y,k]=p,r=R*k,orange=day>0;
        glow(p,r*(bonus?4:3.1),bonus?"255,173,39":orange?fire:ice,active?.97:.66);
        c.globalCompositeOperation='source-over';
        const g=c.createRadialGradient(x-r*.28,y-r*.36,0,x,y,r);
        const cols=orange?['#fff8cd','#ffb04e','#ea470b','#701c0c','#ff9132']:['#e1faff','#61c2ff','#1556b9','#051537','#4faaff'];
        [0,.24,.63,.88,1].forEach((s,i)=>g.addColorStop(s,cols[i]));
        c.beginPath();c.arc(x,y,r,0,pi*2);c.fillStyle=g;c.fill();
        c.globalCompositeOperation='lighter';
        for(let j=0;j<(n>30?0:65);j++){
          const a=j*2.4+time*.13,b=r*Math.sqrt(rnd());
          glow([x+cos(a)*b,y+sin(a)*b],r*(.035+.13*rnd()),orange?'255,171,68':'106,198,255',.5);
        }
        glow([x-r*.29,y-r*.32],r*.56,'255,221,167',.68);
        for(let j=0;j<(bonus?3:n>25?0:2);j++){
          c.beginPath();c.ellipse(x,y,r*(bonus?1.95:1.14),r*(bonus?.87:.45),j*1.08+time*.1,0,pi*2);
          c.lineWidth=.85;c.strokeStyle=bonus?'#ffca73ec':'#ffae664d';c.stroke();
        }
      }
      c.globalCompositeOperation='source-over';
    }
    function tick(now){
      frame=0;if(!visible||paused||document.hidden)return;
      if(now-last>42){time+=Math.min(.08,(now-last)/1000);last=now;tilt+=(aim-tilt)*.1;draw();}
      frame=requestAnimationFrame(tick);
    }
    function refresh(){cancelAnimationFrame(frame);frame=0;draw();if(visible&&!paused&&!document.hidden)frame=requestAnimationFrame(tick);}
    new IntersectionObserver(([e])=>{visible=e.isIntersecting;refresh();}).observe(canvas);
    new ResizeObserver(refresh).observe(canvas);
    document.addEventListener("visibilitychange",refresh);
    $("turn").onclick=()=>{yaw+=pi/6;refresh();};
    $("in").onclick=()=>{zoomView=Math.min(3,zoomView*1.25);refresh();};
    $("out").onclick=()=>{zoomView=Math.max(.6,zoomView/1.25);refresh();};
    $("reset-camera").onclick=()=>{zoomView=1;yaw=tilt=aim=0;refresh();};
    canvas.onpointerdown=e=>{grab=e.clientX;canvas.setPointerCapture(e.pointerId);};
    canvas.onpointerup=canvas.onpointercancel=canvas.onlostpointercapture=()=>grab=null;
    canvas.onpointermove=e=>{if(grab!==null){yaw+=(e.clientX-grab)*.012;grab=e.clientX;refresh();return;}aim=(e.offsetX/canvas.clientWidth-.5)*.95;};
    canvas.onpointerleave=()=>aim=0;
    const pause=$("motion");
    function label(){pause.textContent=paused?"Запустить анимацию":"Пауза";pause.setAttribute("aria-pressed",String(paused));}
    pause.onclick=()=>{paused=!paused;label();refresh();};label();
    return days=>{day=days;model=geometry(day);model.latest=model.nodes.at(-1)?.born;refresh();};
  }
  const paintNetwork=synapse($("neural"));
  let liveDays=0,activeToday=false;
  function showGrowth(d,demo=false){
    const g=growth(d);
    const days=n=>n+" "+(n%10===1&&n%100!==11?"день":n%10>=2&&n%10<=4&&!(n%100>=12&&n%100<=14)?"дня":"дней");
    $("series").textContent=days(d);
    $("series-mode").textContent=demo?"Демонстрация роста":"Дней обучения · всего";
    $("daily").textContent=demo?"Пример без изменения прогресса":activeToday?"Сегодняшний день засчитан":d?"Заверши занятие, чтобы добавить синапс":"Заверши занятие, чтобы начать серию";
    $("remaining").textContent=d>=1095?"Трёхлетняя сеть завершена":"До нового нейрона — "+days(g.next);
    $("nodes").textContent="Нейронов "+g.total+" · из них бонусных "+g.bonus+" · Синапсов "+g.branches;
    $("meter").replaceChildren(...Array.from({length:g.age+g.next===9?8:7},(_,i)=>node("i",undefined,i<g.age?"lit":"")));
    $("milestone").textContent=d>=1095?"Все 36 бонусных нейронов открыты":"До бонусного нейрона — "+days(30-d%30);
    $("simulate").setAttribute("aria-valuetext",days(d));
    $("neural").setAttribute("aria-label",$("nodes").textContent+". Серия "+days(d));
    paintNetwork(d);
  }
  $("simulate").oninput=e=>showGrowth(Number(e.target.value),true);
  $("evolution").ontoggle=()=>{
    if($("evolution").open){$("simulate").value=Math.min(1095,liveDays);showGrowth(Number($("simulate").value),true);}
    else showGrowth(liveDays);
  };

  $("jumps").onclick=e=>{
    const jump=e.target.dataset.jump;
    if(jump===undefined)return;
    const slider=$("simulate");
    slider.value=jump.startsWith("+")||jump.startsWith("-")?Number(slider.value)+Number(jump):Number(jump);
    showGrowth(Number(slider.value),true);
  };
  async function map() {
    const [data, stats] = await Promise.all([api("/api/azs/levels"), api("/api/azs/progress")]);
    pending = explanation = view = null;
    const extra=await api("/api/azs/studio");liveDays=stats.active_days||0;activeToday=stats.active_today;$("evolution").open=false;showGrowth(liveDays);studio(extra);
    $("stats").replaceChildren(stat(stats.current_day_streak,"Дней подряд"),stat(stats.verified_xp,"Подтверждённый XP"), stat(data.levels.filter(l=>l.status==="passed").length,"Уровней освоено"),stat(stats.current_correct_streak,"Серия ответов"));
    $("bank-open").hidden = !data.can_manage_bank;
    $("teaching-open").hidden = !data.can_teach;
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
  function drawAnswerFields(q, fields, legend) {
    fields.replaceChildren();
    const instruction={single:"Выбери один ответ",multi:"Выбери все верные ответы",odd:"Найди лишнее",text:"Введи ответ",gap:"Заполни пропуски по порядку",match:"Подбери пару для каждой строки"};
    legend.textContent=instruction[q.kind]||"Ответ";
    if(["single","multi","odd"].includes(q.kind)) q.options.forEach((value,i)=>{const label=node("label",undefined,"option");const input=node("input");input.name="choice";input.type=q.kind==="multi"?"checkbox":"radio";input.value=String(i);if(q.kind!=="multi") input.required=true;label.append(input,node("span",String(value)));fields.append(label);});
    else if (q.kind==="text") fields.append(field("Твой ответ",textInput()));
    else if (q.kind==="gap") {const n=q.question_text.split("___").length-1;if(n<1)throw new Error("Invalid gap");for(let i=0;i<n;i++)fields.append(field(`Пропуск ${i+1}`,textInput()));}
    else if (q.kind==="match") q.options.forEach(value=>{const select=node("select");select.required=true;const empty=node("option","Выбери пару");empty.value="";select.append(empty);q.match_options.forEach(v=>{const option=node("option",String(v));option.value=String(v);select.append(option);});fields.append(field(String(value),select));});
    else throw new Error("Unsupported question");
  }
  $("short-study").onclick=()=>run(async()=>render(await api("/api/azs/attempts",{request_id:uuid(),count:5})));
  function render(next) {
    const practice=next.mode==="practice";
    $("progress").setAttribute("aria-valuemax",String(next.total));
    view=next; pending=explanation=null; $("next").hidden=$("retry").hidden=$("feedback").hidden=true; $("check").hidden=false; $("answers").disabled=false;
    if (next.status==="completed") {
      $("done-title").textContent=practice?"Практика завершена":"Уровень освоен!";
      $("score-text").textContent=next.correct_count+" / "+next.total;
      $("done-note").textContent=practice?"Ошибки можно разобрать на карте. Практика не открывает уровни.":"Следующий доступный уровень появится на карте.";
      $("earned").textContent=practice?"+"+next.attempt_xp+" XP за практику":`+${next.attempt_xp} XP за уровень`;show("done-view");return;}
    if(next.status!=="active" || (!practice&&next.mode!=="level") || !next.question) throw new Error("Invalid attempt");
    const q=next.question; $("level-label").textContent=practice?"Практика":`Уровень ${next.level.level_number}`; setProgress(practice?next.answered:next.correct_count,next.total); $("attempt-label").textContent=practice?"Вопрос "+q.ordinal+" из "+next.total:`Вопрос ${q.ordinal} из ${next.total} · Попытка ${next.try_number}`;
    $("difficulty").textContent=["","Лёгкий вопрос","Средний вопрос","Сложный вопрос"][q.difficulty]||"Вопрос"; $("question").textContent=q.question_text;
    drawAnswerFields(q,$("answer-fields"),$("answer-instruction"));
    show("quiz-view"); $("question").focus();
  }
  function readAnswer(q=view.question,root=$("answer-fields")) {
    if(["single","multi","odd"].includes(q.kind)) {const answer=[...root.querySelectorAll("input:checked")].map(e=>Number(e.value));if(!answer.length)throw new Error("Выбери ответ.");return answer;}
    const values=[...root.querySelectorAll("input,select")].map(e=>e.value.trim());
    if(values.some(v=>!v))throw new Error("Заполни все ответы.");
    if(q.kind==="match"&&new Set(values).size!==values.length)throw new Error("Каждая пара должна быть использована один раз.");
    return q.kind==="text"?values[0]:values;
  }
  const path = () => `/api/azs/attempts/${view.attempt_id}`;
  async function submitPending() {
    $("answers").disabled=true;$("check").hidden=true;$("retry").hidden=true;
    try {
      const result=await api(`${path()}/answers`,pending); pending=null;
      explanation=result;
      if(view.mode==="practice"){
        setProgress(result.answered,view.total);
        $("feedback").className="feedback"+(result.correct?"":" bad");
        $("feedback").textContent=(result.correct?"Верно! ":"Ошибка. ")+(result.explanation||"");
        $("feedback").hidden=$("next").hidden=false;
        $("next").textContent=result.completed?"Результат":"Дальше";return;
      }
      setProgress(result.mastered,result.total);
      $("feedback").className="feedback"+(result.correct?"":" bad");
      $("feedback").textContent=result.correct ? `Верно!${result.explanation?`\n${result.explanation}`:""}` : "Пока неверно. Этот же вопрос нужно решить правильно.";
      $("feedback").hidden=false; $("next").textContent=result.passed?"Завершить уровень":result.correct?"Следующий вопрос":"Попробовать ещё раз";$("next").hidden=false;
    } catch(err) {
      if(err instanceof ApiError && err.status===400) {pending=null;$("answers").disabled=false;$("check").hidden=false;error("Проверь формат ответа и попробуй снова.");return;}
      if(err instanceof ApiError && err.status===409) {pending=null;$("retry").hidden=true;throw err;}
      $("retry").hidden=false;throw err;
    }
  }
  const roleLabels={student:"Учащийся",teacher:"Преподаватель",editor:"Редактор",admin:"Администратор"};
  const percent=n=>n===null||n===undefined?"—":n+"%";
  function table(headers, rows, empty="Пока нет данных"){
    if(!rows.length)return node("p",empty,"muted");
    const wrap=node("div",undefined,"data-table-wrap"),el=node("table",undefined,"data-table"),head=node("thead"),h=node("tr");
    headers.forEach(v=>{const cell=node("th",v);cell.scope="col";h.append(cell);});head.append(h);el.append(head);
    const body=node("tbody");rows.forEach(row=>{const tr=node("tr");row.forEach(v=>tr.append(node("td",v===null||v===undefined?"—":String(v))));body.append(tr);});el.append(body);wrap.append(el);return wrap;
  }
  async function profileScreen(){
    const d=await api("/api/azs/me");
    $("profile-name").textContent=d.login+" · "+(roleLabels[d.role]||d.role);
    $("profile-stats").replaceChildren(stat(d.verified.verified_xp,"Подтверждённый XP"),stat(d.levels.passed,"Освоено уровней"),
      stat(percent(d.stats.first_accuracy),"Верно с первого раза"),stat(d.stats.mistakes,"Ошибок в заданиях"),
      stat(d.achievements.current_day_streak,"Дней подряд"),stat(d.review_due,"Вопросов для повторения"));
    $("profile-groups").textContent=d.groups.length?"Учебные группы: "+d.groups.map(g=>g.title).join(", "):"Ты пока не состоишь в учебных группах.";
    $("profile-review").textContent="Работа над ошибками · "+d.review_due;
    const max=Math.max(1,...d.daily.map(r=>Number(r.xp)));
    $("activity-chart").replaceChildren(...d.daily.map(r=>{
      const item=node("div",undefined,"activity-day"), track=node("div",undefined,"activity-track"), bar=node("div",undefined,"activity-bar");
      const date=String(r.day).slice(5).split("-").reverse().join(".");
      bar.style.height=(100*Number(r.xp)/max)+"%";track.append(bar);
      item.title=date+": "+r.xp+" XP, ошибок "+r.mistakes;
      item.append(node("strong",r.xp),track,node("span",date));return item;
    }));
    $("section-stats").replaceChildren(table(["Раздел","С первого раза","Точность","Ошибки"],
      d.sections.map(r=>[r.title,r.first_correct+"/"+r.first_total,percent(r.first_accuracy),r.mistakes])));
    const medals=d.achievements.medals,box=node("div",undefined,"medal-list");
    const medalLabels={lessons:"Заданий",correct_streak:"Верных подряд",day_streak:"Дней подряд"};
    medals.items.forEach(m=>box.append(node("span",(m.earned?"✓ ":"")+medalLabels[m.category]+" "+m.progress+"/"+m.threshold,"medal"+(m.earned?" earned-medal":""))));
    $("profile-achievements").replaceChildren(node("p","Получено "+medals.earned_count+" из "+medals.total),box);
    show("profile-view");
  }
  $("profile-open").onclick=()=>run(profileScreen);
  $("profile-back").onclick=()=>run(map);
  let reviewQuestion=null,reviewPending=null;
  async function reviewScreen(){
    reviewQuestion=reviewPending=null;
    const d=await api("/api/azs/review"),root=$("review-list");root.replaceChildren();
    root.append(node("p",d.total?"В очереди: "+d.total:"На сегодня всё. После верного ответа вопрос вернётся через 1, 3, 7, 14, затем каждые 30 дней."));
    for(const q of d.items){
      const card=node("article",undefined,"bank-question"),start=node("button","Повторить","secondary");start.type="button";
      card.append(node("strong",q.question_text),node("p","Ошибок: "+q.mistakes+" · "+["","Лёгкий","Средний","Сложный"][q.difficulty]),start);
      start.onclick=()=>run(()=>openReview(q));root.append(card);
    }
    show("review-view");
  }
  function reviewPath(q){return "/api/azs/review/"+encodeURIComponent(q.question_id)+"/"+q.question_version;}
  async function openReview(q){
    reviewQuestion=await api(reviewPath(q));reviewPending=null;
    $("review-question").textContent=reviewQuestion.question_text;
    drawAnswerFields(reviewQuestion,$("review-fields"),$("review-instruction"));
    $("review-fields-wrap").disabled=false;$("review-feedback").hidden=true;$("review-continue").hidden=true;
    $("review-check").hidden=false;$("review-check").textContent="Проверить ответ";show("review-question-view");$("review-question").focus();
  }
  $("review-open").onclick=$("profile-review").onclick=()=>run(reviewScreen);
  $("review-back").onclick=()=>run(map);
  $("review-question-back").onclick=$("review-continue").onclick=()=>run(reviewScreen);
  $("review-form").onsubmit=e=>{
    e.preventDefault();if(busy||!reviewQuestion)return;
    if(!reviewPending){try{reviewPending={submission_id:uuid(),answer:readAnswer(reviewQuestion,$("review-fields"))};}catch(err){error(err.message);return;}}
    run(async()=>{
      $("review-fields-wrap").disabled=true;
      try{
        const r=await api(reviewPath(reviewQuestion),reviewPending);reviewPending=null;
        $("review-feedback").hidden=false;$("review-feedback").className="feedback"+(r.correct?"":" bad");
        $("review-feedback").textContent=r.correct?"Верно! "+r.explanation:"Пока неверно. Попробуй ещё раз.";
        if(r.correct){$("review-check").hidden=true;$("review-continue").hidden=false;}
        else{$("review-fields-wrap").disabled=false;$("review-check").textContent="Попробовать ещё раз";}
      }catch(err){
        if(err instanceof ApiError&&[400,404,409].includes(err.status)){reviewPending=null;$("review-fields-wrap").disabled=false;}
        $("review-check").textContent=reviewPending?"Повторить отправку":"Проверить ответ";
        throw err;
      }
    });
  };
  let editingGroup=null, groupCatalog=[], accountCatalog=[];
  async function teachingScreen(selected){
    const d=await api("/api/azs/teaching");
    groupCatalog=d.groups;
    const select=$("teaching-group");
    select.replaceChildren(new Option("Выбрать группу",""),...d.groups.map(g=>new Option(g.title+" · "+g.members+(g.active?"":" (архив)"),g.id)));
    select.value=selected&&d.groups.some(g=>g.id===selected)?selected:d.groups[0]?.id||"";
    $("manage-panel").hidden=!d.can_manage;
    $("manage-status").textContent="";
    if(d.can_manage){
      const a=await api("/api/azs/manage/accounts");accountCatalog=a.accounts;
      $("member-account").replaceChildren(...a.accounts.map(x=>new Option(x.login,x.login)));
      $("role-account").replaceChildren(...a.accounts.filter(x=>x.role!=="admin").map(x=>new Option(x.login,x.login)));
      $("group-teacher").replaceChildren(new Option("Не назначен",""),...a.accounts.filter(x=>x.role==="teacher").map(x=>new Option(x.login,x.login)));
      $("role-account").onchange=()=>{
        $("role-value").value=accountCatalog.find(a=>a.login===$("role-account").value)?.role||"student";
      };
      $("role-account").onchange();
      if(a.truncated)$("manage-status").textContent="Показаны первые 500 аккаунтов.";
    }
    await selectTeachingGroup();
    show("teaching-view");
  }
  function groupEditor(g){
    editingGroup=g?.id||null;
    $("group-title").value=g?.title||"";$("group-teacher").value=g?.teacher_login||"";
    $("group-active").checked=g?.active??true;
  }
  async function selectTeachingGroup(){
    const id=$("teaching-group").value,root=$("teaching-content");
    root.replaceChildren();
    if(!id){root.append(node("p","Нет выбранной учебной группы.","muted"));groupEditor(null);return;}
    const d=await api("/api/azs/teaching/"+id);
    const cards=node("div",undefined,"stats");
    cards.append(stat(d.members,"Участников"),stat(d.totals.passed,"Освоено уровней"),stat(percent(d.totals.first_accuracy),"Верно с первого раза"));
    root.append(cards,node("h2","Успеваемость учащихся"),
      table(["Аккаунт","XP","Уровни","Точность","Ошибки","К повторению","Последний результат"],
        d.learners.map(r=>[r.login,r.xp,r.passed,percent(r.first_accuracy),r.mistakes,r.review_due,r.last_activity?String(r.last_activity).slice(0,10):"—"]),
        "В группе пока нет участников."));
    teacherTools(d,root,id);groupEditor(d.group);
  }
  $("teaching-open").onclick=()=>run(()=>teachingScreen());
  $("teaching-back").onclick=()=>run(map);
  $("teaching-refresh").onclick=()=>run(()=>teachingScreen($("teaching-group").value));
  $("teaching-group").onchange=()=>run(selectTeachingGroup);
  $("group-new").onclick=()=>{groupEditor(null);$("group-title").focus();};
  $("group-save").onclick=()=>run(async()=>{
    const r=await api("/api/azs/manage/group",{id:editingGroup,title:$("group-title").value,teacher_login:$("group-teacher").value||null,active:$("group-active").checked});
    await teachingScreen(r.id);$("manage-status").textContent="Группа сохранена.";
  });
  async function membership(member){
    if(!$("teaching-group").value||!$("member-account").value){error("Выбери группу и аккаунт");return;}
    const id=$("teaching-group").value;
    await api("/api/azs/manage/member",{group_id:id,login:$("member-account").value,member});
    await teachingScreen(id);$("manage-status").textContent=member?"Участник добавлен.":"Участник удалён из группы.";
  }
  $("member-add").onclick=()=>run(()=>membership(true));
  $("member-remove").onclick=()=>run(()=>membership(false));
  $("role-save").onclick=()=>run(async()=>{
    if(!$("role-account").value){error("Выбери аккаунт");return;}
    await api("/api/azs/manage/role",{login:$("role-account").value,role:$("role-value").value});
    await teachingScreen($("teaching-group").value);$("manage-status").textContent="Роль сохранена.";
  });
  $("login-form").addEventListener("submit",e=>{e.preventDefault();run(async()=>{token=$("token").value.trim();$("token").value="";await map();});});
  $("logout").addEventListener("click",logout);
  $("back").addEventListener("click",()=>run(map)); $("done-back").addEventListener("click",()=>run(map));
  $("answer-form").addEventListener("submit",e=>{e.preventDefault();if(busy||pending||explanation||!view?.question)return;let answer;try{answer=readAnswer();}catch(err){error(err.message);return;}pending={ordinal:view.question.ordinal,answer};if(view.mode==="level")pending.submission_id=uuid();run(submitPending);});
  $("retry").addEventListener("click",()=>{if(pending)run(submitPending);});
  $("next").addEventListener("click",()=>run(async()=>{const next=await api(path());render(next);}));
})();
