// Small helpers shared by the pages and the player.

/** Builds an element. Text always goes in as text, so names from a playlist can't add markup. */
export function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "style" && typeof v === "object") for (const [n, x] of Object.entries(v)) el.style.setProperty(n, x);
    else if (k in el && !["list", "form", "href", "width", "height"].includes(k)) el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...kids.flat(3).filter(k => k != null && k !== false));
  return el;
}

const PATHS = {
  home: '<path d="M3 11 12 4l9 7v9h-6v-6H9v6H3z"/>',
  film: '<rect x="3" y="4" width="18" height="16" rx="1.5"/><path d="M8 4v16M16 4v16M3 9h5M3 15h5M16 9h5M16 15h5"/>',
  shows: '<rect x="3" y="8" width="18" height="12" rx="1.5"/><path d="M6 5h12M8.5 2h7"/>',
  live: '<rect x="3" y="7" width="18" height="13" rx="1.5"/><path d="m8 2 4 5 4-5"/>',
  search: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m15.5 15.5 5 5"/>',
  gear: '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
  star: '<path d="m12 3.5 2.6 5.4 5.9.8-4.300 4.100 1 5.900L12 16.900 6.800 19.700l1-5.900L3.500 9.700l5.900-.8z"/>',
  play: '<path class="f" d="M7 4.500v15l12-7.500z"/>',
  pause: '<path class="f" d="M7 5h3v14H7zM14 5h3v14h-3z"/>',
  back: '<path d="M19 12H5M11 5l-7 7 7 7"/>',
  rew: '<path d="M4.500 9A8.500 8.500 0 1 1 3.500 13"/><path d="M4 4v5h5"/>',
  fwd: '<path d="M19.500 9A8.500 8.500 0 1 0 20.500 13"/><path d="M20 4v5h-5"/>',
  next: '<path class="f" d="M5 5v14l10-7z"/><path d="M18.500 5v14"/>',
  up: '<path d="m6 15 6-6 6 6"/>', down: '<path d="m6 9 6 6 6-6"/>',
  list: '<path d="M8 6h12M8 12h12M8 18h12M4 6h.010M4 12h.010M4 18h.010"/>',
  sound: '<path class="f" d="M4 9.500v5h3.500L12 18.500v-13L7.500 9.500z"/><path d="M15.500 9a4.500 4.500 0 0 1 0 6M18 6.500a8 8 0 0 1 0 11"/>',
  mute: '<path class="f" d="M4 9.500v5h3.500L12 18.500v-13L7.500 9.500z"/><path d="m16 9.500 5 5M21 9.500l-5 5"/>',
  full: '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
  mini: '<rect x="3" y="5" width="18" height="14" rx="1.500"/><rect x="12" y="12" width="6.500" height="4.500" rx=".500" style="fill:currentColor"/>',
  small: '<path d="M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5"/>',
  subs: '<rect x="3" y="5" width="18" height="14" rx="1.500"/><path d="M7 14.500h4M14 14.500h3M7 11h2"/>',
  check: '<path d="m5 12.500 5 5 9-11"/>', x: '<path d="M6 6l12 12M18 6 6 18"/>', bell: '<path d="M6 17V11a6 6 0 0 1 12 0v6l1.500 2h-15z"/><path d="M10 21.500h4"/>', moon: '<path d="M19.500 14.500A8.500 8.500 0 0 1 9.500 4.500a8.500 8.500 0 1 0 10 10z"/>', mark: '<path d="M6 4h12v16.500l-6-4.500-6 4.500z"/>', stack: '<rect x="4" y="9" width="16" height="11" rx="1.500"/><path d="M6.500 6h11M9 3h6"/>', dots: '<path d="M5 12h.010M12 12h.010M19 12h.010" style="stroke-width:3.500"/>', minus: '<path d="M5 12h14"/>', plus: '<path d="M12 5v14M5 12h14"/>',
  edit: '<path d="M4 20l1-4.500L16 4.500 19.500 8 8.500 19z"/>', space: '<path d="M4 10v5h16v-5"/>', del: '<path d="M8 5h12v14H8l-6-7z"/><path d="m11 9.500 5 5M16 9.500l-5 5"/>', left: '<path d="m14.500 5-7 7 7 7"/>', right: '<path d="m9.500 5 7 7-7 7"/>', info: '<circle cx="12" cy="12" r="8.500"/><path d="M12 11v5M12 7.800h.010"/>',
  screen: '<rect x="2.500" y="4" width="14" height="10.500" rx="1.500"/><path d="M6 18.500h5.500"/><rect x="15" y="9" width="6.500" height="11" rx="1.300" style="fill: var(--pillbg, var(--night))"/>',
  caps: '<path d="M12 4 4.500 12H8.500v7h7v-7h4z"/>',
  rec: '<circle class="f" cx="12" cy="12" r="6.500"/>', flag: '<path d="M6 21V4M6 5h12l-2.500 4L18 13H6"/>', move: '<path d="M3 6h6l2 2.500h10V19H3z"/><path d="M9 13.700h6M12.500 11l2.700 2.700-2.700 2.700"/>', stop: '<rect class="f" x="6.500" y="6.500" width="11" height="11"/>', clock: '<circle cx="12" cy="12" r="8.500"/><path d="M12 7.500V12l3 2"/>',
  remote: '<rect x="7" y="2.500" width="10" height="19" rx="2.500"/><circle cx="12" cy="8.500" r="2.300"/><path d="M10.500 15h.010M13.500 15h.010M10.500 18h.010M13.500 18h.010"/>',
  keys: '<rect x="2.500" y="5.500" width="19" height="13" rx="2"/><path d="M6.500 9.500h.010M10 9.500h.010M14 9.500h.010M17.500 9.500h.010M6.500 12.500h.010M10 12.500h.010M14 12.500h.010M17.500 12.500h.010M8.500 15.500h7"/>',
  power: '<path d="M12 3v9"/><path d="M6.500 6.500a8 8 0 1 0 11 0"/>', lock: '<rect x="5" y="11" width="14" height="9" rx="1.500"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
  wifi: '<path d="M2.500 9.500a14 14 0 0 1 19 0M6 13a9 9 0 0 1 12 0M9.300 16.300a4 4 0 0 1 5.400 0"/><path d="M12 19.500h.010"/>',
  send: '<path d="M12 15V4M7.500 8.500 12 4l4.500 4.500"/><path d="M4 14v6h16v-6"/>', photo: '<rect x="3" y="4" width="18" height="16" rx="1.500"/><circle cx="8.500" cy="9.500" r="1.500"/><path d="m4 18 5.500-5 3.500 3 3-2.500 4.500 4"/>',
  prev: '<path d="m15 5-7 7 7 7"/>', nextone: '<path d="m9 5 7 7-7 7"/>',
  usb: '<rect x="6" y="9" width="12" height="12" rx="1.500"/><path d="M9 9V3h6v6M11 6h.010M13 6h.010"/>', nas: '<rect x="3" y="4" width="18" height="7" rx="1"/><rect x="3" y="13" width="18" height="7" rx="1"/><path d="M7 7.500h.010M7 16.500h.010M11 7.500h6M11 16.500h6"/>',
  folder: '<path d="M3 6h6l2 2.500h10V19H3z"/>', pen: '<path d="M4 20h4L19.500 8.500l-4-4L4 16z"/>',
};
export function icon(name, cls = "") {
  const t = document.createElement("template");
  t.innerHTML = `<svg class="i ${cls}" viewBox="0 0 24 24" aria-hidden="true">${PATHS[name]}</svg>`;
  return t.content.firstChild;
}

