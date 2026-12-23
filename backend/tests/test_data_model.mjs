import test from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
const require=createRequire(import.meta.url);
const {create,resolve}=require('../services/explainer_video/lab/director/render/data_model.js');

test('one model recomputes every dependent geometric and numeric output',()=>{
  const model=x=>create('scene',{inputs:{input:x,gain:2},derived:{
    output:{deps:['input','gain'],compute:(a,g)=>a*g},
    point:{deps:['input','output'],compute:(a,b)=>[a,b]},
    curve:{deps:['gain'],compute:g=>[0,1,2].map(a=>[a,g*a])}
  }});
  for(const x of [3,7]){
    const m=model(x); assert.deepEqual(m.value('point'),[x,x*2]);
    assert.equal(resolve(m.ref('output')).value,x*2);
    assert.deepEqual(m.snapshot().dependencies.point,['input','output']);
    assert.equal(resolve({...m.ref('output')}),null);
    assert.throws(()=>m.value('point').push(1),TypeError);
  }
});
test('the graph also supports unrelated time-dependent numeric mechanisms',()=>{
  const m=create('motion',{inputs:{elapsed:2,speed:4,start:[2,3]},derived:{
    displacement:{deps:['elapsed','speed'],compute:(t,v)=>t*v},
    position:{deps:['start','displacement'],compute:(p,d)=>[p[0]+d,p[1]]}
  }});
  assert.deepEqual(m.value('position'),[10,3]);
});
test('cycles, absent dependencies and nonfinite outputs fail before drawing',()=>{
  assert.throws(()=>create('x',{inputs:{a:1},derived:{b:{deps:['missing'],compute:a=>a}}}),/unknown model dependency missing used by b; available nodes: a, b/);
  assert.throws(()=>create('x',{derived:{a:{deps:['b'],compute:a=>a},b:{deps:['a'],compute:a=>a}}}),/cycle/);
  assert.throws(()=>create('x',{inputs:{a:1},derived:{b:{deps:['a'],compute:a=>a/0}}}),/finite/);
  assert.throws(()=>create('x',{inputs:{a:1},derived:{a:{deps:[],compute:()=>2}}}),/unique/);
  assert.throws(()=>create('x',{inputs:{'not a name':1}}),/invalid model node IDs: not a name/);
  const m=create('x',{inputs:{xL:2},derived:{y_output:{deps:['xL'],compute:x=>3*x}}});
  assert.equal(resolve(m.ref('y_output')).value,6);
});

test('opaque refs reject value/index access at its actual misuse site',()=>{
  const m=create('scene',{inputs:{position:[2,4]}}),ref=m.ref('position');
  assert.throws(()=>ref[1],/position.*opaque.*M\.value/);
  assert.throws(()=>ref.value,/position.*opaque.*M\.value/);
  assert.throws(()=>ref.x,/position.*opaque.*M\.value/);
  assert.equal(ref.model,'scene');assert.equal(ref.node,'position');
  assert.deepEqual(resolve(ref).value,[2,4]);
  assert.equal(resolve({...ref}),null);
  assert.deepEqual(JSON.parse(JSON.stringify(ref)),{model:'scene',node:'position'});
});
