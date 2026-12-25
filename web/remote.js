// This screen, controlled from a phone: the button in the corner, the code, and carrying out what the phone presses.
import { h, icon, toast, ui } from "./lib.js";
import { awake } from "./idle.js";
import { qr } from "./share.js";
import { call, paired, pinForm } from "./pair.js";
import { setPhoned, typing } from "./keys.js";
import { nowPlaying, playerDo } from "./player.js";

const page = Math.random().toString(36).slice(2) + Date.now().toString(36);
const mem = { get key() { try { return sessionStorage.getItem("kk.screen"); } catch { return this.k; } }, set key(v) { this.k = v; try { v ? sessionStorage.setItem("kk.screen", v) : sessionStorage.removeItem("kk.screen"); } catch { /* private mode */ } } };
let phones = [], running = null, box = null, tv = false;
export const setRemoteTv = v => { tv = v; };

const phoneSized = () => matchMedia("(max-width: 800px) and (pointer: coarse)").matches;
export const remoteBtn = h("button", { type: "button", className: "phonebtn", title: "Phone as remote", "aria-label": "Phone as remote", onclick: () => openRemote() }, icon("remote"));
const paintBtn = () => {
  remoteBtn.classList.toggle("on", !!phones.length);
  remoteBtn.title = phones.length ? `Remote: ${phones.map(p => p.name).join(", ")}` : "Phone as remote";
};

// ---- the dialog

export function openRemote() {
  if (phoneSized() && paired.get()) return void (location.href = "remote.html");
  box?.close();
  const body = h("div", { className: "remotebox" }), d = box = ui.dialog("Phone as remote", body);
  d.show2 = (...kids) => body.replaceChildren(...kids.flat().filter(Boolean));
  d.addEventListener("close", () => { clearTimeout(d.again); if (box === d) { box = null; if (mem.key) call("hide", mem.key, {}).catch(() => {}); if (!phones.length) stop(); } });
  if (phoneSized()) asRemote(d); else if (phones.length) connected(d); else showCode(d);
}

function asRemote(d) {
  d.show2(h("p", { className: "quiet" }, "On the TV or computer, choose the remote in the corner. Then scan the code there with your camera, or type its PIN here."),
    pinForm(() => { location.href = "remote.html"; }), h("button", { type: "button", className: "link", onclick: () => showCode(d) }, "Control this screen from another phone"));
  d.querySelector(".pin")?.focus();
}

async function showCode(d) {
  clearTimeout(d.again);
  let r;
  try { r = await call("open", mem.key, { page }); } catch (e) {
    if (box === d) d.show2(h("p", { className: "err" }, e.message), h("button", { type: "button", className: "btn main", onclick: () => showCode(d) }, "Try again"));
    return;
  }
  if (box !== d) return;
  mem.key = r.key;
  start();
  d.again = setTimeout(() => showCode(d), (r.seconds - 5) * 1000);
  d.show2(h("div", { className: "qrbox" }, r.link && qr(r.link), h("div", null,
    h("p", null, r.link ? "Point the camera of your phone at the code." : "Open MyTV on your phone and choose the remote in the corner."),
    h("p", { className: "small quiet" }, r.link ? "Or choose the remote in the corner of MyTV on your phone, and type this PIN:" : "Then type this PIN:"),
    h("p", { className: "bigpin num" }, `${r.pin.slice(0, 3)} ${r.pin.slice(3)}`),
    h("p", { className: "small quiet" }, "The code is for this screen only and works once. Your phone has to be on the same network."),
    r.only_here && h("p", { className: "small warn" }, "MyTV was started for this computer only, so a phone can't get in."))),
    h("button", { type: "button", className: "link", onclick: () => asRemote(d) }, "Use this device as the remote"));
}

function connected(d) {
  const whole = document.fullscreenEnabled && !document.fullscreenElement && !tv && h("button", { type: "button", className: "btn", onclick: () => document.documentElement.requestFullscreen().then(() => d.close(), () => toast("Click this button with the mouse")) }, icon("full"), "Full screen");
  d.show2(h("div", { className: "rows" }, phones.map(p => h("div", { className: "row" }, icon("remote"), h("div", null, h("b", null, p.name), h("div", { className: "small quiet" }, "Controls this screen")),
    h("button", { type: "button", className: "btn", onclick: () => call("drop", mem.key, { id: p.id }).catch(e => toast(e.message)) }, "Disconnect")))),
  h("div", { className: "add" }, h("button", { type: "button", className: "btn main", onclick: () => d.close() }, "Done"), whole, h("button", { type: "button", className: "btn", onclick: () => showCode(d) }, icon("plus"), "Another phone")));
  d.querySelector(".btn.main").focus();
}

// ---- listening to the phones

function stop() { running?.abort(); running = null; phones = []; paintBtn(); setPhoned(false); clearInterval(watch); watch = 0; }
const forget = () => { mem.key = null; stop(); };

