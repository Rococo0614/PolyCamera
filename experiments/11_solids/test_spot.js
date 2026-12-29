const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert');
const src=fs.readFileSync(__dirname+'/spot.html','utf8').split('<script>')[1].split('</script>')[0];
const els={},buttons=[41,60].map(l=>({dataset:{l},setAttribute(){}}));
const m={document:{getElementById:k=>els[k]||(els[k]={value:0}),querySelectorAll:()=>buttons}};
vm.createContext(m);
const d=vm.runInContext(src,m);console.log(d);
assert(Math.abs(d.result-328.5246563829922)<1e-7);
assert(d.opts.length===2&&d.opts[0].count===1&&d.opts[1].count===38);
assert(Math.abs(d.opts[1].d-329.935033558)<1e-6);
for(const du of [-1,0,1])for(const dr of [-.005,0,.005]){
 els.du.value=du;els.dr.value=dr;
 for(const b of buttons){b.onclick();const v=els.dr.oninput();assert(v.opts.length===2&&!JSON.stringify(els).match(/undefined|NaN/))}
}
els.reset.onclick();
console.log('Spot, 18 perturbations and reset OK')