export class ApiError extends Error { constructor(m, status) { super(m); this.status = status; } }
export async function api(path, body, method) {
  let r;
  try {
    r = await fetch("/api/" + path, {
      method: method || (body === undefined ? "GET" : "POST"),
      headers: body === undefined ? {} : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch { throw new ApiError("Can't reach the MyTV server. Is it still running?", 0); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) {
    if (r.status === 401 && path !== "login") window.dispatchEvent(new Event("signed-out"));
    throw new ApiError(typeof data.detail === "string" ? data.detail : "That did not work. Try again.", r.status);
  }
  return data;
}

let toastTimer;
export function toast(text) {
  const t = document.getElementById("toast");
  (document.fullscreenElement && document.fullscreenElement !== document.documentElement ? document.fullscreenElement : document.body).append(t);
  t.textContent = text;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.textContent = ""), 4000);
}

export const clock = s => new Date(s * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
export function hms(s) {
  s = Math.max(0, Math.floor(s || 0));
  const m = String(Math.floor(s / 60) % 60), x = String(s % 60).padStart(2, "0");
  return s >= 3600 ? `${Math.floor(s / 3600)}:${m.padStart(2, "0")}:${x}` : `${m}:${x}`;
}
export function length(s) {
  const m = Math.round((s || 0) / 60);
  return m >= 60 ? `${Math.floor(m / 60)} h ${m % 60} min` : m ? `${m} min` : `${Math.round(s || 0)} s`;
}
export const store = {
  get(k, d) { try { return JSON.parse(localStorage.getItem("kk." + k)) ?? d; } catch { return d; } },
  set(k, v) { try { localStorage.setItem("kk." + k, JSON.stringify(v)); } catch { /* private mode */ } },
};

// ---- signing in again
// The TV box stays signed in, and so does a screen that someone marked as a TV. On every other device, opening MyTV asks for the password: typing the address, a bookmark, a new tab,
// or coming back after half an hour. Reloading, and going from one page of MyTV to another, is not opening it.
const AWAY = 30 * 60e3;
const mark = () => { try { return !!sessionStorage.getItem("kk.in"); } catch { return false; } };
const wasAway = () => Date.now() - store.get("here", 0) > AWAY;
export function stillHere() { store.set("here", Date.now()); try { sessionStorage.setItem("kk.in", "1"); } catch { /* private mode */ } }
export const awayTooLong = () => mark() && wasAway();
export const isTv = () => store.get("stay", false);
export const opened = (() => {
  const inside = document.referrer.startsWith(location.origin + "/"), how = performance.getEntriesByType("navigation")[0]?.type;
  return mark() && wasAway() || !inside && (how === "navigate" || !mark());
})();

/** One of a few big choices: a picture, what it is and what it does. `to` is a page or a function. */
export const choice = (pic, name, text, to) => h(typeof to === "string" ? "a" : "button", { className: "choice", ...(typeof to === "string" ? { href: to } : { type: "button", onclick: to }) }, icon(pic), h("span", null, h("b", null, name), h("span", { className: "small" }, text)));

export function logo(c) {
  const box = h("span", { className: "logo" });
  const short = () => {
    const words = c.name.replace(/^[A-Z]{2,3}\s*[:|-]\s*/, "").match(/[\p{L}\p{N}+]+/gu) || ["TV"];
    box.classList.add("made");
    box.replaceChildren(words[0].length <= 5 ? words[0] : words.slice(0, 3).map(w => w[0].toUpperCase()).join(""));
  };
  if (/^https?:\/\//i.test(c.logo || "")) box.append(h("img", { src: c.logo, alt: "", loading: "lazy", referrerPolicy: "no-referrer", onerror: short }));
  else short();
  return box;
}

/** The address of a picture. It changes with the picture, so a browser never shows an old one. */
export const picOf = (id, which, v, more = "") => `/api/items/${id}/image/${which}?v=${v || 0}${more}`;

/** Things that app.js makes and other parts use: dialog, form, confirmBox. */
export const ui = {};

export const flag = code => code ? h("img", { className: "flag", src: `/flags/${code}.svg`, alt: code.length === 2 ? code.toUpperCase() : "", loading: "lazy" }) : null;

/** What is recorded now or later. Pages load it once and look things up in it. */
export const marks = {
  list: [], series: [],
  async load() { [this.list, this.series] = await Promise.all([api("recordings/marks").catch(() => []), api("series").catch(() => [])]); return this; },
  show(channel, title) { return this.series.find(s => s.channel_id === channel && s.title.toLowerCase() === (title || "").trim().toLowerCase()); },
  of(channel, p) { return this.list.find(m => m.channel_id === channel && Math.abs(m.start - p.start) < 60); },
  busy(channel) { return this.list.find(m => m.channel_id === channel && (m.status === "busy" || (m.status === "planned" && m.start <= Date.now() / 1000))); },
};

export function star(on, change, name) {
  const b = h("button", { className: "star", type: "button", title: "Favourite", "aria-pressed": String(!!on), "aria-label": `Favourite: ${name}` }, icon("star"));
  b.addEventListener("click", async e => {
    e.preventDefault(); e.stopPropagation();
    const now = b.getAttribute("aria-pressed") !== "true";
    b.setAttribute("aria-pressed", String(now));
    try { await change(now); } catch (err) { b.setAttribute("aria-pressed", String(!now)); toast(err.message); }
  });
  return b;
}

/** Loads more rows when the end of the list comes into view. */
export function endless(el, more, root = null) {
  const mark = h("div", { style: { height: "1px" } });
  el.after(mark);
  let busy = false, done = false;
  const io = new IntersectionObserver(async es => {
    if (!es.some(e => e.isIntersecting) || busy || done) return;
    busy = true;
    try { done = !(await more()); } catch (e) { done = true; toast(e.message); }
    busy = false;
    if (done) io.disconnect(); else { io.unobserve(mark); io.observe(mark); }
  }, { root, rootMargin: "600px" });
  io.observe(mark);
  return () => { io.disconnect(); mark.remove(); };
}

/** One channel with what is on now. `open` is called instead of following the link when given. */
/** Which channels: "" is all, "*" the favourites, "f:3" a folder and "g:News" a category. */
export const channelQuery = v => v === "*" ? "fav=true" : v.startsWith("f:") ? `folder=${+v.slice(2)}` : v.startsWith("g:") ? `group=${encodeURIComponent(v.slice(2))}` : "";

export function channelRow(c, { here, open } = {}) {
  const now = Date.now() / 1000;
  const done = c.now ? Math.min(100, (now - c.now.start) / (c.now.stop - c.now.start) * 100) : 0;
  const rec = marks.busy(c.id) && h("i", { className: "recdot", title: "Being recorded" });
  return h("div", { className: "chan" + (here ? " here" : "") },
    h("a", { className: "cover", href: `#/channel/${c.id}`, "aria-label": `Watch ${c.name}`, onclick: open && (e => { e.preventDefault(); open(c); }) }),
    logo(c),
    h("div", { className: "txt" },
      c.now ? [h("div", { className: "cn clip" }, rec, flag(c.flag), c.name), h("div", { className: "pn clip" }, c.now.title),
        h("div", { className: "nx clip num" }, c.next ? `${clock(c.next.start)} ${c.next.title}` : `until ${clock(c.now.stop)}`)]
        : [h("div", { className: "pn clip" }, rec, flag(c.flag), c.name), h("div", { className: "nx clip num" }, c.next ? `${clock(c.next.start)} ${c.next.title}` : c.grp)]),
    star(c.fav, on => api(`live/channels/${c.id}/fav`, { on }), c.name),
    c.now && h("i", { className: "elapsed", style: { width: done + "%" } }));
}
