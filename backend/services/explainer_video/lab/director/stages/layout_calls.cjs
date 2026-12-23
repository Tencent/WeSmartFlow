const fs = require("node:fs");
const acorn = require(process.argv[2]);

const source = fs.readFileSync(0, "utf8");
const tree = acorn.parse(source, { ecmaVersion: 2022 });
const components = new Set((
  "text textBlock chartPanel routeLink math formula heading readout modelReadout label " +
  "graphic movable subject card container token tokens line dot point region glow beam wave guide " +
  "bracket matrix hairline glowLine light arrow connect path icon figure robotArm axes bars plot " +
  "timeline magnifier plane vector polygon angle brace ring segment dimension modelCurve"
).split(" "));
const canvas = new Set((
  "fillRect strokeRect drawImage fillText strokeText beginPath moveTo lineTo quadraticCurveTo " +
  "bezierCurveTo arc arcTo ellipse rect roundRect closePath fill stroke clip"
).split(" "));
const edits = [];
const sites = [];
const loops = new Set(["ForStatement", "ForInStatement", "ForOfStatement"]);

function insert(start, source) {
  edits.push({ start, end: start, source });
}

function visit(node) {
  if (node.type === "CallExpression" && !node.optional) {
    const call = node.callee;
    if (call.type === "MemberExpression" && !call.optional && call.object.type === "Identifier") {
      const receiver = call.object.name;
      const name = call.computed ? call.property.value : call.property.name;
      if ((receiver === "A" && components.has(name)) || (receiver !== "A" && canvas.has(name))) {
        const method = receiver === "A" ? "component" : "canvas";
        sites.push(call.start);
        edits.push({ start: call.start, end: call.end,
          source: `__layoutWorkbench.${method}(${receiver}, ${JSON.stringify(name)}, ${call.start})` });
      }
    }
  }
  for (const value of Object.values(node)) {
    if (Array.isArray(value)) {
      for (const child of value) if (child?.type) visit(child);
    } else if (value?.type) {
      visit(value);
    }
  }
  if (loops.has(node.type) && sites.some(site => site >= node.body.start && site < node.body.end)) {
    insert(node.body.start, `{__layoutWorkbench.enterLoop(${node.start});try{`);
    insert(node.body.end, `}finally{__layoutWorkbench.leaveLoop();}}`);
  }
}

visit(tree);
let instrumented = source;
for (const { start, end, source } of edits.sort((a, b) => b.start - a.start || b.end - a.end)) {
  instrumented = instrumented.slice(0, start) + source + instrumented.slice(end);
}
process.stdout.write(JSON.stringify({ source: instrumented, sites }));
