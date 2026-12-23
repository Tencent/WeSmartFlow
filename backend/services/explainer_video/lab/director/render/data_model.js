/* Numeric dependency models for any scene. No topic geometry or rendering. */
((root) => {
  "use strict";
  const refs = new WeakMap();
  const clamp=(v,a=0,b=1)=>Math.max(a,Math.min(b,v));
  const lerp=(a,b,q)=>a+(b-a)*q;
  const smooth=q=>{q=clamp(q);return q*q*(3-2*q);};
  const ramp=(t,a,b)=>smooth((t-a)/Math.max(.001,b-a));
  const intersect=(p1,p2,p3,p4)=>{
    if(!Array.isArray(p1)||!Array.isArray(p2)||!Array.isArray(p3)||!Array.isArray(p4))return null;
    const x1=+p1[0],y1=+p1[1],x2=+p2[0],y2=+p2[1],x3=+p3[0],y3=+p3[1],x4=+p4[0],y4=+p4[1];
    if(![x1,y1,x2,y2,x3,y3,x4,y4].every(Number.isFinite))return null;
    const den=(x1-x2)*(y3-y4)-(y1-y2)*(x3-x4);
    if(!Number.isFinite(den)||Math.abs(den)<1e-9)return null;
    const t=((x1-x3)*(y3-y4)-(y1-y3)*(x3-x4))/den;
    const x=x1+t*(x2-x1),y=y1+t*(y2-y1);
    return Number.isFinite(x)&&Number.isFinite(y)?[x,y]:null;
  };
  const proj3d=(p,o={})=>{
    const x=Number(p?.[0]??0),y=Number(p?.[1]??0),z=Number(p?.[2]??0);
    if(![x,y,z].every(Number.isFinite))throw Error("A.proj3d expects finite [x,y,z]");
    const opts=(o&&typeof o==="object")?o:{};
    const cx=Number.isFinite(opts.cx)?opts.cx:640;
    const cy=Number.isFinite(opts.cy)?opts.cy:345;
    const scale=Number.isFinite(opts.scale)?opts.scale:120;
    const yaw=Number.isFinite(opts.yaw)?opts.yaw:0.45;
    const pitch=Number.isFinite(opts.pitch)?opts.pitch:0.35;
    const fov=Number.isFinite(opts.fov)&&opts.fov>0?opts.fov:7.5;
    const cyaw=Math.cos(yaw),syaw=Math.sin(yaw);
    const cp=Math.cos(pitch),sp=Math.sin(pitch);
    const x1=x*cyaw+z*syaw,z1=-x*syaw+z*cyaw;
    const y2=y*cp-z1*sp,z2=y*sp+z1*cp;
    const k=fov/Math.max(0.5,fov-z2);
    return [cx+x1*scale*k,cy-y2*scale*k];
  };
  const boundsOf=(pts)=>{
    if(!Array.isArray(pts)||!pts.length)return [0,0,0,0];
    let minX=Infinity,minY=Infinity,maxX=-Infinity,maxY=-Infinity;
    for(const pt of pts){
      if(!Array.isArray(pt)||pt.length<2)continue;
      const x=+pt[0],y=+pt[1];
      if(!Number.isFinite(x)||!Number.isFinite(y))continue;
      if(x<minX)minX=x;if(y<minY)minY=y;if(x>maxX)maxX=x;if(y>maxY)maxY=y;
    }
    return Number.isFinite(minX)?[minX,minY,maxX,maxY]:[0,0,0,0];
  };
  const helpers=Object.freeze({clamp,lerp,smooth,ramp,intersect,proj3d,boundsOf});
  const id = value => typeof value === "string" && /^[a-z][a-z0-9-]{0,47}$/.test(value);
  // Local dependency names are code identifiers, not cross-stage object IDs.
  const nodeId = value => typeof value === "string" && /^[A-Za-z_][A-Za-z0-9_-]{0,63}$/.test(value);
  function describeInvalid(value) {
    if (typeof value === "number") return Number.isNaN(value) ? "NaN" : String(value);
    if (value === undefined) return "undefined";
    if (value === null) return "null";
    return typeof value;
  }
  function numeric(value, budget = {n: 0}) {
    if (++budget.n > 8192) throw Error("model numeric data exceeds 8192 values");
    if (typeof value === "number" && Number.isFinite(value)) return value;
    if (Array.isArray(value) && value.length <= 1024) return Object.freeze(value.map(v => numeric(v, budget)));
    throw Error(`model values must be finite numbers or numeric arrays (got ${describeInvalid(value)})`);
  }
  function create(modelId, definition) {
    if (!id(modelId)) throw Error("A.model needs a stable lowercase model ID");
    const inputs = definition?.inputs || {}, derived = definition?.derived || {};
    const names = [...Object.keys(inputs), ...Object.keys(derived)];
    if (!names.length || names.length > 64) throw Error("A.model needs 1–64 numeric nodes");
    const repeated = Object.keys(inputs).filter(name => Object.hasOwn(derived, name));
    if (repeated.length) throw Error(`A.model needs unique node IDs; inputs and derived both define: ${repeated.join(", ")}`);
    const invalid = names.filter(name => !nodeId(name));
    if (invalid.length) throw Error(`invalid model node IDs: ${invalid.join(", ")}; use letters, digits, underscores or hyphens, starting with a letter or underscore (max 64 characters); rename the node and all deps/value/ref uses together`);
    const values = Object.create(null), dependencies = Object.create(null), active = new Set(), tokens = new Map();
    function resolve(name) {
      if (Object.hasOwn(values, name)) return values[name];
      if (active.has(name)) throw Error(`model dependency cycle at ${name}`);
      if (Object.hasOwn(inputs, name)) {
        dependencies[name] = Object.freeze([]);
        try {return values[name] = numeric(inputs[name]);}
        catch (error) {throw Error(`model input ${name}: ${error.message}`);}
      }
      const node = derived[name];
      if (!node || !Array.isArray(node.deps) || !node.deps.every(nodeId) || typeof node.compute !== "function")
        throw Error(`model node ${name} needs deps and compute`);
      active.add(name);
      const args = node.deps.map(dep => {
        if (!names.includes(dep)) throw Error(`unknown model dependency ${dep} used by ${name}; available nodes: ${names.join(", ")}; define the missing input/derived node or correct every reference to it`);
        return resolve(dep);
      });
      try {values[name] = numeric(node.compute(...args));}
      catch (error) {
        const hint = node.deps.length > 1 && node.compute.length === 1
          ? `; compute receives positional arguments in deps order: (${node.deps.join(", ")}) => ..., NOT a single object (e.g. x => x.${node.deps[0]})`
          : node.deps.length === 1 && node.compute.length === 1
            ? `; compute receives the raw value of "${node.deps[0]}" directly (e.g. v => ...), NOT an object (x => x.${node.deps[0]})`
            : "";
        throw Error(`model node ${name} compute(${node.deps.join(", ")}): ${error.message}${hint}`);
      }
      dependencies[name] = Object.freeze([...node.deps]); active.delete(name); return values[name];
    }
    names.forEach(resolve);
    Object.freeze(values); Object.freeze(dependencies);
    const snapshot = Object.freeze({id: modelId, values, dependencies});
    return Object.freeze({
      id: modelId,
      value(name) {if (!Object.hasOwn(values,name)) throw Error(`unknown model node ${name}`); return values[name];},
      ref(name) {
        if (!Object.hasOwn(values,name)) throw Error(`unknown model node ${name}`);
        if (!tokens.has(name)) {
          const token = new Proxy(Object.freeze({model: modelId, node: name}), {
            get(target, property, receiver) {
              if (property === 'value' || property === 'x' || property === 'y' ||
                  (typeof property === 'string' && /^\d+$/.test(property)))
                throw Error(`model node ${name}: opaque M.ref is a drawing reference, not a value/array; use M.value("${name}") to read data, or pass ref directly to the actual component (component:index selects a numeric vector part)`);
              return Reflect.get(target, property, receiver);
            }
          });
          refs.set(token, {snapshot, model: modelId, node: name, value: values[name]}); tokens.set(name, token);
        }
        return tokens.get(name);
      },
      snapshot() {return snapshot;}
    });
  }
  const api = Object.freeze({create, helpers, resolve: value => value && typeof value === "object" ? refs.get(value) || null : null});
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.DirectorDataModel = api;
})(globalThis);
