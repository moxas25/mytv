// This screen, controlled from a phone: the button in the corner, the code, and carrying out what the phone presses.
import { h, icon, api, channelQuery, store, toast, ui } from "./lib.js";
import { awake } from "./idle.js";
import { qr } from "./share.js";
import { call, poll, waysIn } from "./pair.js";
import { remote, setPhoned, toField, typing } from "./keys.js";
import { grow, nowPlaying, playerDo, zap } from "./player.js";
import { goFull, isFull, leaveFull, setNudge, waitsForClick } from "./full.js";

const page = Math.random().toString(36).slice(2) + Date.now().toString(36);
const mem = { get key() { try { return sessionStorage.getItem("kk.screen"); } catch { return this.k; } }, set key(v) { this.k = v; try { v ? sessionStorage.setItem("kk.screen", v) : sessionStorage.removeItem("kk.screen"); } catch { /* private mode */ } } };
let phones = [], running = null, box = null, tv = false;
export const setRemoteTv = v => { tv = v; };
export const onTvBox = () => tv;

export const phoneSized = () => matchMedia("(pointer: coarse) and (max-width: 800px), (pointer: coarse) and (max-height: 500px)").matches; // upright, or on its side
export const remoteBtn = h("button", { type: "button", className: "phonebtn", title: "Phone as remote", "aria-label": "Phone as remote", onclick: () => openRemote() }, icon("remote"));
const paintBtn = () => {
  remoteBtn.classList.toggle("on", !!phones.length);
  wanted?.paint();
  remoteBtn.title = phones.length ? `Remote: ${phones.map(p => p.name).join(", ")}` : "Phone as remote";
};

// ---- the dialog

export function openRemote() {
  box?.close();
  const body = h("div", { className: "remotebox" }), d = box = ui.dialog("Phone as remote", body);
  d.show2 = (...kids) => body.replaceChildren(...kids.flat().filter(Boolean));
  d.addEventListener("close", () => { clearTimeout(d.again); if (box === d) { box = null; if (mem.key) call("hide", mem.key, {}).catch(() => {}); } });
  if (phones.length) connected(d); else showCode(d);
}

function asRemote(d) {
  d.show2(waysIn(() => { location.href = "remote.html"; }, mem.key), h("button", { type: "button", className: "link", onclick: () => showCode(d) }, "Control this screen from another phone"));
  d.querySelector(".pin")?.focus();
}

async function newCode() {
  if (signing) await Promise.race([signing.catch(() => {}), new Promise(go => setTimeout(go, 800))]);
  const r = await call("open", mem.key, { page });
  mem.key = r.key;
  if (!phoneSized() && !store.get("screenkey", null)) store.set("screenkey", r.key);
  start();
  return r;
}

/** A phone lost this screen and asks for a code: a minute in the corner, on top of everything and without stopping the film. */
let chip = null;
async function showChip(who) {
  if (box && !box.querySelector(".bigpin, .pinform")) return showCode(box);
  if (chip || box) return;
  awake();
  const mine = chip = h("div", { className: "codechip", popover: "manual", role: "status" });
  let r;
  try { r = await newCode(); } catch { chip = null; return; }
  if (chip !== mine) return;
  mine.append(...[r.link && qr(r.link), h("div", null, h("b", null, who ? `${who} wants to be the remote` : "Connect your phone"), h("p", { className: "bigpin num" }, `${r.pin.slice(0, 3)} ${r.pin.slice(3)}`), h("div", { className: "small quiet" }, "Scan the code, or type the PIN"))].filter(Boolean));
  (document.fullscreenElement || document.body).append(mine);
  mine.showPopover?.();
  setTimeout(() => { if (chip === mine) { hideChip(); call("hide", mem.key, {}).catch(() => {}); } }, 60e3);
}
function hideChip() { chip?.remove(); chip = null; }

async function showCode(d) {
  clearTimeout(d.again);
  let r;
  try { r = await newCode(); } catch (e) {
    if (box === d) d.show2(h("p", { className: "err" }, e.message), h("button", { type: "button", className: "btn main", onclick: () => showCode(d) }, "Try again"));
    return;
  }
  if (box !== d) return;
  d.again = setTimeout(() => showCode(d), (r.seconds - 5) * 1000);
  d.show2(h("div", { className: "qrbox" }, r.link && qr(r.link), h("div", null,
    h("p", null, r.link ? "Point the camera of your phone at the code." : "Open MyTV on your phone and choose Use as remote."),
    h("p", { className: "small quiet" }, r.link ? "Or open MyTV on your phone, choose Use as remote and type this PIN:" : "Then type this PIN:"),
    h("p", { className: "bigpin num" }, `${r.pin.slice(0, 3)} ${r.pin.slice(3)}`),
    h("p", { className: "small quiet" }, "The code is for this screen only and works once. After that your phone stays connected until you disconnect it."),
    r.only_here && h("p", { className: "small warn" }, "MyTV was started for this computer only, so a phone can't get in."))),
    h("button", { type: "button", className: "link", onclick: () => asRemote(d) }, "Use this device as the remote"));
}

