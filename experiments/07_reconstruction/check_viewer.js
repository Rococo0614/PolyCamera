const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert');
const html=fs.readFileSync(__dirname+'/viewer.html','utf8');
let calls=0;
const ctx={fillRect(){calls++},fillText(){},arc(){calls++},fill(){},beginPath(){}};
const els={};
for (let match of html.matchAll(/ id="([^"]+)"/g)) els[match[1]]={clientWidth:400,add(){},getContext(){return ctx},value:25};
const sandbox={atob,Option:function(){},document:{getElementById:k=>els[k]},window:{},getComputedStyle:()=>({getPropertyValue(){return 'red'}})};
els.light.value='grid';
vm.createContext(sandbox);
vm.runInContext(html.split('<script>')[1].split('</script>')[0],sandbox);
for(const obj of ['plate','sphere','step','fish','cylinder','free']){
 for(const which of ['grid','plain','tiles','studio']){
  els.body.value=obj;els.light.value=which;
  for (const m of ['da_scale','da_plus','points','anchors','tangent','cg_scale','cg_plus']){
   calls=0;els.m1.value=m;els.show.checked=(m==='anchors');els.body.onchange();
   assert(calls>2000 && els.e1.textContent.includes('mm') && els.cg.src.startsWith('data:image/jpeg;'));
  }
 }
}
console.log('Passed 168 object, lighting and reconstruction combinations.');
