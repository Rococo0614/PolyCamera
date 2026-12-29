'use strict';
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert');
const html=fs.readFileSync(__dirname+'/viewer.html','utf8');
let n=0,clicks=0,loads=0;
const ctx={createImageData(w,h){return {data:new Uint8ClampedArray(w*h*4)}},putImageData(im){if(im.data.some(x=>x))n++},beginPath(){},fillRect(){},stroke(){},arc(){}};
const els={};
for(const row of html.matchAll(/ id="([^"]+)"/g))els[row[1]]={clientWidth:238,clientHeight:218,getContext(){return ctx},getBoundingClientRect(){return {left:0,top:0,width:238,height:218}},add(){},setPointerCapture(){}};
const buttons=[0,1,2].map(x=>({setAttribute(k,v){this.selected=v}}));
const env={atob,console,location:{hash:''},getComputedStyle(){return {getPropertyValue(){return '#568790'}}},Option:function(){},window:{addEventListener(){}},requestAnimationFrame(fn){fn()},
document:{getElementById:k=>els[k],querySelectorAll:()=>buttons,createElement:()=>({remove(){}}),head:{appendChild(o){
  const e=fs.readFileSync(__dirname+'/'+o.src,'utf8');
  assert(e.startsWith('openCase(')&&e.endsWith(');'));
  env.openCase(JSON.parse(e.slice(9,-2)));o.onload();loads++;
}}}};
const init=html.split('<script>')[1].split('</script>')[0];
env.location.hash='#bunny2/3590';
const read=new Function(...Object.keys(env),'env','env.openCase=openCase;\n'+init+'\nreturn source=>eval(source);')(...Object.values(env),env);
assert(read('chosen===3590 && highlight===75 && D.obs[highlight][4]===60'));
assert(els.note.textContent.includes('−2.602')||els.note.textContent.includes('-2.602'));
const keys=read('choices.map(x=>x[0])');
assert(els.stats.innerHTML.includes('1.964'));
for(const key of keys){
 els.cases.value=key;els.cases.onchange();
 assert.strictEqual(read('D.key'),key);assert.strictEqual(els.alert.textContent,'');
 for(let j=0;j<3;j++){
  buttons[j].onclick();
  assert.strictEqual(buttons[j].selected,'true');
  for(let k=0;k<3;k++){
   els.mode.selectedIndex=k;els.mode.onchange();
   const idx=read('cache[1].id.findIndex(i=>i>=0)');
   if(idx>=0){
    const e={pointerId:1,clientX:idx%238+.01,clientY:Math.floor(idx/238)+.01};
    els.m.onpointerdown(e);els.m.onpointerup(e);
    assert(read('chosen>=0&&highlight===D.winners[chosen]&&highlight<D.groups[S].a'));
    assert(els.note.textContent.includes('选中网格点距源高光'));clicks++;
   }
   for(const s of ['report','note','stats','gstat','astat','mstat','gdetail','adetail','mdetail'])assert(!/undefined|NaN/.test((els[s].textContent||'')+(els[s].innerHTML||'')));
  }
 }
 els.up.onclick();els.front.onclick();els.home.onclick();
 console.log(key,'ok',clicks,n)
}
assert.strictEqual(keys.length+1,loads);
console.log('Checked',keys.length,'cases,',clicks,'spot lookups,',n,'nonempty raster passes')