function connected(d) {
  const whole = document.fullscreenEnabled && !document.fullscreenElement && !tv && h("button", { type: "button", className: "btn", onclick: () => document.documentElement.requestFullscreen().then(() => d.close(), () => toast("Click this button with the mouse")) }, icon("full"), "Full screen");
  d.show2(h("div", { className: "rows" }, phones.map(p => h("div", { className: "row" }, icon("remote"), h("div", null, h("b", null, p.name), h("div", { className: "small quiet" }, p.here ? "Controls this screen" : "Away now. It connects again by itself")),
    h("button", { type: "button", className: "btn", onclick: () => call("drop", mem.key, { id: p.id }).catch(e => toast(e.message)) }, "Disconnect")))),
  h("div", { className: "add" }, h("button", { type: "button", className: "btn main", onclick: () => d.close() }, "Done"), whole, h("button", { type: "button", className: "btn", onclick: () => showCode(d) }, icon("plus"), "Another phone")));
  d.querySelector(".btn.main").focus();
}

// ---- listening to the phones

function stop() { running?.abort(); running = null; phones = []; paintBtn(); setPhoned(false); clearInterval(watch); watch = 0; }

let signing = null;
/** Tells MyTV that this screen is open. With the key of last time, the phones it had go on working, also after a restart. */
function register(fresh) {
  return signing ||= (async () => {
    let key = fresh ? null : mem.key || (phoneSized() ? null : store.get("screenkey", null)), other = !!fresh;
    for (let i = 0; ; i++) {
      const r = await call("hello", key, { page });
      if (!r.busy) {
        if (running) return;
        mem.key = r.key;
        if (!phoneSized() && !other) store.set("screenkey", r.key);
        return void start();
      }
      // Another tab is this screen. That may be the tab of before a crash, which MyTV only notices after a while.
      if (i >= 8) { key = null; other = true; } else await new Promise(go => setTimeout(go, 3000));
      if (running) return;
    }
  })().finally(() => { signing = null; });
}
const shownAgain = () => new Promise(go => { const f = () => { if (!document.hidden || box) { document.removeEventListener("visibilitychange", f); go(); } }; document.addEventListener("visibilitychange", f); f(); });

async function start() {
  if (running) return;
  const me = running = new AbortController();
  let after = -1, wait = 500;
  while (running === me) {
    try {
      if (!phones.length && after >= 0) await shownAgain(); // a tab in the background that nobody controls can rest
      const r = await poll(`keys?page=${page}&after=${after}`, mem.key, me.signal, 32e3, { "X-Remote-Title": encodeURIComponent((nowPlaying()?.title || document.title.replace(/ \| MyTV$/, "")).slice(0, 80)) });
      if (running !== me) return;
      const was = phones.map(p => p.id).join();
      after = r.n; phones = r.phones; wait = 500;
      if (r.blank) last = "";
      if (phones.length && !watch) { last = ""; watch = setInterval(tell, 400); }
      if (!phones.length && watch) { clearInterval(watch); watch = 0; }
      if (phones.map(p => p.id).join() !== was) { paintBtn(); last = ""; }
      for (const w of r.todo) try { act(w); } catch (e) { console.error(e); }
      if (r.todo.length) { tell(); setTimeout(tell, 120); }
    } catch (e) {
      if (running !== me || e.name === "AbortError") return;
      if (e.status === 404 || e.status === 409) { // MyTV does not know this screen any more, or another tab took over
        if (e.status === 404 && store.get("screenkey", null) === mem.key) store.set("screenkey", null);
        mem.key = null; stop();
        await new Promise(go => setTimeout(go, 1000));
        await register(e.status === 409).catch(() => {});
        return box && box.querySelector(".bigpin") && showCode(box);
      }
      await new Promise(go => setTimeout(go, wait));
      wait = Math.min(wait * 2, 5000);
    }
  }
}
/** Every page change passes here. `may`: someone is signed in, or this is the TV itself. */
export const resumeRemote = may => { paintBtn(); if (!running && !signing && (mem.key || (may && !phoneSized()) || (!phoneSized() && store.get("screenkey", null)))) register().catch(() => {}); };
window.addEventListener("pagehide", () => { if (mem.key && running) { call("bye", mem.key, { page }).catch(() => {}); running.abort(); running = null; clearInterval(watch); watch = 0; } });
window.addEventListener("pageshow", e => { if (e.persisted) resumeRemote(); });

