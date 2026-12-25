// When nobody touches anything: pictures from your own collection, or a dark screen after the sleep timer.
import { h, icon, api, clock, picOf, store, toast } from "./lib.js";

export const WAITS = [[0, "Off"], [3, "3 min"], [5, "5 min"], [10, "10 min"], [30, "30 min"]];
const touch = matchMedia("(pointer: coarse)");
export const wait = () => store.get("saver", touch.matches ? 0 : 5);
let last = Date.now(), here = null, signedIn = () => false, over = 0;
export const saverFor = fn => { signedIn = fn; };
const calm = matchMedia("(prefers-reduced-motion: reduce)");

/** Someone is there. Returns true when that only woke up the screen. */
export function awake() {
  last = Date.now();
  if (!here) return false;
  here.end();
  return true;
}
window.addEventListener("wake", awake);
let x = 0, y = 0;
document.addEventListener("pointermove", e => { if (Math.abs(e.screenX - x) + Math.abs(e.screenY - y) < 6) return; x = e.screenX; y = e.screenY; if (Date.now() > over) awake(); }, { capture: true, passive: true });
for (const n of ["pointerdown", "keydown", "wheel", "touchstart"]) document.addEventListener(n, e => { if (awake()) { over = Date.now() + 400; e.preventDefault(); e.stopImmediatePropagation(); } }, { capture: true, passive: false });
document.addEventListener("click", e => { if (Date.now() < over) { e.preventDefault(); e.stopImmediatePropagation(); } }, true); // the click that belongs to it

setInterval(() => {
  if ([...document.querySelectorAll("video, audio")].some(v => !v.paused && !v.ended)) last = Date.now();
  if (!here && wait() && !document.hidden && Date.now() - last > wait() * 60e3) show(false);
}, 5000);

/** The pictures to show: banners, someone's own, or both, in a new order each time. */
async function pictures() {
  const s = await api("saver").catch(() => ({ source: "films", pics: [] }));
  const own = s.source === "films" ? [] : s.pics.map(id => ({ src: `/api/saver/${id}`, own: true }));
  const films = s.source === "own" && own.length ? [] : (await api("backdrops").catch(() => [])).map(c => ({ src: picOf(c.id, "backdrop", c.pv), name: [c.title, c.year].filter(Boolean).join(" ") }));
  const all = [...own, ...films];
  for (let i = all.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [all[i], all[j]] = [all[j], all[i]]; }
  return all;
}

/** Plays the pictures in `host` until the function it gives back is called. */
export function play(host, { dark = false, every = 14e3 } = {}) {
  const time = h("div", { className: "stime num" }), name = h("div", { className: "sname wide" }), words = h("div", { className: "swords" }, time, name), pics = [h("div", { className: "spic" }), h("div", { className: "spic" })];
  let list = [], at = 0, front = 0, timer, bad = 0, over = false;
  host.classList.add("sshow");
  host.replaceChildren(...pics, words);
  const tell = () => { time.textContent = clock(Date.now() / 1000); };
  const ticks = setInterval(tell, 2000);
  // The words move around, so they don't burn into the screen.
  const move = () => { words.style.left = `${6 + Math.random() * 50}%`; words.style.top = `${dark || !list.length ? 10 + Math.random() * 65 : 66 + Math.random() * 14}%`; };
  function next() {
    if (over) return;
    move();
    if (!list.length) return;
    const c = list[at++ % list.length], img = h("img", { src: c.src, alt: "", className: calm.matches ? "" : at % 2 ? "in" : "out" });
    img.onerror = () => { if (++bad < list.length) next(); }; // removed in the meantime
    img.onload = () => {
      if (over) return;
      bad = 0;
      const p = pics[front = 1 - front], tall = c.own && img.naturalWidth / img.naturalHeight < .75 * host.clientWidth / host.clientHeight; // then most of it would fall off the screen
      if (tall) img.className = "whole";
      p.replaceChildren(...(tall ? [h("img", { src: c.src, alt: "", className: "blur" }), img] : [img]));
      p.classList.add("on"); pics[1 - front].classList.remove("on");
      name.textContent = c.name || "";
    };
  }
  const end = () => { over = true; clearInterval(timer); clearInterval(ticks); };
  tell(); move();
  (dark || !signedIn() ? Promise.resolve([]) : pictures()).then(l => { if (over) return; list = l; next(); timer = setInterval(next, dark ? 60e3 : every); });
  return end;
}

/** `dark`: only a dim clock, for people who fell asleep. */
export function show(dark) {
  if (here) return;
  const box = h("dialog", { className: "saver" + (dark ? " dark" : ""), "aria-label": "Screensaver" });
  (document.fullscreenElement || document.body).append(box);
  box.addEventListener("cancel", e => e.preventDefault());
  box.showModal();
  const stop = play(box, { dark });
  here = { end() { stop(); here = null; box.close(); box.remove(); } };
}

// ---- the part of Settings

