const __layoutWorkbench = (() => {
  const paths = new WeakMap();
  const counts = new Map();
  const loopStack = [];
  const loopCounts = new Map();
  const boxes = new Map();
  let editable = null;
  let changes = __LAYOUT_CHANGES__;
  const pathMethods = new Set([
    "moveTo", "lineTo", "quadraticCurveTo", "bezierCurveTo",
    "arc", "arcTo", "ellipse", "rect", "roundRect", "closePath",
  ]);

  function next(site, name, binding) {
    const loop = loopStack.at(-1);
    const stable = [site, binding || loop].filter(value => value !== undefined).join("/");
    const occurrence = (counts.get(stable) || 0) + 1;
    counts.set(stable, occurrence);
    return { id: `${stable}:${occurrence}`, name };
  }

  function onCanvas(context, correction, fn) {
    if (!correction) return fn();
    const { dx, dy, scale, anchor } = correction;
    const matrix = context.getTransform();
    // Restore the matrix only. Raw path paints and other author state stay on the original context.
    context.setTransform(matrix.a * scale, matrix.b * scale, matrix.c * scale, matrix.d * scale,
      matrix.e * scale + anchor[0] * (1 - scale) + dx, matrix.f * scale + anchor[1] * (1 - scale) + dy);
    try {
      return fn();
    } finally {
      context.setTransform(matrix);
    }
  }

  function union(a, b) {
    return a ? [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[2], b[2]), Math.max(a[3], b[3])] : b.slice();
  }

  function draw(box, fn) {
    if (!editable) return fn();
    const before = editable();
    const inkStart = before.ink.length;
    const labelStart = before.labels.length;
    const result = fn();
    const after = editable();
    const labels = after.labels.slice(labelStart).filter(label => label.alpha >= .15 && label.bounds);
    let bounds = null;
    for (const rect of [...after.ink.slice(inkStart), ...labels.map(label => label.bounds)]) {
      if (rect.every(Number.isFinite) && rect[2] > rect[0] && rect[3] > rect[1]) {
        bounds = union(bounds, rect);
      }
    }
    if (bounds) {
      const existing = boxes.get(box.id);
      boxes.set(box.id, {
        ...box, bounds: union(existing?.bounds, bounds),
        text: labels[0]?.text ?? existing?.text ?? null,
      });
    }
    return result;
  }

  function component(api, name, site) {
    return (...args) => {
      const context = args[0];
      const fn = () => api[name](...args);
      if (typeof context?.getTransform !== "function") return fn();
      const binding = args.slice(1).find(value => value && typeof value === "object" &&
        Object.hasOwn(value, "id") && typeof value.id === "string")?.id;
      const label = ["graphic", "movable", "subject"].includes(name) && typeof args[1] === "string" ? args[1] : null;
      const box = next(site, label || name, binding || label);
      return draw(box, () => onCanvas(context, changes[box.id], fn));
    };
  }

  function canvas(context, name, site) {
    return (...args) => {
      const fn = () => context[name](...args);
      if (typeof context.getTransform !== "function") return fn();
      let path = paths.get(context);
      if (name === "beginPath") {
        path = next(site, "路径");
        paths.set(context, path);
        return fn();
      }
      if (name === "clip") {
        if (path) boxes.delete(path.id);
        paths.delete(context);
        return fn();
      }
      if (pathMethods.has(name)) {
        path = path || next(site, "路径");
        paths.set(context, path);
        return onCanvas(context, changes[path.id], fn);
      }
      const box = (name === "fill" || name === "stroke") && path ? path : next(site, name);
      return draw(box, () => onCanvas(context, changes[box.id], fn));
    };
  }

  return {
    component, canvas,
    enterLoop(site) {
      const key = [...loopStack.slice(-1), site].join(".");
      const iteration = (loopCounts.get(key) || 0) + 1;
      loopCounts.set(key, iteration);
      loopStack.push(`${key}.${iteration}`);
    },
    leaveLoop() { loopStack.pop(); },
    start(context) {
      counts.clear(); boxes.clear(); paths.delete(context);
      loopStack.length = 0; loopCounts.clear();
    },
    observe(fn) { editable = fn; },
    changes(nextChanges) { changes = nextChanges; },
    boxes() { return Array.from(boxes.values()); },
  };
})();

const __layoutOriginalDraw = draw;
draw = function (...args) {
  __layoutWorkbench.start(args[0]);
  return __layoutOriginalDraw(...args);
};
