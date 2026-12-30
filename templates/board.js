const ICONS = /*__ICONS_DATA__*/{};
const INITIAL_BOARD = /*__BOARD_DATA__*/{"title":"","subtitle":"","view":"flow","zones":[],"nodes":[],"edges":[]};

const HAS_TABS = Array.isArray(INITIAL_BOARD.pages) && INITIAL_BOARD.pages.length >= 2;
const pagesState = HAS_TABS ? JSON.parse(JSON.stringify(INITIAL_BOARD.pages)) : null;
let currentPageIdx = 0;
const answersByPage = new Map();
const camByPage = new Map();

function pageGrilling(p) {
  return typeof p.grilling === "boolean"
    ? p.grilling
    : (p.nodes || []).some(nodeAsksQuestion);
}

let board = HAS_TABS ? pagesState[0] : JSON.parse(JSON.stringify(INITIAL_BOARD));
let VIEW = board.view === "mindmap" ? "mindmap" : "flow";
let isMindmap = VIEW === "mindmap";
let GRILLING = pageGrilling(board);
let activeNodeId = null;
let answers = new Map();
if (HAS_TABS) answersByPage.set(board.id, answers);

const cam = { x: 0, y: 0, z: 1 };
const activePointers = new Map();
let isPanning = false;
let panStart = { x: 0, y: 0, cx: 0, cy: 0, moved: false };
let dragNode = null;
let pinchState = null;

const viewportEl = document.getElementById("viewport");
const worldEl = document.getElementById("world");
const gridEl = document.getElementById("grid-layer");
const zonesEl = document.getElementById("zones-layer");
const wiresSvg = document.getElementById("wires-svg");
const nodesEl = document.getElementById("nodes-layer");

function cssVar(name, fallback) {
  if (typeof getComputedStyle !== "function") return fallback;
  const val = getComputedStyle(document.body || document.documentElement).getPropertyValue(name);
  return (val && val.trim()) ? val.trim() : fallback;
}

function nodeAsksQuestion(n) {
  if (!n) return false;
  if (n.question !== undefined && n.question !== null && n.question !== false && (typeof n.question !== "string" || n.question.trim() !== "")) return true;
  if (Array.isArray(n.ticks) && n.ticks.length > 0) return true;
  if (n.ynLabel !== undefined && n.ynLabel !== null && n.ynLabel !== false && (typeof n.ynLabel !== "string" || n.ynLabel.trim() !== "")) return true;
  return false;
}

function safeImgSrc(src) {
  if (typeof src !== "string") return "";
  return /^data:image\/(png|jpeg|jpg|webp|gif);base64,[A-Za-z0-9+/=\s]+$/i.test(src) ? src : "";
}

