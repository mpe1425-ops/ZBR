(()=>{
let token=sessionStorage.getItem('zbr-session')||'', login='', rev=0, busy=false, dirty=false, status=''
let ticket='', tg=null, launchError=''
const launch=new URLSearchParams(location.hash.slice(1)).get('tgWebAppData')
const label=document.querySelector('.version')
function note(s){
  status=s
  label.textContent=login?login+' · '+s:'ЗБР / гостевой режим'
  $('#settings-button').textContent=login?login[0].toUpperCase():'Я'
  if($('#sync'))$('#sync').textContent=s
}
async function request(action,data={}){
  const res=await fetch('/api/'+action,{method:'POST',headers:{'Content-Type':'application/json',Authorization:'Bearer '+token},body:JSON.stringify(data),signal:AbortSignal.timeout(12000)})
  if(!res.ok){
    const detail=(await res.json().catch(()=>({}))).detail
    throw Error(typeof detail==='string'?detail:'Ошибка сервера. Попробуй ещё раз.')
  }
  return res.json()
}
function enter(p){
  login=p.login; token=p.token; rev=p.rev; state=p.state
  sessionStorage.setItem('zbr-session',token)
  refreshDuo()
  request('panel/access').then(p=>{if(p.role!=='student'&&!document.getElementById('control'))document.querySelector('.top-actions').insertAdjacentHTML('afterbegin','<a id="control" href="/admin.html" style="font-weight:700;font-size:13px">Панель</a>')}).catch(()=>{})
  session=null; note('Сохранено');render()
}
async function sync(){
  if(busy)return
  busy=true
  try{
    while(dirty){
      dirty=false;note('Сохраняем…')
      rev=(await request('save',{state,rev})).rev
      if(duo?.friend)refreshDuo()
    }
    note('Сохранено')
  }catch(e){dirty=true;note('Не сохранено');toast(e.message)}
  finally{busy=false}
}
window.cloudSave=()=>{if(!login)return false; dirty=true;sync();return true}
window.addEventListener('beforeunload',e=>{if(dirty||busy){e.preventDefault();e.returnValue=''}})
window.addEventListener('online',()=>{if(dirty)sync()})
window.accountPanel=()=>{
  const el=$('#account')
  el.innerHTML=`<section class="wide-card settings-section"><h2>${login?'Профиль · '+esc(login):'Мой профиль'}</h2>
  ${login?`<p id="sync">${status}</p><p>Чтобы увидеть изменения с другого устройства, обнови страницу после сохранения.</p>
  <div class="option-row"><button class="btn outline" id="retry">Повторить сохранение</button><button class="btn outline" id="leave">Выйти</button></div>`:
  `<p>Сейчас ты гость. При регистрации в профиль попадут твои текущие ${state.xp} XP, результаты и настройки. Вход в существующий профиль загрузит его данные. Гостевая копия останется в браузере.</p>
  <form id="auth"><label>Логин<input required name="login" autocomplete="username" minlength="3" maxlength="32" placeholder="Например, lev_01"></label>
  <label>Пароль<input required name="password" autocomplete="current-password" type="password" minlength="12" maxlength="128" placeholder="От 12 символов"></label>
  <div class="option-row"><button class="btn outline" value="login">Войти</button><button class="btn outline" value="register">Создать профиль</button></div></form>`}
  <div class="option-row"><button class="btn outline" id="import">Импорт прогресса</button><input id="source" hidden type="file" accept=".json"></div>
  <p role="status" id="account-msg"></p></section>`
  if(tg || launchError){
    const box=document.createElement('div')
    box.style.cssText='padding:14px 0;overflow-wrap:anywhere'
    if(tg){
      const title=document.createElement('strong')
      title.textContent='Telegram · '+tg.name+' · ID '+tg.id
      if(/^https:\/\/t\.me\/i\/userpic\//.test(tg.photo)){
        const photo=new Image(42,42)
        photo.style.cssText='border-radius:50%;vertical-align:middle;margin-right:10px'
        photo.referrerPolicy='no-referrer'
        photo.alt=''
        photo.src=tg.photo
        box.append(photo)
      }
      box.append(title)
    }
    const help=document.createElement('p')
    help.textContent=launchError||(ticket?'Уже занимался в ЗБР? Введи прежние логин и пароль и выбери «Привязать профиль». Баллы загрузятся из профиля. Для нового профиля придумай логин и пароль.':'Профиль связан. При следующем запуске из меню бота вход произойдёт автоматически.')
    box.append(help)
    el.querySelector('h2').after(box)
    if(ticket){
      $('#auth button[value=login]').textContent='Привязать профиль'
      $('#auth button[value=register]').textContent='Создать и привязать'
    }
  }
  const msg=$('#account-msg')
  if(login){
    $('#retry').onclick=()=>{if(dirty)sync();else note(status)}
    $('#leave').onclick=async()=>{
      if(busy||dirty)return toast('Сначала сохрани прогресс или экспортируй копию и обнови страницу.')
      try{await request('logout')}catch{return toast('Проверь соединение и повтори выход')}
      sessionStorage.removeItem('zbr-session');location.reload()
    }
  }else $('#auth').onsubmit=async e=>{
    e.preventDefault()
    const form=e.target
    const data=Object.fromEntries(new FormData(form))
    const action=e.submitter?.value||'login'
    if(ticket){
      if(!confirm('Это твой Telegram — '+tg.name+' (ID '+tg.id+')? Разрешить вход в профиль '+data.login+' через этот аккаунт? Если имя или ID чужие, нажми «Отмена».'))return
      data.ticket=ticket
    }
    if(action==='register')data.state=state
    form.querySelectorAll('button').forEach(b=>b.disabled=true)
    document.body.inert=true
    try{const p=await request(action,data);ticket='';enter(p)}
    catch(err){msg.textContent=err.message;form.querySelectorAll('button').forEach(b=>b.disabled=false)}
    finally{document.body.inert=false}
  }
  $('#import').onclick=()=>$('#source').click()
  $('#source').onchange=async e=>{
    const f=e.target.files[0];if(!f)return
    try{
      if(f.size>150000)throw Error()
      const s=JSON.parse(await f.text())
      const num=v=>Number.isSafeInteger(v)&&v>=0&&v<=1e9
      if(s.version!==1||![s.xp,s.answers,s.correct,s.examCount??0].every(num)||s.correct>s.answers||
      !Array.isArray(s.errors)||!s.errors.every(k=>questionMap.has(k))||
      ![1,2,3,5].includes(s.settings.dailyGoal)||!['neutral','gentle','ironic'].includes(s.settings.tone)||
      ![s.days,s.modules].every(o=>o&&typeof o==='object'&&!Array.isArray(o))||
      !Object.entries(s.days).every(([d,v])=>/^\d{4}-\d\d-\d\d$/.test(d)&&num(v))||
      !Object.entries(s.modules).every(([k,m])=>findModule(k)&&num(m.best)&&m.best<=100&&num(m.completed)))throw Error()
      if(confirm('Заменить прогресс '+(login?'профиля '+login:'гостя')+' данными из файла ('+s.xp+' XP)?')){
        state={...defaults(),xp:s.xp,answers:s.answers,correct:s.correct,examCount:s.examCount||0,modules:s.modules,days:s.days,errors:s.errors,settings:{...defaults().settings,tone:s.settings.tone,dailyGoal:s.settings.dailyGoal}}
        save();render();toast('Данные загружены')
      }
    }catch{msg.textContent='Выбери JSON из раздела «Экспорт прогресса» в ЗБР.'}
    e.target.value=''
  }
}
if(launch){
  history.replaceState(null,'','#home')
  token=''
  sessionStorage.removeItem('zbr-session')
  document.body.inert=true
  request('telegram',{initData:launch}).then(p=>{
    tg=p.telegram
    if(p.token){enter(p);toast('С возвращением!');return}
    ticket=p.ticket
    go('settings')
  }).catch(e=>{launchError=e.message;go('settings')}).finally(()=>document.body.inert=false)
}else if(token){
  document.body.inert=true
  request('me').then(enter).catch(()=>{sessionStorage.removeItem('zbr-session');token='';toast('Открыт гостевой режим. Войди снова в настройках.')}).finally(()=>document.body.inert=false)
}else{note('');if(current()==='settings')window.accountPanel()}
})()