setNudge(async key => !!mem.key && phones.length > 0 && (await call("nudge", mem.key, { key })).ok);
window.addEventListener("fullchange", () => tell());

// ---- a file from the phone

let wanted = null; // the dialog that waits for one
/** The line in a dialog that says how to send a file from the phone. While the dialog is open, the phone has a button for it. */
export function fromPhone(d, what, done) {
  const line = h("div", { className: "sendline" });
  if (phoneSized()) return line;
  const mine = { what, done, paint() {
    if (!d.open) { if (wanted === mine) { wanted = null; tell(); } return; }
    const who = phones.find(p => p.here) || phones[0];
    line.hidden = !who && !remote();
    line.replaceChildren(icon("remote"), h("p", null, who ? `Or send the file from ${who.name}. The remote on that phone has a button for it now.` : "Or send the file from your phone."), ...(who ? [] : [h("button", { type: "button", className: "btn", onclick: () => openRemote() }, "Connect a phone")]));
  } };
  wanted = mine;
  d.addEventListener("close", () => queueMicrotask(mine.paint));
  mine.paint(); tell();
  return line;
}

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
  const s = JSON.stringify({ play: p, typing: t && { id: t.id, label: t.label, secret: t.secret, numbers: t.numbers, live: !!t.live, asked: !!t.asked, text: t.secret ? "" : t.get() }, file: wanted?.what, full: isFull(), tv, click: waitsForClick(), title: document.title.replace(/ \| MyTV$/, "") });
  if (s === last) return;
  last = s;
  call("state", mem.key, { page, state: JSON.parse(s) }).catch(() => { last = ""; });
}

// ---- doing what the phone asks

const PLACES = { home: "#/", search: "#/search", live: "#/live", library: "#/library" };
const isOpen = () => [...document.querySelectorAll("dialog[open]")].at(-1);

function act(w) {
  if (w.do === "code") return void showChip(w.name);
  if (w.do === "added") {
    awake();
    if (wanted && wanted.what.into === w.into) return void wanted.done(w.result);
    toast(`${w.from} added ${w.result.name}: ${w.result.added} channels`);
    return void window.dispatchEvent(new Event("listadded"));
  }
  if (w.do !== "joined" && w.do !== "left" && awake() && w.do !== "type") return; // it only wakes up the screen
  if (w.do === "joined") { hideChip(); toast(`${w.name} is now a remote for this screen`); if (box) wanted ? box.close() : connected(box); return; }
  if (w.do === "left") { toast(`${w.name} is no longer a remote`); if (box?.querySelector(".rows")) phones.length ? connected(box) : showCode(box); return; }
  setPhoned(true);
  if (w.v === "full") {
    if (!nowPlaying()?.mini) return void (isFull() ? leaveFull() : goFull());
    grow();
    return void goFull();
  }
  if (w.do === "play" || w.do === "seek") return playerDo(w.do === "seek" ? "seek" : w.v, w.v);
  if (w.do === "channel") {
    const p = nowPlaying();
    document.querySelectorAll("dialog[open]").forEach(d => d.close());
    // so that channel up and down go on in the list that was open on the phone
    api(`live/channels?limit=200&${channelQuery(w.list)}`).then(l => { if (l.some(c => c.id === w.v)) zap.list = l; }).catch(() => {});
    if (p?.live && p.ch === w.v) return void (p.mini && grow());
    if (p && !p.mini) location.replace(`#/channel/${w.v}`); else location.hash = `#/channel/${w.v}`;
    return;
  }
  if (w.do === "text" || w.do === "done") {
    const t = typing();
    if (t?.id !== w.id) return; // that field is gone by now
    t.set(w.v);
    if (w.do === "done") t.done();
    return;
  }
  if (w.do === "type" && toField()) return;
  if (w.do === "go" || w.do === "type") {
    const to = PLACES[w.do === "go" ? w.v : "search"]; // nothing to type in here: then it is a search
    document.querySelectorAll("dialog[open]").forEach(d => d.close());
    if (location.hash !== to) location.hash = to; else window.scrollTo(0, 0);
    return;
  }
  press(w.v === "Back" ? (nowPlaying() && !nowPlaying().mini && !isOpen() ? "Backspace" : "Escape") : w.v);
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