function esc(val) {
  return String(val == null ? "" : val)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function renderIcon(name) {
  const rec = (Object.prototype.hasOwnProperty.call(ICONS, name) && ICONS[name]) || ICONS.clock || { vb: "0 0 24 24", mode: "stroke", body: '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>' };
  const vb = esc(rec.vb || "0 0 24 24");
  if (rec.mode === "fill") {
    return '<svg width="18" height="18" viewBox="' + vb + '" fill="currentColor" stroke="none" aria-hidden="true">' + rec.body + '</svg>';
  }
  return '<svg width="18" height="18" viewBox="' + vb + '" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + rec.body + '</svg>';
}

function ynLabels(n) {
  if (n.ynLabel === false) return null;
  if (isMindmap && !n.question && !n.ynLabel) {
    return { heading: "Clear so far? (optional)", yes: n.yesText || "Got it", no: n.noText || "Still unclear" };
  }
  return {
    heading: (n.ynLabel || "Quick choice") + " (optional)",
    yes: n.yesText || "Yes",
    no: n.noText || "No"
  };
}

function ensureAns(id) {
  if (!answers.has(id)) answers.set(id, { yn: null, ticks: [], note: "" });
  return answers.get(id);
}

function isAnsFilledForPage(p, ansObj) {
  if (!ansObj) return false;
  if (!pageGrilling(p)) return Boolean((ansObj.note || "").trim());
  return Boolean(ansObj.yn) || (ansObj.ticks && ansObj.ticks.length > 0) || Boolean((ansObj.note || "").trim());
}

function isNodeAnswered(id) {
  return isAnsFilledForPage(board, answers.get(id));
}

function formatAnsForPage(p, n, a) {
  if (!pageGrilling(p)) return (a.note || "").trim();
  const bits = [];
  if (a.yn) bits.push(a.yn);
  if (a.ticks && a.ticks.length && Array.isArray(n.ticks)) {
    bits.push(a.ticks.map(i => n.ticks[i] ? n.ticks[i].label : "").filter(Boolean).join(" + "));
  }
  const note = (a.note || "").trim();
  if (note) bits.push(note);
  return bits.join(" · ");
}

function isNodeFlagged(n, a) {
  if (!GRILLING || !a || !a.yn) return false;
  const labels = ynLabels(n);
  return labels ? a.yn === labels.no : false;
}

function formatNodeAnswer(n, a) {
  return formatAnsForPage(board, n, a);
}

function applyCamera() {
  worldEl.style.transform = "translate(" + cam.x + "px, " + cam.y + "px) scale(" + cam.z + ")";
  const gs = 28 * cam.z;
  gridEl.style.backgroundSize = gs + "px " + gs + "px";
  gridEl.style.backgroundPosition = (cam.x % gs) + "px " + (cam.y % gs) + "px";
  document.getElementById("zoom-val").textContent = Math.round(cam.z * 100) + "%";
}

function fitToScreen(animate) {
  const items = [...(board.zones || []), ...(board.nodes || [])];
  if (!items.length) return;
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  items.forEach(it => {
    const w = it.w || 302;
    const h = it.h || 98;
    minX = Math.min(minX, it.x);
    minY = Math.min(minY, it.y);
    maxX = Math.max(maxX, it.x + w);
    maxY = Math.max(maxY, it.y + h);
  });
  const pad = window.innerWidth <= 640 ? 44 : 88;
  const bw = (maxX - minX) + pad * 2;
  const bh = (maxY - minY) + pad * 2;
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const scale = Math.max(0.32, Math.min(1.05, Math.min(vw / bw, (vh - 130) / bh)));
  cam.z = scale;
  cam.x = (vw - (maxX - minX) * scale) / 2 - minX * scale;
  cam.y = (vh - (maxY - minY) * scale) / 2 - minY * scale;
  if (animate) {
    worldEl.style.transition = "transform 0.26s cubic-bezier(0.22,1,0.36,1)";
    applyCamera();
    setTimeout(() => { worldEl.style.transition = ""; }, 280);
  } else {
    applyCamera();
  }
}

function panToNode(id, instant) {
  const n = board.nodes.find(x => x.id === id);
  if (!n) return;
  const isMobile = window.innerWidth <= 640;
  const drawerOffset = isMobile ? 0 : (window.innerWidth <= 1024 ? 180 : 198);
  const targetCx = (window.innerWidth - drawerOffset) / 2;
  const targetCy = isMobile ? window.innerHeight * 0.18 : window.innerHeight / 2;
  if (isMobile && cam.z < 0.72) cam.z = 0.78;
  cam.x = targetCx - (n.x + (n.w || 302) / 2) * cam.z;
  cam.y = targetCy - (n.y + (n.h || 98) / 2) * cam.z;
  if (instant) {
    worldEl.style.transition = "";
    applyCamera();
  } else {
    worldEl.style.transition = "transform 0.26s cubic-bezier(0.22,1,0.36,1)";
    applyCamera();
    setTimeout(() => { worldEl.style.transition = ""; }, 280);
  }
}

function stepZoom(delta, cx, cy) {
  const oldZ = cam.z;
  const newZ = Math.max(0.30, Math.min(2.2, +(oldZ + delta).toFixed(2)));
  const px = cx !== undefined ? cx : window.innerWidth / 2;
  const py = cy !== undefined ? cy : window.innerHeight / 2;
  cam.x = px - (px - cam.x) * (newZ / oldZ);
  cam.y = py - (py - cam.y) * (newZ / oldZ);
  cam.z = newZ;
  applyCamera();
}

function startPinchIfReady() {
  if (activePointers.size !== 2) return;
  const pts = Array.from(activePointers.values());
  const dx = pts[1].x - pts[0].x;
  const dy = pts[1].y - pts[0].y;
  pinchState = {
    dist: Math.max(10, Math.hypot(dx, dy)),
    cx: (pts[0].x + pts[1].x) / 2,
    cy: (pts[0].y + pts[1].y) / 2,
    z: cam.z,
    camX: cam.x,
    camY: cam.y
  };
  if (dragNode) { dragNode.el.classList.remove("dragging"); dragNode = null; }
  isPanning = false;
  viewportEl.classList.remove("panning");
}

viewportEl.addEventListener("pointerdown", ev => {
  if (ev.target.closest(".hud-pill") || ev.target.closest(".q-drawer") || ev.target.closest(".fallback-copy-box")) return;
  activePointers.set(ev.pointerId, { x: ev.clientX, y: ev.clientY });
  if (activePointers.size === 2) {
    startPinchIfReady();
    return;
  }
  if (ev.target.closest(".node-card")) return;
  isPanning = true;
  panStart = { x: ev.clientX, y: ev.clientY, cx: cam.x, cy: cam.y, moved: false };
  viewportEl.classList.add("panning");
  try { viewportEl.setPointerCapture(ev.pointerId); } catch (_) {}
});

viewportEl.addEventListener("pointermove", ev => {
  if (activePointers.has(ev.pointerId)) {
    activePointers.set(ev.pointerId, { x: ev.clientX, y: ev.clientY });
  }
  if (pinchState && activePointers.size === 2) {
    const pts = Array.from(activePointers.values());
    const dist = Math.max(10, Math.hypot(pts[1].x - pts[0].x, pts[1].y - pts[0].y));
    const midX = (pts[0].x + pts[1].x) / 2;
    const midY = (pts[0].y + pts[1].y) / 2;
    const newZ = Math.max(0.30, Math.min(2.2, +(pinchState.z * (dist / pinchState.dist)).toFixed(3)));
    const worldX = (pinchState.cx - pinchState.camX) / pinchState.z;
    const worldY = (pinchState.cy - pinchState.camY) / pinchState.z;
    cam.z = newZ;
    cam.x = midX - worldX * newZ;
    cam.y = midY - worldY * newZ;
    applyCamera();
    return;
  }
  if (dragNode) {
    const dx = (ev.clientX - dragNode.startX) / cam.z;
    const dy = (ev.clientY - dragNode.startY) / cam.z;
    if (Math.hypot(ev.clientX - dragNode.startX, ev.clientY - dragNode.startY) > 5) {
      dragNode.moved = true;
      dragNode.el.classList.add("dragging");
    }
    if (dragNode.moved) {
      const n = board.nodes.find(x => x.id === dragNode.id);
      n.x = Math.round(dragNode.origX + dx);
      n.y = Math.round(dragNode.origY + dy);
      dragNode.el.style.left = n.x + "px";
      dragNode.el.style.top = n.y + "px";
      syncBranchSides();
      renderWires();
    }
    return;
  }
  if (!isPanning) return;
  const dx = ev.clientX - panStart.x;
  const dy = ev.clientY - panStart.y;
  if (Math.hypot(dx, dy) > 4) panStart.moved = true;
  cam.x = panStart.cx + dx;
  cam.y = panStart.cy + dy;
  applyCamera();
});

function handlePointerEnd(ev) {
  activePointers.delete(ev.pointerId);
  if (pinchState && activePointers.size < 2) {
    pinchState = null;
    return;
  }
  if (dragNode && dragNode.pointerId === ev.pointerId) {
    const done = dragNode;
    dragNode = null;
    done.el.classList.remove("dragging");
    if (!done.moved) openQuestion(done.id);
    return;
  }
  if (isPanning) {
    isPanning = false;
    viewportEl.classList.remove("panning");
    if (!panStart.moved && activeNodeId) closeDrawer();
  }
}

viewportEl.addEventListener("pointerup", handlePointerEnd);
viewportEl.addEventListener("pointercancel", handlePointerEnd);

viewportEl.addEventListener("wheel", ev => {
  ev.preventDefault();
  stepZoom(ev.deltaY < 0 ? 0.10 : -0.10, ev.clientX, ev.clientY);
}, { passive: false });

document.addEventListener("keydown", ev => {
  if (ev.target && (ev.target.tagName === "INPUT" || ev.target.tagName === "TEXTAREA")) {
    if (ev.key === "Escape") ev.target.blur();
    return;
  }
  if (ev.key === "Escape") {
    closeFallbackBox();
    if (activeNodeId) closeDrawer();
  } else if (ev.key === "ArrowRight" && activeNodeId) {
    stepCard(1);
  } else if (ev.key === "ArrowLeft" && activeNodeId) {
    stepCard(-1);
  }
});

function anchorPt(a, b) {
  const aw = a.w || 302, ah = a.h || 98;
  const bw = b.w || 302, bh = b.h || 98;
  const ca = { x: a.x + aw / 2, y: a.y + ah / 2 };
  const cb = { x: b.x + bw / 2, y: b.y + bh / 2 };
  const dx = cb.x - ca.x, dy = cb.y - ca.y;
  if (isMindmap || Math.abs(dx) * ah > Math.abs(dy) * aw) {
    return { x: dx >= 0 ? a.x + aw : a.x, y: ca.y, horiz: true };
  }
  return { x: ca.x, y: dy >= 0 ? a.y + ah : a.y, horiz: false };
}

function boardStorageKey() {
  const raw = (INITIAL_BOARD.title || INITIAL_BOARD.name || "") + "|" + (HAS_TABS ? pagesState.map(p => p.id).join(",") : (board.view || "flow"));
  let h = 2166136261;
  for (let i = 0; i < raw.length; i++) {
    h ^= raw.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return "vb-theme-" + (h >>> 0).toString(36);
}

const THEME_KEY = boardStorageKey();
let themeOverride = null;
let clearAllArmed = false;
let clearAllTimer = null;
const THEME_ZONES = /*__THEME_ZONES__*/{};
const FALLBACK_THEME_ZONES = {
  dark: [
    { bg: "rgba(28, 33, 45, 0.58)", border: "#343D52", dot: "#E5E9F2" },
    { bg: "rgba(25, 36, 56, 0.58)", border: "#324A72", dot: "#E05258" },
    { bg: "rgba(22, 42, 37, 0.58)", border: "#2A5A4B", dot: "#34D399" },
    { bg: "rgba(44, 36, 26, 0.58)", border: "#604C32", dot: "#FBBF24" }
  ],
  light: [
    { bg: "rgba(255, 255, 255, 0.56)", border: "#CCD3E0", dot: "#0C0D10" },
    { bg: "rgba(240, 244, 251, 0.58)", border: "#C4CFE3", dot: "#D9171C" },
    { bg: "rgba(239, 248, 243, 0.56)", border: "#BDDAC8", dot: "#15803D" },
    { bg: "rgba(248, 245, 238, 0.56)", border: "#D9CEBA", dot: "#8A5A1A" }
  ]
};
const MOON_SVG = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/></svg>';
const SUN_SVG = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/><path d="m19.07 4.93-1.41 1.41"/></svg>';

function hexLuminance(c) {
  const m = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec((c || "").trim());
  if (!m) return null;
  const hex = m[1].length === 3 ? m[1].replace(/./g, ch => ch + ch) : m[1];
  const v = parseInt(hex, 16);
  const chan = x => {
    const s = x / 255;
    return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
  };
  return 0.2126 * chan((v >> 16) & 255) + 0.7152 * chan((v >> 8) & 255) + 0.0722 * chan(v & 255);
}

function isDarkHex(c) {
  const l = hexLuminance(c);
  return l !== null && l < 0.22;
}

function isLightHex(c) {
  const l = hexLuminance(c);
  return l !== null && l > 0.72;
}

const BASE_IS_DARK = isDarkHex(cssVar("--surface", "#FFFFFF"));

function isDarkTheme() {
  if (themeOverride) return themeOverride === "dark";
  return BASE_IS_DARK;
}

function resolveAccentColor(accent) {
  const dark = isDarkTheme();
  const fallback = cssVar("--ink-soft", dark ? "#BAC4D6" : "#4B5362");
  if (dark && isDarkHex(accent)) return fallback;
  if (!dark && isLightHex(accent)) return fallback;
  return accent;
}

function updateThemeBtn() {
  const btn = document.getElementById("theme-btn");
  if (!btn) return;
  const dark = isDarkTheme();
  btn.innerHTML = dark ? SUN_SVG : MOON_SVG;
  btn.title = dark ? "Switch to light mode" : "Switch to dark mode";
}

function applyThemeChoice(mode) {
  const target = (mode === "dark" || mode === "light") ? mode : null;
  if (!target || (target === "dark") === BASE_IS_DARK) themeOverride = null;
  else themeOverride = target;
  document.body.classList.toggle("theme-dark", themeOverride === "dark");
  document.body.classList.toggle("theme-light", themeOverride === "light");
  updateThemeBtn();
}

function toggleTheme() {
  const next = isDarkTheme() ? "light" : "dark";
  applyThemeChoice(next);
  try { localStorage.setItem(THEME_KEY, next); } catch (_) {}
  renderZones();
  renderNodes();
  renderWires();
}

function renderZones() {
  const mode = themeOverride;
  const pool = mode ? ((THEME_ZONES && THEME_ZONES[mode]) || FALLBACK_THEME_ZONES[mode]) : null;
  const defBg = cssVar("--surface-hud", "rgba(255,255,255,0.56)");
  const defBorder = cssVar("--steel-soft", "#CCD3E0");
  const defDot = cssVar("--ink", "#0C0D10");
  zonesEl.innerHTML = (board.zones || []).map((z, idx) => {
    const zx = Number(z.x) || 0, zy = Number(z.y) || 0;
    const zw = Number(z.w) || 0, zh = Number(z.h) || 0;
    const custom = Array.isArray(z._custom) ? z._custom : [];
    const ov = pool && pool.length ? pool[idx % pool.length] : null;
    const bg = (ov && !custom.includes("bg")) ? ov.bg : (z.bg || defBg);
    const border = (ov && !custom.includes("border")) ? ov.border : (z.border || defBorder);
    const dot = (ov && !custom.includes("dot")) ? ov.dot : (z.dot || defDot);
    return (
      '<div class="zone-box" style="left:' + zx + 'px;top:' + zy + 'px;width:' + zw + 'px;height:' + zh + 'px;--zone-bg:' + esc(bg) + ';--zone-border:' + esc(border) + ';--zone-dot:' + esc(dot) + ';">' +
      '<div class="zone-pill"><span class="zone-dot"></span><span>' + esc(z.title) + '</span>' +
      (z.sub ? '<span class="zone-sub">&middot; ' + esc(z.sub) + '</span>' : '') +
      '</div></div>'
    );
  }).join("");
}

function renderWires() {
  const byId = new Map(board.nodes.map(n => [n.id, n]));
  const items = [];
  const wireMuted = cssVar("--wire", "#8C95A6");
  const wireActive = cssVar("--ink", "#0C0D10");
  const labelBg = cssVar("--surface", "#FFFFFF");
  const labelBorder = cssVar("--wire-label-border", "#CDD4E0");
  const labelInk = cssVar("--wire-label-ink", "#4B5362");

  (board.edges || []).forEach(e => {
    const a = byId.get(e.from), c = byId.get(e.to);
    if (!a || !c) return;
    const p1 = anchorPt(a, c), p2 = anchorPt(c, a);
    const mx = (p1.x + p2.x) / 2, my = (p1.y + p2.y) / 2;
    const c1x = p1.horiz ? mx : p1.x, c1y = p1.horiz ? p1.y : my;
    const c2x = p1.horiz ? mx : p2.x, c2y = p1.horiz ? p2.y : my;
    const isHit = activeNodeId && (e.from === activeNodeId || e.to === activeNodeId);
    const op = activeNodeId ? (isHit ? 1 : 0.20) : 0.92;
    const accent = isMindmap ? (c.accent || a.accent || wireMuted) : wireMuted;
    const stroke = isHit ? wireActive : resolveAccentColor(accent);
    const sw = isHit ? 2.6 : (isMindmap && a.root ? 2.3 : 1.85);
    const labelObj = e.label ? {
      text: e.label,
      x: 0.125 * p1.x + 0.375 * c1x + 0.375 * c2x + 0.125 * p2.x,
      y: 0.125 * p1.y + 0.375 * c1y + 0.375 * c2y + 0.125 * p2.y,
      w: e.label.length * 6.8 + 20,
      h: 22,
      isHit,
      op
    } : null;
    items.push({ p1, p2, c1x, c1y, c2x, c2y, stroke, sw, op, isHit, labelObj });
  });

  const labels = items.map(it => it.labelObj).filter(Boolean);
  for (let pass = 0; pass < 8; pass++) {
    for (let i = 0; i < labels.length; i++) {
      for (let j = i + 1; j < labels.length; j++) {
        const a = labels[i], b = labels[j];
        const minX = (a.w + b.w) / 2 + 8;
        const minY = a.h + 5;
        if (Math.abs(a.x - b.x) < minX && Math.abs(a.y - b.y) < minY) {
          const overlap = minY - Math.abs(a.y - b.y);
          const dir = a.y <= b.y ? -1 : 1;
          a.y += dir * (overlap / 2 + 1);
          b.y -= dir * (overlap / 2 + 1);
        }
      }
    }
  }

  let svg = '<defs>' +
    '<marker id="arr-muted" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">' +
    '<path d="M 0 1.5 L 9 5 L 0 8.5 z" fill="' + esc(wireMuted) + '" /></marker>' +
    '<marker id="arr-active" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">' +
    '<path d="M 0 1.5 L 9 5 L 0 8.5 z" fill="' + esc(wireActive) + '" /></marker>' +
    '</defs>';

  items.forEach(it => {
    const marker = isMindmap ? "" : (' marker-end="' + (it.isHit ? "url(#arr-active)" : "url(#arr-muted)") + '"');
    svg += '<g opacity="' + it.op + '"><path d="M ' + it.p1.x + ' ' + it.p1.y + ' C ' + it.c1x + ' ' + it.c1y + ', ' + it.c2x + ' ' + it.c2y + ', ' + it.p2.x + ' ' + it.p2.y + '" fill="none" stroke="' + esc(it.stroke) + '" stroke-width="' + it.sw + '"' + marker + ' /></g>';
  });

  labels.forEach(lb => {
    svg += '<g opacity="' + lb.op + '">' +
      '<rect x="' + (lb.x - lb.w / 2) + '" y="' + (lb.y - lb.h / 2) + '" width="' + lb.w + '" height="' + lb.h + '" rx="11" fill="' + esc(labelBg) + '" stroke="' + esc(lb.isHit ? wireActive : labelBorder) + '" stroke-width="1.2" />' +
      '<text x="' + lb.x + '" y="' + (lb.y + 3.5) + '" text-anchor="middle" font-size="11" font-weight="600" fill="' + esc(lb.isHit ? wireActive : labelInk) + '">' + esc(lb.text) + '</text>' +
      '</g>';
  });

  wiresSvg.innerHTML = svg;
}

function syncBranchSides() {
  if (!isMindmap) return;
  const r = board.nodes.find(x => x.root) || board.nodes[0];
  if (!r) return;
  const rcx = r.x + (r.w || 310) / 2;
  const cs = nodesEl.children || [];
  board.nodes.forEach((m, i) => {
    const c = cs[i];
    if (!c || m.root) return;
    const l = m.x + (m.w || 302) / 2 < rcx;
    c.classList.toggle("branch-left", l);
    const p = m.ports, np = l ? "r" : "l";
    if (p && p.length === 1 && (p[0] === "l" || p[0] === "r") && p[0] !== np) {
      p[0] = np;
      const s = c.querySelector(".port");
      if (s) s.className = "port port-" + np;
    }
  });
}

function renderNodes() {
  const connected = new Set();
  if (activeNodeId) {
    connected.add(activeNodeId);
    (board.edges || []).forEach(e => {
      if (e.from === activeNodeId) connected.add(e.to);
      if (e.to === activeNodeId) connected.add(e.from);
    });
  }

  nodesEl.innerHTML = "";
  const rootNode = isMindmap ? (board.nodes.find(x => x.root) || board.nodes[0]) : null;
  const rootCx = rootNode ? (rootNode.x + (rootNode.w || 310) / 2) : 0;
  board.nodes.forEach(n => {
    const a = answers.get(n.id);
    const done = isNodeAnswered(n.id);
    const flagged = done && isNodeFlagged(n, a);
    const isDim = activeNodeId && !connected.has(n.id);
    const isLeftBranch = isMindmap && !n.root && rootNode && (n.x + (n.w || 302) / 2) < rootCx;

    const imgSrc = safeImgSrc(n.image);
    const imgFit = n.imageFit === "cover" ? "cover" : "contain";
    const cls = [
      "node-card",
      n.root ? "is-root" : "",
      isLeftBranch ? "branch-left" : "",
      imgSrc ? "has-image" : "",
      activeNodeId === n.id ? "active" : "",
      done ? (GRILLING ? (flagged ? "flagged" : "answered") : "has-note") : "",
      isDim ? "dimmed" : ""
    ].filter(Boolean).join(" ");

    const card = document.createElement("div");
    card.className = cls;
    card.style.left = n.x + "px";
    card.style.top = n.y + "px";
    card.style.width = (n.w || 302) + "px";
    card.style.minHeight = (n.h || 98) + "px";
    if (n.accent) {
      card.style.setProperty("--card-accent", resolveAccentColor(n.accent));
    }

    const portsHtml = (n.ports || []).map(p => '<span class="port port-' + esc(p) + '"></span>').join("");
    let badgeHtml = "";
    if (!GRILLING) {
      if (done) badgeHtml = '<span class="q-badge note-pill">Note</span>';
    } else if (done) {
      badgeHtml = flagged
        ? '<span class="q-badge flagged">! Review</span>'
        : ('<span class="q-badge done">&#10003; ' + (isMindmap && !n.question ? "Clear" : "Done") + '</span>');
    } else if (!isMindmap || n.question) {
      badgeHtml = '<span class="q-badge pending"><span class="sec-dot"></span>Question</span>';
    } else if (!n.root) {
      badgeHtml = '<span class="q-badge pending"><span class="sec-dot"></span>Read</span>';
    }

    const previewHtml = done
      ? ('<div class="node-answer-preview">' + esc(formatNodeAnswer(n, a)) + '</div>')
      : "";
    const accentHtml = isMindmap && !n.root && n.accent ? '<span class="node-accent"></span>' : "";

    const imgHtml = imgSrc
      ? ('<div class="node-img-frame' + (imgFit === "cover" ? " is-cover" : "") + '"><img src="' + imgSrc + '" alt="' + esc(n.imageAlt || n.title) + '" /></div>')
      : "";
    const innerRow = '<div class="node-icon-col"><div class="node-icon-dial">' + renderIcon(n.icon) + '</div></div>' +
      '<div class="node-content">' +
      '<div class="node-meta"><span class="watch-num">' + esc(n.id) + '</span><span>' + esc(n.tag || (n.root ? "Core idea" : "Topic")) + '</span></div>' +
      '<div class="node-title">' + esc(n.title) + '</div>' +
      (n.sub ? '<div class="node-sub">' + esc(n.sub) + '</div>' : '') +
      previewHtml +
      '</div>';

    card.innerHTML = badgeHtml + accentHtml + portsHtml + imgHtml + (imgSrc ? ('<div class="node-main-row">' + innerRow + '</div>') : innerRow);

    card.addEventListener("pointerdown", ev => {
      activePointers.set(ev.pointerId, { x: ev.clientX, y: ev.clientY });
      if (activePointers.size === 2) {
        startPinchIfReady();
        return;
      }
      ev.stopPropagation();
      dragNode = {
        id: n.id, el: card, pointerId: ev.pointerId,
        startX: ev.clientX, startY: ev.clientY, origX: n.x, origY: n.y, moved: false
      };
      try { viewportEl.setPointerCapture(ev.pointerId); } catch (_) {}
    });
    nodesEl.appendChild(card);
  });
}

function openQuestion(id) {
  activeNodeId = id;
  renderNodes();
  renderWires();
  renderDrawer();
  document.getElementById("q-drawer").classList.add("open");
}

function closeDrawer() {
  activeNodeId = null;
  document.getElementById("q-drawer").classList.remove("open");
  renderNodes();
  renderWires();
}

function renderDrawer() {
  if (!activeNodeId) return;
  const n = board.nodes.find(x => x.id === activeNodeId);
  if (!n) return;
  const a = ensureAns(n.id);
  document.getElementById("qd-kicker").textContent = n.id + " · " + (n.tag || (n.root ? "Core idea" : "Topic"));
  document.getElementById("qd-title").textContent = n.title;

  const parts = [];
  const dImgSrc = safeImgSrc(n.image);
  if (dImgSrc) {
    const dFit = n.imageFit === "cover" ? "cover" : "contain";
    parts.push('<div class="qd-img-frame' + (dFit === "cover" ? " is-cover" : "") + '"><img src="' + dImgSrc + '" alt="' + esc(n.imageAlt || n.title) + '" /></div>');
  }
  if (n.context) parts.push('<p class="qd-context">' + esc(n.context) + '</p>');
  if (Array.isArray(n.points) && n.points.length) {
    parts.push('<ul class="qd-points">' + n.points.map(pt => '<li>' + esc(pt) + '</li>').join("") + '</ul>');
  }

  if (GRILLING) {
    if (n.question) parts.push('<p class="qd-question">' + esc(n.question) + '</p>');

    const yn = ynLabels(n);
    if (yn) {
      parts.push(
        '<div><p class="section-hint">' + esc(yn.heading) + '</p><div class="yn-row">' +
        '<button type="button" class="yn-btn' + (a.yn === yn.yes ? " yes-on" : "") + '" data-yn="' + esc(yn.yes) + '">&#10003; ' + esc(yn.yes) + '</button>' +
        '<button type="button" class="yn-btn' + (a.yn === yn.no ? " no-on" : "") + '" data-yn="' + esc(yn.no) + '">&times; ' + esc(yn.no) + '</button>' +
        '</div></div>'
      );
    }

    if (Array.isArray(n.ticks) && n.ticks.length) {
      const isSingle = Boolean(n.singleSelect);
      const ticksHtml = n.ticks.map((t, idx) => {
        const checked = a.ticks.includes(idx);
        return (
          '<button type="button" class="tick-btn' + (checked ? " checked" : "") + '" data-tick="' + idx + '">' +
          '<span class="tick-box' + (isSingle ? " radio" : "") + '">' + (checked ? (isSingle ? "&bull;" : "&#10003;") : "") + '</span>' +
          '<span class="tick-main">' +
          '<div class="tick-label">' + esc(t.label) + (t.rec ? '<span class="rec-tag">Best default</span>' : '') + '</div>' +
          (t.why ? '<div class="tick-why">' + esc(t.why) + '</div>' : '') +
          '</span></button>'
        );
      }).join("");
      parts.push('<div><p class="section-hint">' + (isSingle ? "Pick one option" : "Tick any options to combine") + '</p><div class="tick-list">' + ticksHtml + '</div></div>');
    }
  }

  if (n.note !== false) {
    const hint = !GRILLING
      ? "Leave a note or question for the agent (optional)"
      : (isMindmap && !n.question ? "Ask a follow-up (optional)" : "Custom answer (alone or combined)");
    const ph = n.notePlaceholder || (!GRILLING
      ? "Write a note or question..."
      : (isMindmap && !n.question ? "Write what is still confusing..." : "Add your own note or answer..."));
    parts.push('<div><p class="section-hint">' + esc(hint) + '</p><input class="qd-note" id="qd-note" type="text" placeholder="' + esc(ph) + '" value="' + esc(a.note || "") + '" /></div>');
  }

  const body = document.getElementById("qd-body");
  body.innerHTML = parts.join("");

  body.querySelectorAll(".yn-btn").forEach(btn => {
    btn.addEventListener("click", () => toggleYN(n.id, btn.getAttribute("data-yn")));
  });
  body.querySelectorAll(".tick-btn").forEach(btn => {
    btn.addEventListener("click", () => toggleTick(n.id, Number(btn.getAttribute("data-tick")), Boolean(n.singleSelect)));
  });
  const noteInput = document.getElementById("qd-note");
  if (noteInput) {
    noteInput.addEventListener("input", () => setNote(n.id, noteInput.value));
  }
  const clearCardBtn = document.getElementById("qd-clear-btn");
  if (clearCardBtn) {
    clearCardBtn.hidden = !isNodeAnswered(n.id);
  }
}

function disarmClearAll() {
  clearAllArmed = false;
  if (clearAllTimer) { clearTimeout(clearAllTimer); clearAllTimer = null; }
}

function countAllAnswered() {
  if (!HAS_TABS) return (board.nodes || []).filter(n => isNodeAnswered(n.id)).length;
  let total = 0;
  pagesState.forEach(p => {
    const pAns = answersByPage.get(p.id) || new Map();
    (p.nodes || []).forEach(n => {
      if (isAnsFilledForPage(p, pAns.get(n.id))) total += 1;
    });
  });
  return total;
}

function clearCurrentCard() {
  if (!activeNodeId) return;
  disarmClearAll();
  answers.delete(activeNodeId);
  renderDrawer();
  renderNodes();
  updateStatusHUD();
}

function toggleYN(id, val) {
  disarmClearAll();
  const a = ensureAns(id);
  a.yn = (a.yn === val) ? null : val;
  renderDrawer();
  renderNodes();
  updateStatusHUD();
}

function toggleTick(id, idx, isSingle) {
  disarmClearAll();
  const a = ensureAns(id);
  if (isSingle) {
    a.ticks = a.ticks.includes(idx) ? [] : [idx];
  } else {
    const pos = a.ticks.indexOf(idx);
    if (pos >= 0) a.ticks.splice(pos, 1);
    else a.ticks.push(idx);
    a.ticks.sort((x, y) => x - y);
  }
  renderDrawer();
  renderNodes();
  updateStatusHUD();
}

function setNote(id, val) {
  disarmClearAll();
  const a = ensureAns(id);
  a.note = val;
  const clearCardBtn = document.getElementById("qd-clear-btn");
  if (clearCardBtn) clearCardBtn.hidden = !isNodeAnswered(id);
  renderNodes();
  updateStatusHUD();
}

function stepCard(dir) {
  if (!board.nodes.length) return;
  const idx = board.nodes.findIndex(x => x.id === activeNodeId);
  const next = board.nodes[(idx + dir + board.nodes.length) % board.nodes.length];
  openQuestion(next.id);
  panToNode(next.id);
}

function jumpNextQuestion() {
  if (!board.nodes.length) return;
  if (!GRILLING) {
    stepCard(1);
    return;
  }
  const curIdx = board.nodes.findIndex(x => x.id === activeNodeId);
  for (let off = 1; off <= board.nodes.length; off++) {
    const cand = board.nodes[(curIdx + off + board.nodes.length) % board.nodes.length];
    if (!isNodeAnswered(cand.id)) {
      openQuestion(cand.id);
      panToNode(cand.id);
      return;
    }
  }
  closeDrawer();
  fitToScreen(true);
}

function renderTabBar() {
  if (!HAS_TABS) return;
  const bar = document.getElementById("tab-bar");
  bar.innerHTML = pagesState.map((p, idx) => {
    const pAns = answersByPage.get(p.id) || new Map();
    const pg = pageGrilling(p);
    const doneCnt = (p.nodes || []).filter(n => isAnsFilledForPage(p, pAns.get(n.id))).length;
    const total = (p.nodes || []).length;
    let badge = "";
    if (pg) {
      const left = total - doneCnt;
      badge = left > 0
        ? ('<span class="tab-badge pending">' + left + '</span>')
        : '<span class="tab-badge done">&#10003;</span>';
    } else if (doneCnt > 0) {
      badge = '<span class="tab-badge note">' + doneCnt + '</span>';
    }
    return '<button type="button" class="tab-btn' + (idx === currentPageIdx ? " active" : "") + '" data-tab="' + idx + '">' + esc(p.label) + badge + '</button>';
  }).join("");
  bar.querySelectorAll(".tab-btn").forEach(btn => {
    btn.addEventListener("click", () => switchPage(Number(btn.getAttribute("data-tab"))));
  });
}

function switchPage(idx) {
  if (!HAS_TABS || idx === currentPageIdx || !pagesState[idx]) return;
  disarmClearAll();
  camByPage.set(board.id, { x: cam.x, y: cam.y, z: cam.z });
  currentPageIdx = idx;
  board = pagesState[idx];
  VIEW = board.view === "mindmap" ? "mindmap" : "flow";
  isMindmap = VIEW === "mindmap";
  GRILLING = pageGrilling(board);
  if (!answersByPage.has(board.id)) answersByPage.set(board.id, new Map());
  answers = answersByPage.get(board.id);
  activeNodeId = null;
  document.getElementById("q-drawer").classList.remove("open");
  renderAll();
  const savedCam = camByPage.get(board.id);
  if (savedCam) {
    cam.x = savedCam.x; cam.y = savedCam.y; cam.z = savedCam.z;
    applyCamera();
  } else {
    fitToScreen(false);
  }
}

const IS_HTTP = typeof location === "object" && location.protocol === "http:";
let submitState = 0, sentNotice = "";

function updateCopyAndClearUI(copyBtn, reply) {
  const allCount = countAllAnswered();
  const tabCount = (board.nodes || []).filter(n => isNodeAnswered(n.id)).length;
  const copyLabel = HAS_TABS ? (allCount ? ("Copy All (" + allCount + ")") : "Copy All") : "Copy Reply";
  if (!copyBtn.classList.contains("copied")) copyBtn.textContent = copyLabel;
  copyBtn.title = HAS_TABS ? "Copies every answered card across all tabs" : "Copies every answered card on this board";
  copyBtn.disabled = !reply;

  const sb = document.getElementById("submit-btn");
  if (sb && IS_HTTP) {
    document.body.classList.add("http-submit");
    sb.hidden = false;
    if (!reply && submitState === 3) submitState = 0;
    sb.disabled = submitState === 1 || submitState === 2 || !reply;
    sb.classList.toggle("ready-glow", copyBtn.classList.contains("ready-glow"));
    if (submitState === 0 || submitState === 3) sb.textContent = submitState === 3 ? "Retry" : "Submit";
  }

  const clearBtn = document.getElementById("clear-btn");
  if (!clearBtn) return;
  clearBtn.disabled = allCount === 0;
  clearBtn.classList.toggle("confirm-all", clearAllArmed);
  if (clearAllArmed) {
    clearBtn.textContent = HAS_TABS ? "Clear all?" : "Confirm clear?";
    clearBtn.title = "Click again to clear every saved answer";
  } else if (HAS_TABS && tabCount > 0) {
    clearBtn.textContent = "Clear tab";
    clearBtn.title = "Clear answers on this tab only";
  } else if (HAS_TABS && allCount > 0) {
    clearBtn.textContent = "Clear all";
    clearBtn.title = "Click twice to clear answers across all tabs";
  } else {
    clearBtn.textContent = HAS_TABS ? "Clear tab" : "Clear";
    clearBtn.title = HAS_TABS ? "Clear answers on this tab only" : "Clear answers on this board";
  }
}

function updateStatusHUD() {
  if (HAS_TABS) renderTabBar();
  const hudTc = document.getElementById("hud-tc");
  const hudBc = document.getElementById("hud-bc");
  const nextBtn = document.getElementById("qd-next-btn");
  const copyBtn = document.getElementById("copy-btn");
  const reply = buildReply();

  if (!GRILLING) {
    const hasNotes = Boolean(reply);
    document.body.classList.add("explain-mode");
    document.body.classList.toggle("has-notes", hasNotes);
    hudTc.setAttribute("aria-hidden", "true");
    hudBc.classList.toggle("has-notes", hasNotes);
    hudBc.setAttribute("aria-hidden", String(!hasNotes));
    if (nextBtn) nextBtn.textContent = "Next card \u2192";
    document.getElementById("reply-summary").textContent = (submitState === 2 && sentNotice) ? sentNotice : (reply || "");
    copyBtn.classList.toggle("ready-glow", hasNotes);
    updateCopyAndClearUI(copyBtn, reply);
    return;
  }

  document.body.classList.remove("explain-mode");
  document.body.classList.remove("has-notes");
  hudTc.setAttribute("aria-hidden", "false");
  hudBc.classList.remove("has-notes");
  hudBc.setAttribute("aria-hidden", "false");

  const total = board.nodes.length;
  const doneCount = board.nodes.filter(n => isNodeAnswered(n.id)).length;
  const left = total - doneCount;
  const word = isMindmap && !board.nodes.some(n => n.question) ? "clear" : "done";

  document.getElementById("progress-fill").style.width = total ? Math.round((doneCount / total) * 100) + "%" : "0%";
  const txt = document.getElementById("notif-text");
  const btn = document.getElementById("notif-btn");

  if (left > 0) {
    txt.textContent = doneCount + " of " + total + " " + word;
    btn.textContent = doneCount === 0 ? "Start \u2192" : "Next \u2192";
    btn.classList.remove("all-done");
    if (nextBtn) nextBtn.textContent = isMindmap ? "Next card \u2192" : "Next question \u2192";
    copyBtn.classList.remove("ready-glow");
  } else {
    txt.textContent = "All " + total + " " + word;
    btn.textContent = "Fit view";
    btn.classList.add("all-done");
    if (nextBtn) nextBtn.textContent = "Finish \u2713";
    copyBtn.classList.add("ready-glow");
  }

  document.getElementById("reply-summary").textContent = (submitState === 2 && sentNotice)
    ? sentNotice
    : (reply || (isMindmap ? "Tap Start or click any card to read" : "Tap Start or click any card to answer"));
  updateCopyAndClearUI(copyBtn, reply);
}

function buildReply() {
  const parts = [];
  if (HAS_TABS) {
    pagesState.forEach(p => {
      const pAns = answersByPage.get(p.id) || new Map();
      (p.nodes || []).forEach(n => {
        if (!isAnsFilledForPage(p, pAns.get(n.id))) return;
        parts.push("[" + p.label + "] " + n.id + " (" + n.title + "): " + formatAnsForPage(p, n, pAns.get(n.id)));
      });
    });
    return parts.join(" | ");
  }
  board.nodes.forEach(n => {
    if (!isNodeAnswered(n.id)) return;
    parts.push(n.id + " (" + n.title + "): " + formatNodeAnswer(n, answers.get(n.id)));
  });
  return parts.length ? ("[" + (board.title || board.name) + "] " + parts.join(" | ")) : "";
}

function submitReply() {
  const text = buildReply(), sb = document.getElementById("submit-btn"), sum = document.getElementById("reply-summary");
  if (!IS_HTTP || !sb || !text || submitState === 1 || submitState === 2) return;
  submitState = 1; sb.disabled = true; sb.textContent = "Sending...";
  const ctrl = typeof AbortController === "function" ? new AbortController() : null;
  const tmr = ctrl ? setTimeout(() => ctrl.abort(), 10000) : null;
  const fail = (msg) => {
    if (tmr) clearTimeout(tmr);
    submitState = 3; sb.textContent = "Retry"; sb.disabled = !buildReply();
    if (sum) sum.textContent = msg || "Send failed. Use Copy Reply.";
  };
  const opts = {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ board: INITIAL_BOARD.title || INITIAL_BOARD.name || "", path: location.pathname, answers: text })
  };
  if (ctrl) opts.signal = ctrl.signal;
  fetch("/submit", opts).then(r => r.json().then(d => {
    if (tmr) clearTimeout(tmr);
    if (!r.ok || !d || !d.ok) {
      const e = (d && typeof d.error === "string") ? d.error.trim().slice(0, 120) : "";
      return fail(e ? (e.indexOf("Copy Reply") !== -1 ? e : (e + " Use Copy Reply.")) : "");
    }
    submitState = 2; sb.classList.add("copied"); sb.textContent = "Sent \u2713";
    const m = typeof d.message === "string" ? d.message.trim().slice(0, 120) : "";
    sentNotice = m || ((d.wake === "started" || d.status === "submitted" ? "Sent to agent." : "Saved.") + " You can close this page.");
    if (sum) sum.textContent = sentNotice;
  })).catch(() => fail(""));
}

