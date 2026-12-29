const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert')
const html=fs.readFileSync(__dirname+'/viewer.html','utf8')
let checks=0
const ctx={createImageData(w,h){return {data:new Uint8ClampedArray(w*h*4)}},putImageData(im){assert(im.data.some(x=>x>0));checks++},fillText(){},fillRect(){}}
const els={}
for(const m of html.matchAll(/ id="([^"]+)"/g))els[m[1]]={clientWidth:320,clientHeight:320,getContext(){return ctx}}
const modes=[0,1,2].map(m=>({dataset:{m},setAttribute(){}}))
const els2=[55,0,-55].map(e=>({dataset:{e},setAttribute(){}}))
const env={atob,document:{getElementById:k=>els[k],querySelectorAll:q=>q==='[data-m]'?modes:q==='[data-e]'?els2:[els.one,els.two]},window:{addEventListener(){}}}
els.stage.value='3'
vm.createContext(env)
vm.runInContext(html.split('<script>')[1].split('</script>')[0],env)
assert(els.b.innerHTML.includes('2.392') && els.a.innerHTML.includes('3.911'))
for(let i=1;i<=3;i++){
 els.stage.value=String(i)
 els.stage.onchange()
 for(const b of modes){
  b.onclick()
  assert(!/undefined|NaN/i.test(els.a.innerHTML+els.b.innerHTML+els.note.textContent+els.key.innerHTML))
  if(b.dataset.m==1&&i==3)assert(els.b.innerHTML.includes('2.155'))
 }
}
for(const b of els2)b.onclick()
els.az.value=77;els.az.oninput();els.el.value=-90;els.el.oninput()
assert(els.azText.textContent==='77°' && els.elText.textContent==='-90°')
console.log('Passed all 9 combinations and 5 angle changes, rendered panels:',checks)
