const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path')
const root=path.join(__dirname,'..'),nodes={}
const payload={role:'owner',login:'tester',users:[],phrases:fs.readFileSync(path.join(root,'phrases.txt'),'utf8').trim().split('\n'),course:{brand:{},notice:{},rules:[{time:'22:00',case:'miss',pick:-1}],modules:JSON.parse(fs.readFileSync(path.join(root,'../seed.json')))}}
const ctx=vm.createContext({crypto:require('node:crypto'),structuredClone,document:{querySelector:s=>nodes[s]??={value:'',insertAdjacentHTML(){}}},fetch:async()=>({ok:true,json:async()=>payload}),sessionStorage:{getItem:()=>''}})
const run=s=>vm.runInContext(s,ctx)
run(fs.readFileSync(path.join(root,'admin.js'),'utf8'))
setImmediate(()=>{
 for(let i=0;i<7;i++)run('page='+i+';render()')
 assert.match(nodes['#view'].innerHTML,/22:00/)
 run('edit("question",0)')
 assert.match(nodes['#view'].innerHTML,/Дополнительные разделы/)
 run('page=4;render()')
 assert.match(nodes['#view'].innerHTML,/vertical.docx/)
 console.log('Admin views OK')
})