function copyReply() {
  const text = buildReply();
  if (!text) return;
  const btn = document.getElementById("copy-btn");
  const ok = () => {
    btn.textContent = "Copied \u2713";
    btn.classList.add("copied");
    setTimeout(() => { btn.classList.remove("copied"); updateStatusHUD(); }, 1700);
  };
  if (navigator.clipboard && window.isSecureContext) {
    navigator.clipboard.writeText(text).then(ok).catch(() => fallbackCopy(text, ok));
  } else {
    fallbackCopy(text, ok);
  }
}

function fallbackCopy(text, onOk) {
  let copied = false;
  const ta = document.createElement("textarea");
  ta.value = text;
  ta.setAttribute("readonly", "");
  ta.style.position = "fixed";
  ta.style.left = "-9999px";
  ta.style.top = "0";
  document.body.appendChild(ta);
  ta.focus();
  ta.select();
  ta.setSelectionRange(0, 99999);
  try { copied = document.execCommand("copy"); } catch (_) { copied = false; }
  document.body.removeChild(ta);
  if (copied) {
    onOk();
    return;
  }
  const box = document.getElementById("fallback-copy-box");
  const boxTa = document.getElementById("fallback-copy-ta");
  boxTa.value = text;
  box.classList.add("open");
  boxTa.focus();
  boxTa.select();
}

