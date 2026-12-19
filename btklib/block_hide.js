/* Temporarily hide HTML blocks and report remaining geometry. */
(() => {
  const SCHEMA = "btk-block-hide/1";
  const HOST = "data-btk-block-host";
  const SKIP = "script,style,link,meta,noscript,template,[" + HOST + "],[data-btk-measure-host]";
  const SEMANTIC = "header,nav,main,footer,aside,section,article,form,[data-block],[data-btk-block],[role=banner],[role=navigation],[role=main],[role=contentinfo],[role=complementary]";
  if (window.__btkBlocks && document.querySelector("[" + HOST + "]")) {
    return window.__btkBlocks.snapshot();
  }

  const saved = new Map();
  let mode = "layout";
  let blocks = [];

  function hostNode(el) {
    return !el || el.closest("[" + HOST + "],[data-btk-measure-host]");
  }

  function labelOf(el, index) {
    const heading = el.querySelector("h1,h2,h3,h4,h5,h6");
    const text = ((heading && heading.textContent) || el.getAttribute("aria-label") || el.textContent || el.id || el.tagName)
      .replace(/\s+/g, " ").trim();
    return (text || el.tagName.toLowerCase()).slice(0, 48) || ("block-" + index);
  }

  function boxOf(el) {
    const r = el.getBoundingClientRect();
    return { x: r.x, y: r.y, width: r.width, height: r.height };
  }

  function visible(el) {
    if (!el.isConnected) return false;
    const style = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    return style.display !== "none" && style.visibility !== "hidden" && r.width > 0 && r.height > 0;
  }

  function textOf(el) {
    return (el.innerText || "").replace(/\s+/g, " ").trim();
  }

  function discover() {
    const found = [];
    const seen = new Set();
    const push = (el) => {
      if (!el || seen.has(el) || hostNode(el) || el.matches(SKIP)) return;
      seen.add(el);
      if (!el.dataset.btkBlockId) el.dataset.btkBlockId = "b" + (found.length + 1);
      found.push(el);
    };
    document.querySelectorAll(SEMANTIC).forEach(push);
    if (found.length < 2) {
      document.querySelectorAll("body > *").forEach(push);
    }
    blocks = found.map((el, index) => {
      let parent = el.parentElement, parentId = null;
      while (parent) {
        if (parent.dataset && parent.dataset.btkBlockId && seen.has(parent)) {
          parentId = parent.dataset.btkBlockId;
          break;
        }
        parent = parent.parentElement;
      }
      return {
        id: el.dataset.btkBlockId,
        tag: el.tagName.toLowerCase(),
        label: labelOf(el, index + 1),
        parent: parentId,
        selector: el.id ? "#" + el.id : "[data-btk-block-id=\"" + el.dataset.btkBlockId + "\"]",
      };
    });
    return blocks.slice();
  }

  function element(id) {
    return document.querySelector("[data-btk-block-id=\"" + id + "\"]");
  }

  function hide(id, hideMode) {
    const el = element(id);
    if (!el) throw new Error("unknown block " + id);
    if (!saved.has(id)) {
      saved.set(id, {
        display: el.style.getPropertyValue("display"),
        displayPriority: el.style.getPropertyPriority("display"),
        visibility: el.style.getPropertyValue("visibility"),
        visibilityPriority: el.style.getPropertyPriority("visibility"),
        hadStyle: el.hasAttribute("style"),
      });
    }
    const use = hideMode || mode;
    if (use === "paint") el.style.setProperty("visibility", "hidden", "important");
    else el.style.setProperty("display", "none", "important");
    el.setAttribute("data-btk-hidden", use);
    draw();
    return observe();
  }

  function show(id) {
    const el = element(id);
    const prev = saved.get(id);
    if (!el || !prev) return observe();
    if (prev.display) el.style.setProperty("display", prev.display, prev.displayPriority);
    else el.style.removeProperty("display");
    if (prev.visibility) el.style.setProperty("visibility", prev.visibility, prev.visibilityPriority);
    else el.style.removeProperty("visibility");
    if (!prev.hadStyle && !el.getAttribute("style")) el.removeAttribute("style");
    el.removeAttribute("data-btk-hidden");
    saved.delete(id);
    draw();
    return observe();
  }

  function restoreAll() {
    for (const id of [...saved.keys()]) show(id);
    return observe();
  }

  function hiddenIds() {
    return [...saved.keys()];
  }

  function controls() {
    return [...document.querySelectorAll("a[href],button,input,select,textarea,[role=button]")]
      .filter((el) => !hostNode(el) && visible(el))
      .slice(0, 40)
      .map((el, index) => {
        const r = el.getBoundingClientRect();
        const x = Math.floor(r.x + r.width / 2), y = Math.floor(r.y + r.height / 2);
        const hits = document.elementsFromPoint(x, y).filter((node) => !hostNode(node));
        const hit = hits[0] || null;
        const ok = hit && (el === hit || el.contains(hit));
        return {
          id: el.id || ("c" + (index + 1)),
          label: labelOf(el, index + 1),
          box: { x: r.x, y: r.y, width: r.width, height: r.height },
          hit: Boolean(ok),
          blocker: ok || !hit ? null : (hit.id ? "#" + hit.id : hit.tagName.toLowerCase()),
          point: { x, y },
        };
      });
  }

  function observe() {
    if (!blocks.length) discover();
    const rows = blocks.map((block) => {
      const el = element(block.id);
      const box = el ? boxOf(el) : { x: 0, y: 0, width: 0, height: 0 };
      return {
        ...block,
        hidden: saved.has(block.id),
        visible: Boolean(el && visible(el)),
        box,
        text: el ? textOf(el) : "",
      };
    });
    return {
      schema: SCHEMA,
      mode,
      viewport: { width: innerWidth, height: innerHeight },
      hidden: hiddenIds(),
      blocks: rows,
      controls: controls(),
    };
  }

  const host = document.createElement("div");
  host.setAttribute(HOST, "1");
  Object.assign(host.style, {
    position: "fixed", right: "8px", top: "8px", left: "auto", zIndex: "2147483646",
    width: "240px", maxWidth: "min(240px, calc(100% - 16px))", maxHeight: "calc(100% - 16px)",
    overflow: "auto", pointerEvents: "auto", background: "rgba(20,22,26,0.92)",
    color: "#f2f4f8", padding: "6px", font: "12px/1.35 Meiryo, sans-serif",
  });
  (document.body || document.documentElement).appendChild(host);

  function button(label, onClick) {
    const el = document.createElement("button");
    el.type = "button";
    el.textContent = label;
    Object.assign(el.style, { font: "inherit", cursor: "pointer", margin: "0 4px 4px 0" });
    el.addEventListener("click", (ev) => { ev.preventDefault(); ev.stopPropagation(); onClick(); });
    return el;
  }

  function draw() {
    if (!blocks.length) discover();
    host.replaceChildren();
    host.append(
      button("戻す", restoreAll),
      button(mode === "layout" ? "配置ごと外す" : "見た目だけ外す", () => {
        mode = mode === "layout" ? "paint" : "layout";
        draw();
      }),
    );
    const list = document.createElement("div");
    for (const block of blocks) {
      const row = document.createElement("label");
      Object.assign(row.style, { display: "block", cursor: "pointer" });
      const box = document.createElement("input");
      box.type = "checkbox";
      box.checked = !saved.has(block.id);
      box.addEventListener("change", () => { if (box.checked) show(block.id); else hide(block.id); });
      row.append(box, document.createTextNode(" " + block.id + " " + block.tag + " " + block.label));
      list.append(row);
    }
    host.append(list);
    const report = observe();
    const note = document.createElement("pre");
    note.style.whiteSpace = "pre-wrap";
    note.style.margin = "6px 0 0";
    const hidden = report.blocks.filter((b) => b.hidden).map((b) => b.id).join(",") || "なし";
    const blocked = report.controls.filter((c) => !c.hit).map((c) => c.label + "←" + c.blocker);
    note.textContent = "外している: " + hidden + "\n隠れている操作: " + (blocked.join(" / ") || "なし");
    host.append(note);
  }

  discover();
  draw();
  window.__btkBlocks = { schema: SCHEMA, discover, hide, show, restoreAll, observe, snapshot: observe, setMode(next) { mode = next; } };
  return observe();
})();
