'use strict'
const $=s=>document.querySelector(s), view=$('#view'), labels=['Обзор','Пользователи','Разделы','Вопросы','Импорт и экспорт','Оформление','Уведомления'],roles={owner:'Владелец',admin:'Администратор',editor:'Автор (редактор)',student:'Ученик'}
const esc=s=>String(s??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')
const id=()=>crypto.randomUUID(), count=d=>d.modules.reduce((a,m)=>a+m.questions.length,0)
let data,d,page=0,mi=0,timer,pending=0
function msg(t){$('#msg').textContent=t;clearTimeout(timer);timer=setTimeout(()=>$('#msg').textContent='',5500)}
async function api(op,obj={}){
 const r=await fetch('/api/panel/'+op,{method:'POST',headers:{Authorization:'Bearer '+sessionStorage.getItem('zbr-session'),'Content-Type':'application/json'},body:JSON.stringify(obj)})
 if(!r.ok)throw Error((await r.json().catch(()=>({}))).detail||'Ошибка сервера. Проверь размер файла.')
 return op==='export'?r.blob():r.json()
}
const btn=(text,action,cl='')=>`<button type="button" class="${cl}" data-action="${action}">${text}</button>`
const field=(label,k,v='',type='text')=>`<label>${label}${type==='area'?`<textarea rows="3" id="${k}">${esc(v)}</textarea>`:`<input type="${type}" id="${k}" value="${esc(v)}">`}</label>`
const select=(key,opts,value)=>`<select id="${key}">${Object.entries(opts).map(([k,v])=>`<option value="${esc(k)}" ${k==value?'selected':''}>${esc(v)}</option>`).join('')}</select>`
const val=k=>$('#'+k).value.trim(), mods=()=>d.modules, cur=()=>mods()[mi]
const file=(key,url='')=>`<div><input type="hidden" id="${key}" value="${esc(url)}"><img ${url?'src="'+esc(url)+'"':''}><input type="file" accept="image/*" data-img="${key}">${btn('Убрать','clear:'+key)}</div>`
const save=()=>btn('Сохранить','save','save')+' '+btn('Отмена','cancel')
async function load(){data=await api('load');render()}
function render(){
 d=structuredClone(data.course);mi=Math.min(mi,mods().length-1)
 const editor=data.role==='editor'
 $('nav').innerHTML=labels.map((v,i)=>editor&&[1,5,6].includes(i)?'':btn(v,'page:'+i,i===page?'active':'')).join('')
 const users=data.users,total=k=>users.reduce((a,u)=>a+u[k],0)
 const cards={'Разделы':mods().length,'Вопросы':count(d)}
 if(!editor)Object.assign(cards,{'Ученики и команда':users.length,'Ответы':total('answers'),'Точность':total('answers')?Math.round(total('correct')*100/total('answers'))+'%':'—'})
 const b=d.brand,n=d.notice
 view.innerHTML=`<small>${esc(data.login)} · ${roles[data.role]} · версия курса ${data.rev}</small><h1>${labels[page]}</h1>`+[
 ()=>`<section style="background:#dfeadf">${Object.entries(cards).map(([k,v])=>`<div>${k}<b>${v}</b></div>`).join('')}</section>${editor?'':'<article><h2>Занятия за неделю</h2>'+week(users)+'</article>'}<article><h2>Учебная программа</h2><p>Пустые разделы видны только в панели. После сохранения ученики увидят изменения при следующей загрузке.</p>${btn('Добавить вопрос','question:-1','save')} ${btn('Создать раздел','module:-1')}</article>`,
 ()=>field('Поиск по логину','search')+'<div id="list"></div>',
 ()=>btn('+ Раздел','module:-1','save')+mods().map((m,i)=>`<section><div><strong>${i+1}. ${esc(m.title)}</strong><br>Основных — ${m.questions.length} · связанных — ${related(m).length}</div>${btn('↑','up:'+i)}${btn('↓','down:'+i)}${btn('Изменить','module:'+i)}${btn('Вопросы','open:'+i)}${btn('Удалить','delm:'+i,'danger')}</section>`).join(''),
 ()=>select('module',mods().map(m=>m.title),mi)+field('Поиск по теме или вопросу','search')+btn('+ Вопрос','question:-1','save')+'<div id="list"></div>',
 ()=>`<article><h2>Вопросы из Word или Excel</h2><p>Первая таблица DOCX или активный лист XLSX. Одна строка — один вопрос. В столбце «Ответ» укажи 2 для одного верного варианта или 1;3 для нескольких. Совпадения по тексту в разделе будут пропущены.</p><p><a href="/questions.docx" download>Шаблон Word</a> · <a href="/questions.xlsx" download>Шаблон Excel</a></p>Раздел для строк без названия раздела${select('dest',mods().map(m=>m.title),mi)}<br><p>Вертикально — поле слева, значение справа. Каждый блок начинается со строки «Вопрос».</p><a download href="/vertical.docx">Вертикальный Word</a> · <a download href="/vertical.xlsx">Вертикальный Excel</a>${select('layout',{auto:'Определить автоматически',vertical:'Вертикально',horizontal:'Горизонтально'},'auto')}<input type="file" id="sheet"  accept=".xlsx,.docx">${btn('Проверить файл','import','save')}</article><article><h2>Полный курс</h2><p>Для массовой правки скачай XLSX и загрузи его выше. Сохрани заголовки и ID для замены вопросов. Новым строкам оставь ID пустым. Разделитель — |. Для match запиши две колонки пар в одинаковом порядке, для gap — ответы по порядку, для odd — номер лишнего варианта.</p>${btn('Скачать курс в Excel','export')}</article>`,
 ()=>'<article>'+field('Приветствие','title',b.title)+field('Основной цвет','color',b.color,'color')+'Иллюстрация вместо Выготского'+file('image',b.image)+save()+'</article>',
 ()=>rulesPanel()+'<article>Объявление на главной странице ЗБР. Даты включительно по времени устройства. Оставь текст пустым, чтобы снять объявление.'+field('Сообщение','text',n.text,'area')+field('С','start',n.start,'date')+field('По','end',n.end,'date')+save()+'</article>'
 ][page]()
 if($('#search')){$('#search').oninput=list;list()}
 if($('#module'))$('#module').onchange=e=>{mi=+e.target.value;render()}
}
function week(users){
 const days=Array.from({length:7},(_,i)=>{let t=new Date();t.setDate(t.getDate()+i-6);let k=t.toLocaleDateString('sv-SE');return [k,users.reduce((a,u)=>a+(u.days[k]||0),0)]})
 return days.map(([k,n])=>`<div class="row">${k.slice(5)}<div class="bar grow"><i style="width:${100*n/Math.max(1,...days.map(x=>x[1]))}%"></i></div>${n}</div>`).join('')
}
function related(m){return mods().flatMap((v,i)=>v.questions.filter(x=>x.also?.includes(m.id)).map(x=>({x,i})))}
function list(){
 const match=s=>s.toLowerCase().includes(val('search').toLowerCase())
 $('#list').innerHTML=(page===1?data.users.map((u,i)=>!match(u.login)?'':`<article><details><summary>${esc(u.login)} · ${roles[u.role]} · ${u.xp} XP</summary><p>Верные ответы — ${u.correct} из ${u.answers} · экзамены — ${u.examCount}</p>${mods().map(m=>u.modules[m.id]?`<p>${esc(m.title)} · лучший результат ${u.modules[m.id].best}%</p>`:'').join('')}${data.role==='owner'&&u.role!=='owner'?select('role'+i,{student:'Ученик',editor:'Автор (редактор)',admin:'Администратор'},u.role)+btn('Изменить роль','role:'+i):''}</details></article>`):cur().questions.map((q,i)=>!match(q.question+' '+(q.topic||''))?'':`<section><div><small>${esc(q.topic)} · Уровень ${q.level||1}</small><br>${esc(q.question)}</div>${btn('Изменить','question:'+i)}${btn('Удалить','delq:'+i,'danger')}</section>`)).join('')||'<article>Нет основных записей</article>'
 if(page===3)for(const {x,i} of related(cur()))if(match(x.question))$('#list').insertAdjacentHTML('beforeend',`<section><div>${esc(x.question)}</div>${btn('Открыть в разделе «'+esc(mods()[i].title)+'»','open:'+i)}</section>`)
}
let mode='',index
function option(s='',p='',yes=false){
 const key='p'+id()
 return `<article class="option"><div class="row"><input aria-label="Верный" type="checkbox" ${yes?'checked':''}><input class="grow" placeholder="Ответ" value="${esc(s)}">${btn('×','remove')}</div>${file(key,p)}</article>`
}
function edit(action,i){
 mode=action;index=i
 if(mode==='module'){
 const m=mods()[i]||{}
 view.innerHTML='<h1>Раздел</h1><article>'+field('Название','title',m.title)+field('Описание','description',m.description)+field('Символ','symbol',m.symbol||'Ψ')+save()+'</article>'
 return
 }
 const x=cur().questions[i]||{options:[],answer:[]}
 view.innerHTML='<h1>Конструктор вопроса</h1><article>Раздел'+select('target',mods().map(m=>m.title),mi)+'<details><summary>Дополнительные разделы</summary>'+mods().map(m=>`<label><input class="also" type="checkbox" value="${m.id}" ${x.also?.includes(m.id)?'checked':''}> ${esc(m.title)}</label>`).join('')+'</details>'+field('Тема внутри раздела','topic',x.topic)+'Сложность'+select('level',{1:'1 · Базовая',2:'2 · Средняя',3:'3 · Высокая'},x.level)+field('Вопрос','question',x.question,'area')+file('image',x.image)+'Тип'+select('type',{single:'Один правильный',multi:'Несколько правильных',text:'Вписать ответ',odd:'Убери лишнее',match:'Найди пару',gap:'Заполни пропуск в тексте'},x.type)+'<div id="variants"><p id="choicehint">Отметь верные ответы галочкой</p><div id="options">'+(x.type!=='match'&&x.options.length?x.options.map((o,j)=>option(o,x.pictures?.[j],x.answer.includes(j))).join(''):option()+option())+'</div>'+btn('+ Вариант','add')+'</div><div id="typed">'+field('Допустимые ответы через |','answer',x.type==='text'?x.answer.join('|'):'')+'</div><div id="pairs">Введи от 2 до 10 пар, каждую с новой строки. Слева и справа от знака | должны быть разные для каждой строки значения.'+field('Пример — Выготский | Зона ближайшего развития','pairsText',x.type==='match'?x.options.map((v,i)=>v+' | '+x.answer[i]).join('\n'):'','area')+'</div><div id="gaps">Обозначь каждый пропуск в вопросе тремя подчёркиваниями ___ . Например, «Автор теории ___ — Л. С. ___».'+field('Ответы по порядку через |','gapText',x.type==='gap'?x.answer.join('|'):'','area')+'</div>'+field('Пояснение','explanation',x.explanation,'area')+save()+'</article>'
 $('#type').onchange=()=>{
 const t=val('type')
 $('#variants').hidden=['text','match','gap'].includes(t)
 $('#typed').hidden=t!=='text';$('#pairs').hidden=t!=='match';$('#gaps').hidden=t!=='gap'
 $('#choicehint').textContent=t==='odd'?'Отметь только один лишний вариант':'Отметь верные ответы галочкой'
 }
 $('#type').onchange()
}
async function commit(){
 if(pending)throw Error('Дождись загрузки фотографий')
 const r=await api('save',{course:d,rev:data.rev})
 data.course=d;data.rev=r.rev;mode='';render();msg('Курс сохранён')
}
async function run(button){
 let [a,k]=button.dataset.action.split(':'),i=+k
 if(a==='newrule')return $('#rules').insertAdjacentHTML('beforeend',ruleRow({time:'22:00',case:'miss',pick:-1}))
 if(a==='droprule')return button.closest('.rule').remove()
 if(a==='page'||a==='open'||a==='cancel'){mode='';if(a==='open')mi=i;if(a!=='cancel')page=a==='open'?3:i;render();return}
 if(a==='module'||a==='question'){edit(a,i);window.scrollTo(0,0);return}
 if(a==='add')return $('#options').insertAdjacentHTML('beforeend',option())
 if(a==='remove')return button.closest('.option').remove()
 if(a==='clear'){const f=$('#'+k);f.value='';f.nextElementSibling.removeAttribute('src');f.parentElement.querySelector('[type=file]').value='';return}
 if(a==='role'){
 const login=data.users[i].login,role=val('role'+i)
 if(confirm(login+' → '+roles[role]+'?')){await api('role',{login,role});await load();msg('Роль изменена')}
 return
 }
 if(a==='export'){
 const link=document.createElement('a');link.href=URL.createObjectURL(await api('export'));link.download='ZBR.xlsx';link.click();setTimeout(()=>URL.revokeObjectURL(link.href),30000);return
 }
 if(a==='import'){
 const r=await api('import',{rev:data.rev,layout:val('layout'),target:mods()[+val('dest')].id,file:await encode($('#sheet').files[0])})
 d.modules=r.modules
 view.innerHTML='<article><h2>К добавлению или замене — '+r.count+'</h2><p>Пропущено повторов — '+r.skipped+'</p><p>Вопросов после импорта — '+count(d)+'</p>'+(r.count?save():btn('Назад','cancel'))+r.modules.map(m=>({...m,questions:m.questions.filter(x=>r.changed.includes(x.id))})).filter(m=>m.questions.length).map(m=>'<details open><summary>'+esc(m.title)+' · '+m.questions.length+'</summary>'+m.questions.map(q=>'<p><b>'+esc(q.question)+'</b><br>'+esc(q.type)+' · '+esc(q.options.join(' / '))+'<br>Ответ — '+esc(q.answer.map(v=>typeof v==='number'?q.options[v]:v).join(', '))+'</p>').join('')+'</details>').join('')+'</article>';return
 }
 d=page===4?d:structuredClone(data.course)
 if(a==='delm'||a==='delq'){
 if(!confirm(a==='delm'?'Удалить раздел «'+mods()[i].title+'» и вопросы без других разделов?':'Удалить вопрос из всех разделов?'))return
 if(a==='delm'){
 const [old]=mods().splice(i,1)
 for(const m of mods())for(const x of m.questions)x.also=(x.also||[]).filter(k=>k!==old.id)
 for(const x of old.questions)if(x.also?.length){const next=x.also.shift();mods().find(m=>m.id===next).questions.push(x)}
 }else cur().questions.splice(i,1)
 }else if(a==='up'||a==='down'){
 const j=i+(a==='up'?-1:1);if(!mods()[j])return
 mods().splice(j,0,mods().splice(i,1)[0])
 }else if(a==='save'){
 if(mode==='module'){
 const m=mods()[index]||{id:id(),questions:[],theme:'sage'}
 if(mods().some(v=>v!==m&&v.title===val('title')))throw Error('Название уже занято')
 Object.assign(m,{title:val('title'),description:val('description'),symbol:val('symbol')})
 if(index<0)mods().push(m)
 }else if(mode==='question'){
 const t=val('type'),rows=['match','text','gap'].includes(t)?[]:[...document.querySelectorAll('.option')]
 const x={id:cur().questions[index]?.id||id(),question:val('question'),explanation:val('explanation'),type:t,topic:val('topic'),level:+val('level'),image:val('image'),options:rows.map(r=>r.querySelector('.grow').value.trim()),pictures:rows.map(r=>r.querySelector('[type=hidden]').value),answer:t==='text'?val('answer').split('|').map(s=>s.trim()):rows.flatMap((r,j)=>r.querySelector('[type=checkbox]').checked?[j]:[])}
 if(t==='gap')x.answer=val('gapText').split('|').map(v=>v.trim())
 if(t==='match'){
 const pairs=val('pairsText').split(/\n/).filter(v=>v.trim()).map(v=>v.split('|').map(w=>w.trim()))
 if(pairs.some(pair=>pair.length!==2))throw Error('Для каждой пары нужен один знак |')
 x.options=pairs.map(v=>v[0]);x.answer=pairs.map(v=>v[1])
 }
 const to=+val('target')
 x.also=[...document.querySelectorAll('.also:checked')].map(e=>e.value).filter(k=>k!==mods()[to].id)
 if(index>=0)cur().questions.splice(index,1)
 const dest=mods()[to].questions
 dest.splice(to===mi&&index>=0?index:dest.length,0,x)
 }else if(page===5)d.brand={title:val('title'),color:val('color'),image:val('image')}
 else if(page===6){
 d.rules=[...document.querySelectorAll('.rule')].map(e=>({time:e.querySelector('input').value,case:e.querySelector('select').value,pick:+e.querySelectorAll('select')[1].value}))
 d.notice={text:val('text'),start:val('start'),end:val('end')}}
 }
 await commit()
}
function encode(f){
 if(!f||f.size>1250000)throw Error('Выбери файл до 1,25 МБ')
 return new Promise((ok,no)=>{const reader=new FileReader();reader.onload=()=>ok(reader.result.split(',')[1]);reader.onerror=no;reader.readAsDataURL(f)})
}
document.onchange=async e=>{
 const key=e.target.dataset.img;if(!key)return
 const input=$('#'+key)
 pending++
 try{const r=await api('image',{file:await encode(e.target.files[0])});input.value=r.url;input.nextElementSibling.src=r.url}
 catch(err){msg(err.message)}finally{pending--}
}
document.onclick=async e=>{
 const b=e.target.closest('[data-action]');if(!b)return
 b.disabled=true
 try{await run(b)}catch(err){msg(err.message)}finally{b.disabled=false}
}
load().catch(e=>view.textContent=e.message+' · Открой панель из своего профиля ЗБР.')

function ruleRow(r){
 const names=Object.fromEntries(data.phrases.map((p,i)=>[i,(i+1)+' · '+p]))
 return `<article class="rule">Время игрока<input type="time" value="${esc(r.time)}">${select(id(),{miss:'Нет урока сегодня',done:'Урок уже пройден',team:'Забег есть, свой урок не пройден',any:'Любой результат'},r.case)}${select(id(),{'-1':'Автоматически по времени и ситуации',...names},r.pick)}${btn('Удалить правило','droprule')}</article>`
}
function rulesPanel(){
 return `<article><h2>Telegram · ${data.ready?'токен задан':'токен не задан'}</h2>Отправлено — ${data.sent} · Ошибок — ${data.failed}<p>Только подписавшимся игрокам. При совпадении времени срабатывает первое подходящее правило. Удали правила для отключения и нажми «Сохранить» ниже.</p><div id="rules">${(d.rules||[]).map(ruleRow).join('')}</div>${btn('+ Правило','newrule')}<details><summary>50 текстов</summary><ol>${data.phrases.map(p=>'<li>'+esc(p)+'</li>').join('')}</ol></details></article>`
}
