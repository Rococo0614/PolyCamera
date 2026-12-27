const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert')
const html=fs.readFileSync(__dirname+'/viewer.html','utf8')
let renders=0
const ctx={createImageData(w,h){return {data:new Uint8ClampedArray(w*h*4)}},putImageData(im){assert(im.data.some(x=>x>0));renders++},fillText(){},fillRect(){}}
const els={}
for(const m of html.matchAll(/ id="([^"]+)"/g))els[m[1]]={clientWidth:320,clientHeight:380,items:[],add(v){this.items.push(v.value)},getContext(){return ctx},checked:false}
const buttons=[0,90,180,270].map(a=>({dataset:{a},setAttribute(){}}))
const sandbox={atob,Option:function(t,k){this.value=k},document:{getElementById:k=>els[k],querySelectorAll:q=>q==='button'?buttons:[els.ac,els.pc]},window:{addEventListener(){}}}
els.mode.value='depth';els.set.value='12'
vm.createContext(sandbox)
vm.runInContext(html.split('<script>')[1].split('</script>')[0],sandbox)
assert(els.set.items.length===12 && els.left.textContent.includes('4,692') && els.right.textContent.includes('205,676'))
for(const value of ['12','6','4',...els.set.items]){
 for(const mode of ['depth','error','angle'])for(const raw of [true,false]){
   els.set.value=value;els.mode.value=mode;els.raw.checked=raw
   els.set.onchange()
   assert(!/NaN|undefined/.test(els.left.textContent+els.right.textContent+els.legend.innerHTML))
   if(value==='s5'&&mode==='error'&&!raw)assert(els.left.textContent.includes('89.9%'))
 }
}
for(const b of buttons)b.onclick()
els.yaw.oninput({target:{value:227}})
assert(els.angle.textContent==='227°')
console.log('90 combinations and 5 changes of viewpoint checked, panels rendered:',renders)