function closeFallbackBox() {
  document.getElementById("fallback-copy-box").classList.remove("open");
}

function clearAnswers() {
  const tabCount = (board.nodes || []).filter(n => isNodeAnswered(n.id)).length;
  const allCount = countAllAnswered();
  if (allCount === 0) return;

  if (HAS_TABS && tabCount > 0) {
    disarmClearAll();
    answers = new Map();
    answersByPage.set(board.id, answers);
  } else if (!clearAllArmed) {
    clearAllArmed = true;
    clearAllTimer = setTimeout(() => { disarmClearAll(); updateStatusHUD(); }, 4000);
    updateStatusHUD();
    return;
  } else {
    disarmClearAll();
    if (HAS_TABS) {
      answersByPage.forEach((_, pid) => { answersByPage.set(pid, new Map()); });
      answers = new Map();
      answersByPage.set(board.id, answers);
    } else {
      answers.clear();
    }
  }
  renderNodes();
  if (activeNodeId) renderDrawer();
  updateStatusHUD();
}

function resetPositions() {
  if (HAS_TABS) {
    const fresh = JSON.parse(JSON.stringify(INITIAL_BOARD.pages[currentPageIdx]));
    pagesState[currentPageIdx] = fresh;
    board = fresh;
    camByPage.delete(board.id);
  } else {
    board = JSON.parse(JSON.stringify(INITIAL_BOARD));
  }
  renderAll();
  if (activeNodeId) {
    if (board.nodes.some(x => x.id === activeNodeId)) renderDrawer();
    else closeDrawer();
  }
  fitToScreen(true);
}

