const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert');
const html=fs.readFileSync(__dirname+'/viewer.html','utf8');
let calls=0;
const ctx={fillRect(x,y){assert(Number.isFinite(x+y));calls++},fillText(){},arc(){calls++},fill(){},stroke(){},beginPath(){}};
const els={};
for(const m of html.matchAll(/ id="([^"]+)"/g))els[m[1]]={clientWidth:350,items:[],add(v){this.items.push(v.value)},getContext(){return ctx},value:20};
const sandbox={atob,Option:function(t,k){this.value=k},document:{getElementById:k=>els[k]},window:{},getComputedStyle:()=>({getPropertyValue(){return 'red'}})};
els.light.value='grid';els.zone.value='far';els.show.value='hide';
vm.createContext(sandbox);
vm.runInContext(html.split('<script>')[1].split('</script>')[0],sandbox);
let n=0;
for(const obj of els.body.items){
 for(const which of ['grid','plain']){
  els.body.value=obj;els.light.value=which;
  for(const m of els.m1.items){
   calls=0;els.m1.value=m;els.show.value=['hide','reject','accept','rescue'][n%4];els.zone.value=n%2?'far':'all';
   els.body.onchange();n++;
   assert(calls>2000 && els.e1.textContent.includes('mm') && els.da.src.startsWith('data:image/jpeg;') && !els.e2.textContent.includes('undefined'));
   els.zone.value='supported';els.zone.onchange();
   assert(!/undefined|nan/i.test(els.e1.textContent+els.e2.textContent));
  }
 }
}
console.log('Verified '+n+' object, lighting and reconstruction combinations.');
