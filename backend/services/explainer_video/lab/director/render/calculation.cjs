/* The same finite model builder runs here before drawing and in the browser. */
"use strict";
const fs = require('node:fs'), vm = require('node:vm');
try {
  const request = JSON.parse(fs.readFileSync(0, 'utf8'));
  const engine = fs.readFileSync(__dirname + '/data_model.js', 'utf8');
  const output = request.times.map(t => {
    const sandbox = Object.create(null);
    sandbox.t = t;
    sandbox.d = request.duration;
    const context = vm.createContext(sandbox, { codeGeneration: { strings: false, wasm: false } });
    let value;
    try {
      value = vm.runInContext(
        engine + ';const A=Object.freeze({model:DirectorDataModel.create,...DirectorDataModel.helpers});\n'
        + request.source + ';const m=buildModel(t,d,A);'
        + 'if(!m||typeof m.snapshot!=="function"||typeof m.ref!=="function")throw Error("buildModel must return A.model(modelId,{inputs,derived}), not a plain object or snapshot; see inspect_editorial.calculation_guide");'
        + 'const s=m.snapshot();'
        + 'if(!DirectorDataModel.resolve(m.ref(Object.keys(s.values)[0])))throw Error("buildModel must return A.model");'
        + 'JSON.stringify(s);',
        context,
        { timeout: 200 }
      );
    } catch (err) {
      throw Error(`${err && err.message ? err.message : String(err)} (at t=${t}s, d=${request.duration}s)`);
    }
    return { seconds: t, ...JSON.parse(value) };
  });
  process.stdout.write(JSON.stringify(output));
} catch (error) {
  process.stderr.write(String(error.message));
  process.exitCode = 1;
}