function renderAll() {
  document.body.classList.toggle("has-tabs", HAS_TABS);
  const count = (board.nodes || []).length;
  const fallbackSub = !GRILLING
    ? (count + " " + (count === 1 ? "part" : "parts") + " to explore")
    : (isMindmap
        ? (count + " " + (count === 1 ? "part" : "parts") + " to explore")
        : (count + " quick " + (count === 1 ? "choice" : "choices")));
  const heading = INITIAL_BOARD.title || INITIAL_BOARD.name || "";
  const sub = board.subtitle || (HAS_TABS ? board.label : "") || INITIAL_BOARD.subtitle || INITIAL_BOARD.tag || fallbackSub;
  document.title = heading;
  document.getElementById("board-title").textContent = heading;
  document.getElementById("board-tag").textContent = sub;
  renderZones();
  renderNodes();
  renderWires();
  updateStatusHUD();
}

function applyInitialQuery() {
  try {
    const params = new URLSearchParams(window.location.search);
    const pageParam = params.get("page");
    if (HAS_TABS && pageParam) {
      const idx = pagesState.findIndex(p => p.id === pageParam);
      if (idx >= 0) switchPage(idx);
    }
    const openParam = params.get("open");
    if (openParam && board.nodes.some(n => n.id === openParam)) {
      openQuestion(openParam);
      panToNode(openParam, true);
    }
  } catch (_) {}
}

try {
  const savedTheme = localStorage.getItem(THEME_KEY);
  if (savedTheme === "dark" || savedTheme === "light") applyThemeChoice(savedTheme);
} catch (_) {}
updateThemeBtn();
window.addEventListener("resize", () => {
  camByPage.clear();
  if (activeNodeId && board.nodes.some(n => n.id === activeNodeId)) panToNode(activeNodeId, true);
  else fitToScreen(false);
});
renderAll();
fitToScreen(false);
applyInitialQuery();
