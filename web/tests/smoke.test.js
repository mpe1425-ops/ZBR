/* Run from repo root: node tests/smoke.test.js
   Tests application data and session logic without a real browser. */
const assert=require("node:assert/strict"),vm=require("node:vm"),fs=require("node:fs"),path=require("node:path");
const root=path.join(__dirname,".."),storage={};const nodes=new Map();
const element=()=>({innerHTML:"",textContent:"",classList:{add(){},remove(){},toggle(){}},addEventListener(){},querySelector(){return element()}});
const document={body:element(),querySelector(sel){if(sel==="#typed-answer"){return null}if(sel==="#search-modules"){return element()}if(!nodes.has(sel))nodes.set(sel,element());return nodes.get(sel)},addEventListener(){}};
const location={hash:"#home",protocol:"file:"};
const ctx=vm.createContext({console,document,window:{addEventListener(){},scrollTo(){}},location,history:{replaceState(){}},navigator:{},localStorage:{getItem:k=>storage[k],setItem:(k,v)=>storage[k]=v},clearTimeout,setTimeout,Date,Intl});
function run(src){return vm.runInContext(src,ctx)}
for(const file of ["questions.js","app.js"])run(fs.readFileSync(path.join(root,file),"utf8"));
assert.equal(run("ZBR_MODULES.length"),12);assert.equal(run("all.length"),36);
assert.equal(run("new Set(all.map(q=>q.id)).size"),36);
assert.equal(run("all.every(q=>q.answer.length>0&&(q.type==='text'||q.answer.every(i=>i>=0&&i<q.options.length)))"),true);
assert.match(nodes.get("#app").innerHTML,/Твоя зона развития/);
run("startModule('general'); session.selected=[1]; checkAnswer(); nextQuestion()");
assert.equal(run("session.results[0].correct"),true);
run("session.selected=[0,1,2]; checkAnswer(); nextQuestion(); session.typed='  ВНИМАНИЕ '; checkAnswer(); nextQuestion()");
assert.equal(run("session.summary.correct"),3);assert.equal(run("state.xp"),35);assert.equal(run("todayCount()"),1);assert.equal(run("daysInRow()"),1);
assert.equal(JSON.parse(storage["zbr-progress-v1"]).xp,35);
run("startModule('development'); session.selected=[0]; checkAnswer(); nextQuestion(); session.selected=[1]; checkAnswer(); nextQuestion(); session.typed='Эриксон'; checkAnswer(); nextQuestion()");
assert.equal(run("state.errors.includes('d1')"),true);
run("startSession('Повторение',state.errors.map(id=>questionMap.get(id)),'review'); session.selected=[1]; checkAnswer(); nextQuestion()");
assert.equal(run("state.errors.length"),0);
assert.equal(run("daysInRow()"),1);assert.equal(run("todayCount()"),3);
run("startExam()");assert.equal(run("session.questions.length"),12);assert.equal(run("new Set(session.questions.map(q=>q.moduleId)).size"),12);
assert.equal(run("completeCount()"),2);assert.equal(run("state.correct"),6);
for(const page of ["home","modules","review","stats","settings"])assert.equal(run("typeof "+page+"()"),"string");
assert.equal(run("normalized(' ЭРИКСОН. ')"),"эриксон");
console.log("PASS: 12 modules, 36 questions, all 3 answer types, XP, persistence, error review, streak, exam, page rendering.");
if(process.env.ZBR_LOCAL_TEST){
 Object.assign(ctx,{sessionStorage:{getItem(){},setItem(){}},AbortSignal,FormData:class{*[Symbol.iterator](){yield* [['login','student'],['password','testing-only-123']] }},fetch:(u,opts)=>fetch('http://127.0.0.1:8182'+u,opts)})
 ctx.window.window=ctx.window
 run("location.hash='#settings'")
 run(fs.readFileSync(path.join(root,'account.js'),'utf8'))
 ;(async()=>{
 await nodes.get('#auth').onsubmit({target:{querySelectorAll:()=>[]},submitter:{value:'register'},preventDefault(){}})
 assert.match(nodes.get('#account').innerHTML,/student/)
 run("state.xp=123; save()")
 for(let i=0;i<60&&nodes.get('#sync').textContent!=='Сохранено';i++)await new Promise(r=>setTimeout(r,50))
 assert.equal(nodes.get('#sync').textContent,'Сохранено')
 const r=await ctx.fetch('/api/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({login:'student',password:'testing-only-123'})})
 assert.equal((await r.json()).state.xp,123)
 console.log('UI + API OK')
 })()
}
for(const [type,options,answer] of [['match',['a','b'],['X','Y']],['gap',[],['X','Y']],['odd',['a','b','c'],[2]]]){
 const x={type,options,answer,id:type,question:'___ и ___',explanation:''}
 run('startSession("Test",['+JSON.stringify(x)+'],"review")')
 assert.equal(run('complete(session.questions[0])'),false)
 assert.ok(run('quiz()').includes(type==='odd'?'Убери лишнее':'data-piece'))
 assert.equal(run('session.selected=["wrong","wrong"];answerCorrect(session.questions[0])'),false)
 run('session.selected='+JSON.stringify(answer)+';checkAnswer()')
 assert.equal(run('session.results[0].correct'),true)
}
console.log('Interactive types OK')
run('ZBR_MODULES[1].questions.push(ZBR_MODULES[0].questions[0])')
assert.equal(run('mixBank(ZBR_MODULES.map(m=>m.id)).length'),36)
assert.equal(run('mixBank([ZBR_MODULES[1].id]).length'),4)
assert.equal(run('badges().split(/<progress /).length-1'),20)
console.log('Mixed bank and medals OK')
