// Static AST guard executed before any untrusted author code runs in Node or Chromium.
// Supports default draw mode (function draw) and --mode=calculation (function buildModel).
const fs = require('fs');
const args = process.argv.slice(2);
let mode = 'draw';
let daemon = false;
let acornPath = null;
for (const arg of args) {
  if (arg.startsWith('--mode=')) mode = arg.slice(7);
  else if (arg === '--daemon') daemon = true;
  else if (!acornPath) acornPath = arg;
}
const acorn = require(acornPath);
const memberBlocked = new Set([
  'constructor', '__proto__', 'prototype', 'fillText', 'strokeText', 'eval', 'Function',
  'getPrototypeOf', 'setPrototypeOf', 'getOwnPropertyDescriptor', 'getOwnPropertyDescriptors',
  'defineProperty', 'defineProperties', 'arguments', 'caller', 'callee', 'mainModule', 'child_process',
]);
const forbidden = new Set([
  'window', 'globalThis', 'global', 'self', 'document', 'parent', 'top', 'opener',
  'fetch', 'XMLHttpRequest', 'WebSocket', 'Worker', 'SharedWorker', 'importScripts',
  'navigator', 'location', 'localStorage', 'sessionStorage', 'indexedDB', 'caches',
  'eval', 'Function', 'Proxy', 'Reflect', 'constructor', '__proto__', 'prototype',
  'setTimeout', 'setInterval', 'requestAnimationFrame', 'Date', 'performance', 'crypto',
  'require', 'process', 'module', 'exports', 'Buffer', 'console', 'Image', 'Audio',
  'fillText', 'strokeText', 'getPrototypeOf', 'setPrototypeOf', 'getOwnPropertyDescriptor',
  'getOwnPropertyDescriptors', 'defineProperty', 'defineProperties', 'arguments', 'caller', 'callee',
]);
function checkSource(source, reqMode) {
  const activeMode = reqMode || mode;
  const maxNodes = activeMode === 'calculation' ? 12000 : 28000;
  const ast = acorn.parse(source, { ecmaVersion: 2022 });
  let count = 0;
  function visit(n, parent, key) {
    if (!n || typeof n !== 'object') return;
    if (++count > maxNodes) throw Error('source AST too large');
    if (activeMode === 'calculation' && n.type === 'ThisExpression') {
      throw Error('unsupported syntax ThisExpression in calculation');
    }
    if (n.type === 'Identifier' && forbidden.has(n.name)) {
      const asName = parent && (
        (parent.type === 'MemberExpression' && key === 'property' && !parent.computed) ||
        (parent.type === 'Property' && key === 'key' && !parent.computed)
      );
      if (!(asName && !memberBlocked.has(n.name))) {
        throw Error(
          'unsupported API ' + n.name + (
            memberBlocked.has(n.name)
              ? ''
              : ': "' + n.name + '" is a reserved runtime global and cannot be used as a variable or parameter name either; rename it (e.g. ' + n.name + 'Y or ' + n.name + 'Edge)'
          )
        );
      }
    }
    if (n.type === 'Literal' && typeof n.value === 'string') {
      const inComputedMember = parent && parent.type === 'MemberExpression' && key === 'property' && parent.computed;
      if (memberBlocked.has(n.value) || (inComputedMember && forbidden.has(n.value))) {
        throw Error('unsupported member ' + n.value);
      }
      if (activeMode === 'draw' && forbidden.has(n.value)) {
        throw Error('unsupported member ' + n.value);
      }
    }
    if (
      n.type === 'ImportExpression' || n.type === 'ImportDeclaration' ||
      n.type === 'WhileStatement' || n.type === 'DoWhileStatement' || n.type === 'WithStatement'
    ) {
      throw Error('unsupported syntax ' + n.type);
    }
    if (n.type === 'MemberExpression' && n.object?.name === 'Math' && n.property?.name === 'random') {
      throw Error('Math.random is not deterministic');
    }
    for (const [k, v] of Object.entries(n)) {
      if (k === 'start' || k === 'end') continue;
      if (Array.isArray(v)) v.forEach(x => visit(x, n, k));
      else if (v && typeof v === 'object') visit(v, n, k);
    }
  }
  visit(ast);
  if (activeMode === 'calculation') {
    if (!ast.body.some(n => n.type === 'FunctionDeclaration' && n.id?.name === 'buildModel')) {
      throw Error('calculation source must declare function buildModel(t,d,A)');
    }
    return { valid: true, mode: 'calculation', nodes: count };
  }
  if (!ast.body.some(n => n.type === 'FunctionDeclaration' && n.id?.name === 'draw')) {
    throw Error('source must declare function draw(ctx,t,d,A)');
  }
  let keyFrames = null;
  const declaration = ast.body.filter(n => n.type === 'VariableDeclaration').flatMap(n => n.declarations)
    .find(n => n.id?.name === 'KEY_FRAMES');
  if (declaration?.init?.type === 'ArrayExpression') {
    const scalar = n => n?.type === 'Literal' ? n.value :
      n?.type === 'UnaryExpression' && n.operator === '-' && n.argument?.type === 'Literal' && typeof n.argument.value === 'number' ? -n.argument.value : undefined;
    const rows = declaration.init.elements;
    if (rows.every(n => n?.type === 'ArrayExpression' && n.elements.length === 2 && n.elements.every(x => scalar(x) !== undefined))) {
      keyFrames = rows.map(n => n.elements.map(scalar));
    }
  }
  return { valid: true, nodes: count, key_frames: keyFrames, key_frames_declared: !!declaration };
}

if (daemon) {
  const readline = require('readline');
  const rl = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });
  process.stdout.write(JSON.stringify({ ready: true }) + '\n');
  rl.on('line', line => {
    const trimmed = line.trim();
    if (!trimmed) return;
    if (trimmed === '__EXIT__') {
      process.exit(0);
    }
    try {
      const req = JSON.parse(trimmed);
      const res = checkSource(req.source, req.mode);
      process.stdout.write(JSON.stringify({ ok: true, result: res }) + '\n');
    } catch (e) {
      process.stdout.write(JSON.stringify({ ok: false, error: e.message }) + '\n');
    }
  });
} else {
  const source = fs.readFileSync(0, 'utf8');
  try {
    const res = checkSource(source, mode);
    process.stdout.write(JSON.stringify(res));
    process.exit(0);
  } catch (e) {
    process.stderr.write(e.message);
    process.exit(1);
  }
}
