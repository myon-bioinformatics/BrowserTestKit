/* Live overlay: ruler, set squares, compass, protractor, and color-region trace. CSS pixels. */
(() => {
  const SCHEMA = "btk-measure-tools/1";
  const HOST = "data-btk-measure-host";
  if (window.__btkMeasure && document.querySelector("[" + HOST + "]")) {
    return window.__btkMeasure.snapshot();
  }

  const state = {
    opacity: 0.85,
    passThrough: false,
    tool: "ruler",
    square: "45",
    tools: [],
    traces: [],
    shot: null,
    shotSize: null,
    drag: null,
    done: false,
  };

  const host = document.createElement("div");
  host.setAttribute(HOST, "1");
  Object.assign(host.style, {
    position: "fixed", inset: "0", zIndex: "2147483646", pointerEvents: "none",
    font: "12px/1.3 Meiryo, sans-serif",
  });
  (document.body || document.documentElement).appendChild(host);

  const sheet = document.createElement("canvas");
  sheet.width = Math.max(1, innerWidth);
  sheet.height = Math.max(1, innerHeight);
  Object.assign(sheet.style, {
    position: "absolute", inset: "0", width: "100%", height: "100%",
    pointerEvents: "auto",
  });
  host.appendChild(sheet);

  const bar = document.createElement("div");
  Object.assign(bar.style, {
    position: "absolute", left: "8px", top: "8px", pointerEvents: "auto",
    background: "rgba(20,22,26,0.92)", color: "#f2f4f8", padding: "6px",
    display: "flex", flexWrap: "wrap", gap: "4px", maxWidth: "calc(100% - 16px)",
  });
  host.appendChild(bar);

  const readout = document.createElement("pre");
  Object.assign(readout.style, {
    position: "absolute", right: "8px", top: "48px", left: "auto", margin: "0",
    pointerEvents: "none", background: "rgba(20,22,26,0.88)", color: "#f2f4f8",
    padding: "6px 8px", maxWidth: "min(520px, calc(100% - 16px))", whiteSpace: "pre-wrap",
  });
  host.appendChild(readout);

  const sample = document.createElement("canvas");
  const sampleCtx = sample.getContext("2d", { willReadFrequently: true });

  function button(label, onClick) {
    const el = document.createElement("button");
    el.type = "button";
    el.textContent = label;
    Object.assign(el.style, { font: "inherit", cursor: "pointer" });
    el.addEventListener("click", (ev) => { ev.preventDefault(); ev.stopPropagation(); onClick(); });
    bar.appendChild(el);
    return el;
  }

  button("📏 定規", () => { state.tool = "ruler"; draw(); });
  button("📐 45", () => { state.tool = "square"; state.square = "45"; draw(); });
  button("📐 30", () => { state.tool = "square"; state.square = "30"; draw(); });
  button("🧭 コンパス", () => { state.tool = "compass"; draw(); });
  button("分度器", () => { state.tool = "protractor"; draw(); });
  button("🎯 色", () => { state.tool = "trace"; draw(); });
  button("〄 透過", () => { state.opacity = state.opacity > 0.2 ? 0.15 : 0.85; opacity.value = String(Math.round(state.opacity * 100)); draw(); });
  button("〠 下を操作", () => { state.passThrough = !state.passThrough; applyPass(); draw(); });
  button("🗑", () => { state.tools = []; state.traces = []; state._lastMask = null; draw(); });
  const opacity = document.createElement("input");
  opacity.type = "range"; opacity.min = "0"; opacity.max = "100"; opacity.value = "85";
  opacity.title = "overlay opacity";
  opacity.addEventListener("input", () => { state.opacity = Number(opacity.value) / 100; draw(); });
  bar.appendChild(opacity);
  button("記録", () => { state.done = true; draw(); });

  function applyPass() {
    sheet.style.pointerEvents = state.passThrough ? "none" : "auto";
  }

  function dist(a, b) { return Math.hypot(b.x - a.x, b.y - a.y); }
  function deg(dx, dy) { return Math.atan2(dy, dx) * 180 / Math.PI; }
  function rad(d) { return d * Math.PI / 180; }
  function wrapDegrees(d) {
    const turn = d % 360;
    return turn > 180 ? turn - 360 : turn < -180 ? turn + 360 : turn;
  }

  function reading(tool) {
    if (tool.kind === "ruler") {
      const end = { x: tool.x + tool.length * Math.cos(rad(tool.angle)), y: tool.y + tool.length * Math.sin(rad(tool.angle)) };
      return { kind: "ruler", length: tool.length, dx: end.x - tool.x, dy: end.y - tool.y, angle: tool.angle, from: { x: tool.x, y: tool.y }, to: end };
    }
    if (tool.kind === "square") {
      const long = tool.variant === "30" ? tool.leg * Math.sqrt(3) : tool.leg;
      const hyp = tool.variant === "30" ? tool.leg * 2 : tool.leg * Math.SQRT2;
      return { kind: "square", variant: tool.variant, leg: tool.leg, other_leg: long, hypotenuse: hyp, angle: tool.angle, origin: { x: tool.x, y: tool.y } };
    }
    if (tool.kind === "compass") {
      return { kind: "compass", radius: tool.radius, diameter: tool.radius * 2, circumference: 2 * Math.PI * tool.radius, center: { x: tool.cx, y: tool.cy } };
    }
    const along = (degrees) => ({
      x: tool.x + tool.radius * Math.cos(rad(degrees)),
      y: tool.y + tool.radius * Math.sin(rad(degrees)),
    });
    return { kind: "protractor", radius: tool.radius, angle: tool.angle, sweep: tool.sweep, vertex: { x: tool.x, y: tool.y }, baseline: along(tool.angle), ray: along(tool.angle - tool.sweep) };
  }

  function snapshot() {
    return {
      schema: SCHEMA,
      viewport: { width: innerWidth, height: innerHeight },
      opacity: state.opacity,
      pass_through: state.passThrough,
      tool: state.tool,
      tools: state.tools.map((tool) => ({ ...tool, reading: reading(tool) })),
      traces: state.traces.slice(),
      done: state.done,
    };
  }

  function place(spec) {
    const kind = spec.kind || spec.tool;
    if (kind === "ruler") {
      state.tools.push({ kind: "ruler", x: spec.x ?? 40, y: spec.y ?? 80, length: spec.length ?? 160, angle: spec.angle ?? 0 });
    } else if (kind === "square") {
      state.tools.push({ kind: "square", variant: spec.variant || spec.square || "45", x: spec.x ?? 80, y: spec.y ?? 120, leg: spec.leg ?? 96, angle: spec.angle ?? 0 });
    } else if (kind === "compass") {
      state.tools.push({ kind: "compass", cx: spec.cx ?? spec.x ?? 160, cy: spec.cy ?? spec.y ?? 160, radius: spec.radius ?? 48 });
    } else if (kind === "protractor") {
      state.tools.push({ kind: "protractor", x: spec.x ?? spec.cx ?? 160, y: spec.y ?? spec.cy ?? 220, radius: spec.radius ?? 72, angle: wrapDegrees(spec.angle ?? 0), sweep: spec.sweep ?? 60 });
    } else {
      throw new Error("unknown tool " + kind);
    }
    draw();
    return snapshot();
  }

  function setShot(dataUrl) {
    return new Promise((resolve, reject) => {
      const img = new Image();
      img.onload = () => {
        sample.width = img.naturalWidth;
        sample.height = img.naturalHeight;
        sampleCtx.drawImage(img, 0, 0);
        state.shot = sampleCtx.getImageData(0, 0, sample.width, sample.height);
        state.shotSize = { width: sample.width, height: sample.height };
        resolve(state.shotSize);
      };
      img.onerror = () => reject(new Error("screenshot decode failed"));
      img.src = dataUrl;
    });
  }

  function pixel(x, y) {
    if (!state.shot) return null;
    const sx = Math.max(0, Math.min(state.shot.width - 1, Math.round(x * state.shot.width / innerWidth)));
    const sy = Math.max(0, Math.min(state.shot.height - 1, Math.round(y * state.shot.height / innerHeight)));
    const i = (sy * state.shot.width + sx) * 4;
    const d = state.shot.data;
    return { x: sx, y: sy, r: d[i], g: d[i + 1], b: d[i + 2], a: d[i + 3] };
  }

  function near(i, seed, tolerance) {
    const d = state.shot.data;
    return Math.max(Math.abs(d[i] - seed.r), Math.abs(d[i + 1] - seed.g), Math.abs(d[i + 2] - seed.b), Math.abs(d[i + 3] - seed.a)) <= tolerance;
  }

  function traceColor(x, y, tolerance) {
    if (!state.shot) throw new Error("color trace needs a screenshot");
    const seed = pixel(x, y);
    const w = state.shot.width, h = state.shot.height;
    const seen = new Uint8Array(w * h);
    const stack = [seed.y * w + seed.x];
    seen[stack[0]] = 1;
    let minX = seed.x, minY = seed.y, maxX = seed.x, maxY = seed.y, area = 0;
    while (stack.length) {
      const idx = stack.pop();
      const px = idx % w, py = (idx / w) | 0;
      area += 1;
      if (px < minX) minX = px; if (py < minY) minY = py;
      if (px > maxX) maxX = px; if (py > maxY) maxY = py;
      const neigh = [[px - 1, py], [px + 1, py], [px, py - 1], [px, py + 1]];
      for (const [nx, ny] of neigh) {
        if (nx < 0 || ny < 0 || nx >= w || ny >= h) continue;
        const n = ny * w + nx;
        if (seen[n]) continue;
        if (!near(n * 4, seed, tolerance || 0)) continue;
        seen[n] = 1;
        stack.push(n);
      }
    }
    const scaleX = innerWidth / w, scaleY = innerHeight / h;
    const box = { x: minX * scaleX, y: minY * scaleY, width: (maxX - minX + 1) * scaleX, height: (maxY - minY + 1) * scaleY };
    const trace = { seed: { x: seed.x, y: seed.y, color: [seed.r, seed.g, seed.b, seed.a] }, tolerance: tolerance || 0, area, box, mask: seen };
    state.traces.push({ seed: trace.seed, tolerance: trace.tolerance, area: trace.area, box: trace.box });
    state._lastMask = trace;
    draw();
    return state.traces[state.traces.length - 1];
  }

  function hitTool(x, y) {
    for (let i = state.tools.length - 1; i >= 0; i--) {
      const t = state.tools[i];
      if (t.kind === "ruler") {
        const endx = t.x + t.length * Math.cos(rad(t.angle)), endy = t.y + t.length * Math.sin(rad(t.angle));
        const vx = endx - t.x, vy = endy - t.y, len2 = vx * vx + vy * vy || 1;
        const u = Math.max(0, Math.min(1, ((x - t.x) * vx + (y - t.y) * vy) / len2));
        if (Math.hypot(x - (t.x + u * vx), y - (t.y + u * vy)) <= 10) {
          const handle = Math.hypot(x - endx, y - endy) <= 12 ? "end" : "move";
          return { index: i, handle };
        }
      } else if (t.kind === "square") {
        if (Math.hypot(x - t.x, y - t.y) <= 14) return { index: i, handle: "move" };
        const long = t.variant === "30" ? t.leg * Math.sqrt(3) : t.leg;
        const a = rad(t.angle);
        const p1 = { x: t.x + t.leg * Math.cos(a), y: t.y + t.leg * Math.sin(a) };
        const p2 = { x: t.x + long * Math.cos(a + Math.PI / 2), y: t.y + long * Math.sin(a + Math.PI / 2) };
        if (Math.hypot(x - p1.x, y - p1.y) <= 12 || Math.hypot(x - p2.x, y - p2.y) <= 12) return { index: i, handle: "resize" };
        if (x >= Math.min(t.x, p1.x, p2.x) - 8 && x <= Math.max(t.x, p1.x, p2.x) + 8 && y >= Math.min(t.y, p1.y, p2.y) - 8 && y <= Math.max(t.y, p1.y, p2.y) + 8) {
          return { index: i, handle: "move" };
        }
      } else if (t.kind === "compass") {
        if (Math.hypot(x - t.cx, y - t.cy) <= 12) return { index: i, handle: "move" };
        if (Math.abs(Math.hypot(x - t.cx, y - t.cy) - t.radius) <= 10) return { index: i, handle: "radius" };
      } else if (t.kind === "protractor") {
        if (Math.hypot(x - t.x, y - t.y) <= 12) return { index: i, handle: "move" };
        const base = { x: t.x + t.radius * Math.cos(rad(t.angle)), y: t.y + t.radius * Math.sin(rad(t.angle)) };
        const ray = { x: t.x + t.radius * Math.cos(rad(t.angle - t.sweep)), y: t.y + t.radius * Math.sin(rad(t.angle - t.sweep)) };
        if (Math.hypot(x - ray.x, y - ray.y) <= 12) return { index: i, handle: "sweep" };
        if (Math.hypot(x - base.x, y - base.y) <= 12) return { index: i, handle: "baseline" };
        const vx = x - t.x, vy = y - t.y, reach = Math.hypot(vx, vy);
        if (reach <= t.radius + 10) {
          const delta = wrapDegrees(t.angle - deg(vx, vy));
          if (delta >= -8 && delta <= 188) return { index: i, handle: "move" };
        }
      }
    }
    return null;
  }

  sheet.addEventListener("pointerdown", (ev) => {
    if (state.passThrough) return;
    const x = ev.clientX, y = ev.clientY;
    const hit = hitTool(x, y);
    if (hit) {
      state.drag = { ...hit, x, y, orig: { ...state.tools[hit.index] } };
      sheet.setPointerCapture(ev.pointerId);
      return;
    }
    if (state.tool === "trace") {
      try { traceColor(x, y, 8); } catch (err) { readout.textContent = String(err.message || err); }
      return;
    }
    if (state.tool === "ruler") place({ kind: "ruler", x, y, length: 160, angle: 0 });
    else if (state.tool === "square") place({ kind: "square", variant: state.square, x, y, leg: 96, angle: 0 });
    else if (state.tool === "compass") place({ kind: "compass", cx: x, cy: y, radius: 48 });
    else if (state.tool === "protractor") place({ kind: "protractor", x, y, radius: 72, angle: 0, sweep: 60 });
  });

  sheet.addEventListener("pointermove", (ev) => {
    if (!state.drag) return;
    const t = state.tools[state.drag.index];
    const dx = ev.clientX - state.drag.x, dy = ev.clientY - state.drag.y;
    const o = state.drag.orig;
    if (t.kind === "ruler") {
      if (state.drag.handle === "end") {
        t.length = Math.max(8, dist({ x: t.x, y: t.y }, { x: ev.clientX, y: ev.clientY }));
        t.angle = deg(ev.clientX - t.x, ev.clientY - t.y);
      } else {
        t.x = o.x + dx; t.y = o.y + dy;
      }
    } else if (t.kind === "square") {
      if (state.drag.handle === "resize") t.leg = Math.max(12, dist({ x: t.x, y: t.y }, { x: ev.clientX, y: ev.clientY }));
      else { t.x = o.x + dx; t.y = o.y + dy; }
    } else if (t.kind === "compass" && state.drag.handle === "radius") {
      t.radius = Math.max(4, dist({ x: t.cx, y: t.cy }, { x: ev.clientX, y: ev.clientY }));
    } else if (t.kind === "compass") {
      t.cx = o.cx + dx; t.cy = o.cy + dy;
    } else if (state.drag.handle === "baseline") {
      t.radius = Math.max(16, dist({ x: t.x, y: t.y }, { x: ev.clientX, y: ev.clientY }));
      t.angle = deg(ev.clientX - t.x, ev.clientY - t.y);
    } else if (state.drag.handle === "sweep") {
      t.radius = Math.max(16, dist({ x: t.x, y: t.y }, { x: ev.clientX, y: ev.clientY }));
      const sweep = wrapDegrees(t.angle - deg(ev.clientX - t.x, ev.clientY - t.y));
      t.sweep = Math.max(1, Math.min(180, sweep));
    } else {
      t.x = o.x + dx; t.y = o.y + dy;
    }
    draw();
  });

  sheet.addEventListener("pointerup", () => { state.drag = null; });

  function draw() {
    const ctx = sheet.getContext("2d");
    sheet.width = Math.max(1, innerWidth);
    sheet.height = Math.max(1, innerHeight);
    ctx.clearRect(0, 0, sheet.width, sheet.height);
    ctx.globalAlpha = state.opacity;
    if (state._lastMask && state.shot) {
      const mask = state._lastMask.mask, w = state.shot.width, h = state.shot.height;
      const img = ctx.createImageData(sheet.width, sheet.height);
      for (let y = 0; y < sheet.height; y++) {
        const sy = Math.min(h - 1, Math.round(y * h / sheet.height));
        for (let x = 0; x < sheet.width; x++) {
          const sx = Math.min(w - 1, Math.round(x * w / sheet.width));
          if (!mask[sy * w + sx]) continue;
          const i = (y * sheet.width + x) * 4;
          img.data[i] = 255; img.data[i + 1] = 64; img.data[i + 2] = 0; img.data[i + 3] = 90;
        }
      }
      ctx.putImageData(img, 0, 0);
    }
    ctx.lineJoin = "round";
    ctx.font = "11px Meiryo, sans-serif";
    if (state.traces.length) {
      const box = state.traces[state.traces.length - 1].box;
      ctx.save();
      ctx.strokeStyle = "#111";
      ctx.lineWidth = 3;
      ctx.strokeRect(box.x + 0.5, box.y + 0.5, box.width, box.height);
      ctx.strokeStyle = "#ff3d00";
      ctx.lineWidth = 1.5;
      ctx.strokeRect(box.x + 0.5, box.y + 0.5, box.width, box.height);
      ctx.restore();
    }
    function stroke() {
      ctx.strokeStyle = "#111";
      ctx.lineWidth = 3.5;
      ctx.stroke();
      ctx.strokeStyle = "#ffe14a";
      ctx.lineWidth = 1.5;
      ctx.stroke();
    }
    ctx.fillStyle = "#111";
    for (const t of state.tools) {
      if (t.kind === "ruler") {
        ctx.save();
        ctx.translate(t.x, t.y);
        ctx.rotate(rad(t.angle));
        ctx.beginPath(); ctx.moveTo(0, 0); ctx.lineTo(t.length, 0); stroke();
        for (let d = 0; d <= t.length; d += 10) {
          const h = d % 50 === 0 ? 12 : 6;
          ctx.beginPath(); ctx.moveTo(d, 0); ctx.lineTo(d, h); stroke();
          if (d % 50 === 0) ctx.fillText(String(d), d + 2, h + 10);
        }
        ctx.restore();
      } else if (t.kind === "square") {
        const long = t.variant === "30" ? t.leg * Math.sqrt(3) : t.leg;
        ctx.save();
        ctx.translate(t.x, t.y);
        ctx.rotate(rad(t.angle));
        ctx.beginPath();
        ctx.moveTo(0, 0); ctx.lineTo(t.leg, 0); ctx.lineTo(0, long); ctx.closePath();
        ctx.fillStyle = "#ffe14a";
        ctx.globalAlpha = state.opacity * 0.25;
        ctx.fill();
        ctx.globalAlpha = state.opacity;
        ctx.fillStyle = "#111";
        stroke();
        ctx.fillText(t.variant === "30" ? "30-60-90" : "45-45-90", 8, 14);
        ctx.restore();
      } else if (t.kind === "compass") {
        ctx.beginPath(); ctx.arc(t.cx, t.cy, t.radius, 0, Math.PI * 2); stroke();
        ctx.beginPath(); ctx.moveTo(t.cx - 6, t.cy); ctx.lineTo(t.cx + 6, t.cy); ctx.moveTo(t.cx, t.cy - 6); ctx.lineTo(t.cx, t.cy + 6); stroke();
        ctx.fillText("r=" + t.radius.toFixed(1), t.cx + 8, t.cy - 8);
      } else {
        const point = (degrees, reach) => ({ x: t.x + reach * Math.cos(rad(degrees)), y: t.y + reach * Math.sin(rad(degrees)) });
        ctx.beginPath();
        ctx.moveTo(t.x, t.y);
        ctx.lineTo(point(t.angle, t.radius).x, point(t.angle, t.radius).y);
        ctx.arc(t.x, t.y, t.radius, rad(t.angle), rad(t.angle - 180), true);
        ctx.closePath();
        ctx.fillStyle = "#ffe14a";
        ctx.globalAlpha = state.opacity * 0.22;
        ctx.fill();
        ctx.globalAlpha = state.opacity;
        ctx.fillStyle = "#111";
        stroke();
        for (let mark = 0; mark <= 180; mark += 10) {
          const outer = point(t.angle - mark, t.radius);
          const inner = point(t.angle - mark, t.radius - (mark % 30 === 0 ? 14 : 8));
          ctx.beginPath(); ctx.moveTo(inner.x, inner.y); ctx.lineTo(outer.x, outer.y); stroke();
          if (mark % 30 === 0) {
            const label = point(t.angle - mark, Math.max(18, t.radius - 26));
            ctx.fillText(String(mark), label.x - 6, label.y + 4);
          }
        }
        const ray = point(t.angle - t.sweep, t.radius);
        ctx.beginPath(); ctx.moveTo(t.x, t.y); ctx.lineTo(ray.x, ray.y); stroke();
        ctx.beginPath(); ctx.arc(ray.x, ray.y, 4, 0, Math.PI * 2); ctx.fill();
        ctx.fillText(t.sweep.toFixed(1) + "°", t.x + 8, t.y - 8);
      }
    }
    const lines = ["測定器  " + state.tool + (state.passThrough ? "  下を操作" : "") + "  透過 " + state.opacity.toFixed(2)];
    for (const t of state.tools) {
      const r = reading(t);
      if (r.kind === "ruler") lines.push("定規 " + r.length.toFixed(1) + "px  ∠" + r.angle.toFixed(1) + "°");
      else if (r.kind === "square") lines.push("三角定規 " + r.variant + "  脚 " + r.leg.toFixed(1) + " / " + r.other_leg.toFixed(1) + "px  斜辺 " + r.hypotenuse.toFixed(1) + "px");
      else if (r.kind === "compass") lines.push("コンパス r=" + r.radius.toFixed(1) + "px");
      else lines.push("分度器 " + r.sweep.toFixed(1) + "°  r=" + r.radius.toFixed(1) + "px  底辺 " + r.angle.toFixed(1) + "°");
    }
    for (const tr of state.traces) {
      lines.push("色領域 " + tr.area + "px  box " + [tr.box.x, tr.box.y, tr.box.width, tr.box.height].map((n) => n.toFixed(1)).join(",") + "px");
    }
    readout.textContent = lines.join("\n");
    host.style.opacity = "1";
  }

  addEventListener("resize", draw);
  applyPass();
  draw();

  window.__btkMeasure = { snapshot, place, setShot, traceColor, reading, schema: SCHEMA };
  return snapshot();
})();