/** Makes a photo smaller before it goes over the wifi, the right way up. What the browser can't open goes as it is. */
async function lighter(file) {
  try {
    const b = await createImageBitmap(file), k = Math.min(1, 2560 / Math.max(b.width, b.height));
    if (k === 1 && file.size < 3e6 && file.type === "image/jpeg") return file;
    const c = h("canvas"); c.width = Math.round(b.width * k); c.height = Math.round(b.height * k);
    c.getContext("2d").drawImage(b, 0, 0, c.width, c.height);
    return await new Promise(r => c.toBlob(x => r(x || file), "image/jpeg", .92));
  } catch { return file; }
}

export function saverPanel() {
  const stage = h("div", { className: "saverstage" }), grid = h("div", { className: "saverpics" }), say = h("p", { className: "small quiet", role: "status" }), tabs = h("div", { className: "tabs" });
  const pick = h("select", { "aria-label": "Screensaver", style: { width: "auto" }, onchange: () => store.set("saver", +pick.value) }, WAITS.map(([v, l]) => h("option", { value: v, selected: v === wait() }, v ? `After ${l}` : l)));
  const file = h("input", { type: "file", accept: "image/*", multiple: true, hidden: true, onchange: () => { const f = [...file.files]; file.value = ""; if (f.length) send(f); } });
  let s = { source: "films", pics: [] }, stop = () => {}, busy = false;
  const preview = () => { stop(); stop = play(stage, { every: 5e3 }); };
  const choose = async source => { try { await api("saver", { source }); s.source = source; paint(); preview(); } catch (e) { toast(e.message); } };
  const up = h("button", { type: "button", className: "btn", onclick: () => {
    if (navigator.userActivation && !navigator.userActivation.isActive) return toast("To send pictures from your phone, open MyTV on the phone itself and go to Settings");
    file.click();
  } }, icon("send"), "Upload pictures");
  async function send(files) {
    if (busy) return;
    busy = up.disabled = true;
    let done = 0, why = "";
    for (const f of files) {
      say.className = "small quiet busy"; say.textContent = `Uploading ${done + 1} of ${files.length}`;
      try {
        const r = await fetch("/api/saver", { method: "PUT", body: await lighter(f), headers: { "Content-Type": "application/octet-stream" } }), d = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(typeof d.detail === "string" ? d.detail : "That did not work. Try again.");
        s.pics.unshift(d.id); done++;
      } catch (e) { why = `${f.name}: ${e instanceof TypeError ? "MyTV can't be reached." : e.message}`; }
      paint();
    }
    busy = up.disabled = false;
    say.className = `small ${why ? "warn" : "quiet"}`; say.textContent = why ? `${done} of ${files.length} uploaded. ${why}` : "";
    if (done && s.source === "films") await choose("own"); else if (done) preview();
  }
  function paint() {
    const at = document.activeElement?.dataset?.k;
    tabs.replaceChildren(...[["films", "Film banners"], ["own", "My pictures"], ["both", "Both"]].map(([v, l]) => h("button", { type: "button", "data-k": v, "aria-pressed": String(v === s.source), onclick: () => choose(v) }, l)));
    grid.replaceChildren(...s.pics.map((id, i) => h("figure", null, h("img", { src: `/api/saver/${id}?small=1`, alt: `Picture ${i + 1}`, loading: "lazy" }), h("button", { type: "button", className: "drop", title: "Remove", "aria-label": `Remove picture ${i + 1}`, onclick: async () => {
      try { await api(`saver/${id}`, undefined, "DELETE"); } catch (e) { return toast(e.message); }
      s.pics = s.pics.filter(x => x !== id);
      paint(); preview();
      (grid.querySelectorAll("button")[Math.min(i, s.pics.length - 1)] || up).focus();
    } }, icon("x")))));
    none.hidden = s.pics.length > 0; count.textContent = s.pics.length ? `Your pictures (${s.pics.length})` : "Your pictures";
    if (at) tabs.querySelector(`[data-k="${at}"]`)?.focus();
  }
  const none = h("p", { className: "small quiet" }, "None yet. Upload photos from this device, and they show up on every screen where you sign in."), count = h("b");
  const out = h("section", { className: "panel" }, h("div", { className: "sec" }, h("h2", null, "Screensaver")),
    h("div", { className: "rows" }, h("div", { className: "row" }, h("div", null, h("b", null, "Starts"), h("div", { className: "small quiet" }, "When nobody touches this screen")), pick),
      h("div", { className: "row" }, h("div", null, h("b", null, "Shows"), h("div", { className: "small quiet" }, "Only for you, on every screen where you sign in")), tabs)),
    h("div", { className: "saverlook" }, h("div", { className: "sec" }, h("b", null, "Preview"), h("button", { type: "button", className: "link", onclick: () => show(false) }, "Show it full screen")), stage),
    h("div", { className: "sec" }, count, up), file, say, none, grid);
  const there = new MutationObserver(() => { if (out.isConnected) seen = true; else if (seen) { stop(); there.disconnect(); } });
  let seen = false;
  there.observe(document.getElementById("main"), { childList: true });
  paint();
  api("saver").then(r => { s = r; paint(); preview(); }).catch(() => {});
  return out;
}