async function start() {
  if (running) return;
  const me = running = new AbortController();
  let after = -1, wait = 500;
  while (running === me) {
    try {
      const r = await call(`keys?page=${page}&after=${after}`, mem.key, null, me.signal);
      if (running !== me) return;
      const was = phones.map(p => p.id).join();
      after = r.n; phones = r.phones; wait = 500;
      if (phones.length && !watch) { last = ""; watch = setInterval(tell, 400); }
      if (!phones.length && watch) { clearInterval(watch); watch = 0; }
      if (phones.map(p => p.id).join() !== was) { paintBtn(); last = ""; }
      for (const w of r.todo) try { act(w); } catch (e) { console.error(e); }
      if (r.todo.length) { tell(); setTimeout(tell, 120); }
      if (!phones.length && !box) return stop();
    } catch (e) {
      if (running !== me) return;
      if (e.status === 404 || e.status === 409) { forget(); return box && !box.querySelector(".pinform") && showCode(box); } // MyTV was restarted, or this tab was copied
      await new Promise(go => setTimeout(go, wait));
      wait = Math.min(wait * 2, 5000);
    }
  }
}
/** After loading this page again, the phone still works. */
export const resumeRemote = () => { if (mem.key && !running) start(); };
window.addEventListener("pagehide", () => { if (mem.key && running) { call("bye", mem.key, { page }).catch(() => {}); running.abort(); running = null; clearInterval(watch); watch = 0; } });
window.addEventListener("pageshow", e => { if (e.persisted) resumeRemote(); });

// ---- telling the phones what is on

let watch = 0, last = "", clockAt = null;
function tell() {
  if (!phones.length || !mem.key) return;
  const p = nowPlaying(), t = typing();
  // The phone counts along by itself, so the position only goes out when it jumps.
  if (p && p.long) {
    const now = Date.now() / 1000, guess = clockAt && clockAt.id === p.id ? clockAt.pos + (clockAt.paused ? 0 : now - clockAt.at) : -99;
    if (Math.abs(guess - p.pos) > 1.5 || clockAt.paused !== p.paused) clockAt = { id: p.id, pos: p.pos, at: now, paused: p.paused };
    p.pos = clockAt.pos;
  }
  const s = JSON.stringify({ play: p, typing: t && { id: t.id, label: t.label, secret: t.secret, numbers: t.numbers, live: !!t.live, text: t.secret ? "" : t.get() }, title: document.title.replace(/ \| MyTV$/, "") });
  if (s === last) return;
  last = s;
  call("state", mem.key, { page, state: JSON.parse(s) }).catch(() => { last = ""; });
}

// ---- doing what the phone asks

const PLACES = { home: "#/", search: "#/search", live: "#/live", library: "#/library" };
const isOpen = () => [...document.querySelectorAll("dialog[open]")].at(-1);

function act(w) {
  if (w.do !== "joined" && w.do !== "left" && awake()) return; // it only wakes up the screen
  if (w.do === "joined") { toast(`${w.name} is now a remote for this screen`); if (box) connected(box); return; }
  if (w.do === "left") { toast(`${w.name} is no longer a remote`); if (box?.querySelector(".rows")) phones.length ? connected(box) : box.close(); return; }
  setPhoned(true);
  if (w.do === "play" || w.do === "seek") return playerDo(w.do === "seek" ? "seek" : w.v, w.v);
  if (w.do === "text" || w.do === "done") {
    const t = typing();
    if (t?.id !== w.id) return; // that field is gone by now
    t.set(w.v);
    if (w.do === "done") t.done();
    return;
  }
  if (w.do === "go") {
    document.querySelectorAll("dialog[open]").forEach(d => d.close());
    if (location.hash !== PLACES[w.v]) location.hash = PLACES[w.v]; else window.scrollTo(0, 0);
    return;
  }
  press(w.v === "Back" ? (nowPlaying() && !isOpen() ? "Backspace" : "Escape") : w.v);
}

/** Does what a key does. A key press made by a page only reaches the page itself, so what the browser normally does is here. */
function press(key) {
  const d = isOpen();
  let at = document.activeElement || document.body;
  if (d && !d.contains(at)) at = d;
  if (!at.dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true }))) return;
  if (key === "Escape") return void (d && d.dispatchEvent(new Event("cancel", { cancelable: true })) && d.close());
  if (at.matches("input[type=range]") && key.startsWith("Arrow")) {
    at[key === "ArrowRight" || key === "ArrowUp" ? "stepUp" : "stepDown"]();
    for (const n of ["input", "change"]) at.dispatchEvent(new Event(n, { bubbles: true }));
  } else if (key === "Enter" && at.isConnected) {
    if (at.matches("a, button, summary, input[type=checkbox], input[type=radio], input[type=file], input[type=color]")) at.click();
    else if (at.matches("input")) at.form?.requestSubmit();
  }
}
