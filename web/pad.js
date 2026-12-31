// The phone as a remote: the page with the buttons.
import { h, icon, api, channelQuery, clock, endless, flag, hms, logo, store, toast, opened, isTv } from "./lib.js";
import "./theme.js";
import { call, join, paired, poll, use, waysIn } from "./pair.js";

const main = document.getElementById("main");
let clicked = false, link = null, S = {}, here = true, ear = null;

// ---- sending: in order, and what is pressed while waiting goes along with the next one

const queue = [];
let busy = false;
async function send(what) {
  if (what.do === "text") { const i = queue.findIndex(w => w.do === "text" && w.id === what.id); if (i >= 0) queue.splice(i, 1); }
  if (queue.length < 20) queue.push(what);
  if (busy) return;
  busy = true;
  while (queue.length && link) {
    const todo = queue.splice(0);
    for (let i = 0; ; i++) {
      try { await call("send", link.key, { todo }); break; } catch (e) {
        if (!e.status && i < 5 && link) { await new Promise(go => setTimeout(go, 400)); continue; } // right after unlocking, the wifi needs a moment
        queue.length = 0;
        if (e.status === 404) ended(); else toast(e.message);
        break;
      }
    }
  }
  busy = false;
}

/** A button of the remote. It works the moment you touch it, and some repeat while you hold them. */
function key(name, look, what, { cls = "", hold = false } = {}) {
  let t;
  const go = () => { navigator.vibrate?.(8); send(what); };
  const up = () => { clearTimeout(t); b.classList.remove("down"); };
  const again = ms => { t = setTimeout(() => { if (queue.length < 2) go(); again(130); }, ms); };
  const b = h("button", { type: "button", className: `pk ${cls}`, "aria-label": name, title: name,
    onpointerdown: e => { if (e.button) return; e.preventDefault(); b.setPointerCapture?.(e.pointerId); b.classList.add("down"); go(); if (hold) again(420); },
    onpointerup: up, onpointercancel: up, onlostpointercapture: up, oncontextmenu: e => e.preventDefault(),
    onclick: e => { if (!e.detail && !e.pointerType) go(); } }, look); // from a screen reader or a keyboard
  return b;
}
const arrow = (dir, pic, name) => key(name, icon(pic), { do: "key", v: `Arrow${dir}` }, { cls: `at-${dir.toLowerCase()}`, hold: true });
const small = (pic, label, what, o) => key(label, [icon(pic), h("span", null, label)], what, { ...o, cls: "word" });
const plain = (pic, label, fn) => h("button", { type: "button", className: "pk word", onclick: () => { navigator.vibrate?.(8); fn(); } }, icon(pic), h("span", null, label)); // for what opens something on the phone
const ten = (pic, name, v) => key(name, [icon(pic), h("span", { className: "ten num" }, "10")], { do: "play", v }, { hold: true });

const dot = h("i"), where = h("b", { className: "clip" }), title = h("div", { className: "wide clip" }), sub = h("div", { className: "small quiet clip" });
const from = h("span", { className: "num" }), to = h("span", { className: "num" });
const bar = h("input", { type: "range", min: 0, max: 1, step: 1, value: 0, "aria-label": "Position" });
let dragging = false;
bar.addEventListener("input", () => { dragging = true; from.textContent = hms(bar.value); fill(); });
bar.addEventListener("change", () => { dragging = false; send({ do: "seek", v: +bar.value }); if (S.play) S.play = { ...S.play, pos: +bar.value, at: Date.now() / 1000 }; });
const fill = () => bar.style.setProperty("--at", `${bar.value / (bar.max || 1) * 100}%`);
const line = h("div", { className: "line" }, from, bar, to);

const box = h("input", { type: "text", autocapitalize: "none", autocomplete: "off", spellcheck: false, enterKeyHint: "done", maxLength: 2000 });
let boxFor = null, later;
let byHand = false, wants = 0; // opened with the Keyboard button, and when the screen was asked for a field to type in
box.addEventListener("input", () => {
  clearTimeout(later);
  if (boxFor === null) { if (box.value && Date.now() - wants > 2500) { wants = Date.now(); send({ do: "type", v: 1 }); } return; }
  const id = boxFor; later = setTimeout(() => send({ do: "text", v: box.value, id }), 120);
});
const type = h("form", { className: "type", hidden: true, onsubmit: e => { e.preventDefault(); clearTimeout(later); byHand = false; if (boxFor !== null) send({ do: "done", v: box.value, id: boxFor }); box.blur(); paint(); } }, h("label", null, h("span", { className: "small quiet" }), box), h("button", { className: "btn main" }, "Done"));

// ---- a list of channels from this phone

let into = null;
const files = h("input", { type: "file", hidden: true, onchange: async () => { // without a kind: phones don't always know what an M3U is
  const f = files.files[0], to = into;
  files.value = "";
  if (!f || !link) return;
  const say = t => { sent.textContent = saidList.textContent = t; };
  for (const b of [give, give2]) b.disabled = true;
  say(`Sending ${f.name}`);
  try {
    if (f.size > 60e6) throw new Error("This file is too big for a list of channels.");
    const r = await call("playlist", link.key, { name: f.name.replace(/\.m3u8?$/i, ""), content: await f.text(), into: to });
    say(""); toast(to && !r.added ? "Nothing new, all channels are already in this list." : `${r.name} added: ${r.added} channel${r.added === 1 ? "" : "s"}`);
    if (!sheet.hidden) openList();
  } catch (e) { say(e.message); }
  for (const b of [give, give2]) b.disabled = false;
} });
const chooseFor = to => { into = to; files.click(); };
const sent = h("p", { className: "small", role: "status" }), saidList = h("p", { className: "small", role: "status" });
const wish = h("span"), give = h("button", { type: "button", className: "btn main", onclick: () => chooseFor(S.file?.into || null) }, "Choose the file");
const sending = h("section", { className: "sendfile", hidden: true }, h("div", null, h("b", null, "Send an M3U file"), h("div", { className: "small quiet" }, wish), sent), give, files);
const give2 = h("button", { type: "button", className: "btn", onclick: () => chooseFor(null) }, icon("plus"), "Add channels");

let wasOn = false;
const keys = h("button", { type: "button", className: "pk word", onpointerdown: () => { wasOn = document.activeElement === box; }, onclick: () => { // a normal click: only then a phone lets a page open its keyboard
  byHand = !wasOn; wasOn = false;
  if (byHand) { paint(); box.focus(); } else { box.blur(); paint(); }
} }, icon("keys"), h("span", null, "Keyboard"));

const playing = key("Play or pause", icon("play"), { do: "play", v: "toggle" }, { cls: "big" });
const back10 = ten("rew", "Back 10 seconds", "back10"), fwd10 = ten("fwd", "Forward 10 seconds", "fwd10"), next = key("Next episode", icon("next"), { do: "play", v: "next" });
const chUp = key("Channel up", [h("span", null, "Ch"), icon("up")], { do: "play", v: "up" }, { cls: "ch" }), chDown = key("Channel down", [h("span", null, "Ch"), icon("down")], { do: "play", v: "down" }, { cls: "ch" });
const mute = key("Sound on or off", icon("sound"), { do: "play", v: "mute" }), softer = key("Softer", icon("minus"), { do: "play", v: "softer" }, { hold: true }), louder = key("Louder", icon("plus"), { do: "play", v: "louder" }, { hold: true });
const chans = plain("list", "Channels", () => openList());
const media = h("div", { className: "media" }, back10, chDown, playing, fwd10, chUp, next, chans), volume = h("div", { className: "volume" }, softer, mute, louder);
const mini = small("mini", "Minimize", { do: "play", v: "mini" }), full = small("full", "Full screen", { do: "play", v: "full" }), low = h("div", { className: "low" }, volume, mini, full);
const pad = h("div", { className: "pad" },
  h("header", null, h("div", { className: "whereto" }, dot, where), h("button", { type: "button", className: "btn", onclick: () => { use.set("watch"); location.replace("./"); } }, "Watch here"), h("button", { type: "button", className: "btn", onclick: () => { call("leave", link.key, {}).catch(() => {}); ended(""); } }, "Disconnect")),
  h("div", { className: "stage" }, h("section", { className: "on" }, title, sub, line), sending, type),
  h("div", { className: "ring" }, arrow("Up", "up", "Up"), arrow("Left", "left", "Left"), arrow("Right", "right", "Right"), arrow("Down", "down", "Down"), key("OK", "OK", { do: "key", v: "Enter" }, { cls: "ok wide" })),
  h("div", { className: "words" }, small("back", "Back", { do: "key", v: "Back" }), small("home", "Home", { do: "go", v: "home" }), small("search", "Search", { do: "go", v: "search" }), plain("live", "Live TV", () => { if (!S.play?.live) send({ do: "go", v: "live" }); openList(); }), keys),
  media, low);

function paint() {
  const p = S.play, t = S.typing;
  pad.classList.toggle("away", !here);
  where.textContent = here ? link.name : `${link.name} is off. Waiting for it`;
  title.textContent = p ? p.title || "Loading" : S.title || "MyTV";
  sub.textContent = p ? p.sub : "";
  line.hidden = !p?.long;
  if (p?.long) { bar.max = p.long; to.textContent = hms(p.long); }
  media.classList.toggle("off", !p); volume.classList.toggle("off", !p);
  for (const b of [...media.children, ...volume.children]) b.disabled = !p;
  chans.hidden = !p?.live; markHere();
  back10.hidden = fwd10.hidden = !!p?.live; chUp.hidden = chDown.hidden = !p?.live; next.hidden = !!p?.live; next.disabled = !p?.next;
  playing.replaceChildren(icon(p && !p.paused ? "pause" : "play"));
  mute.replaceChildren(icon(p?.muted ? "mute" : "sound"));
  mini.disabled = !p || p.mini; full.disabled = !!S.tv && !p?.mini;
  full.replaceChildren(icon(S.full && !p?.mini && !S.tv ? "small" : "full"), h("span", null, p?.mini ? "Make big" : S.full && !S.tv ? "Exit full" : "Full screen"));
  full.classList.toggle("lit", !!S.full && !S.tv);
  full.setAttribute("aria-label", p?.mini ? "Make big" : S.full ? "Leave full screen" : "Full screen");
  if (S.click && !clicked) toast("The browser blocks this until someone clicks or presses a key on that computer. Then it goes full screen by itself.");
  clicked = !!S.click;
  volume.style.setProperty("--vol", p && !p.muted ? p.vol : 0);
  type.hidden = !t?.asked && !byHand; // only after OK on a field or the Keyboard button, not for a field that the highlight passes
  if (type.hidden && document.activeElement === box) box.blur();
  if (sending.hidden !== !S.file) sent.textContent = "";
  sending.hidden = !S.file;
  wish.textContent = S.file ? `The ${S.tv ? "TV" : "screen"} waits for ${S.file.into ? `channels for ${S.file.label}` : S.file.label}.` : "";
  if (t && t.id !== boxFor) {
    const early = wants && box.value; // typed before the screen had a field for it
    boxFor = t.id; wants = 0;
    if (early) send({ do: "text", v: early, id: t.id }); else box.value = t.text;
     box.type = t.secret ? "password" : "text"; box.inputMode = t.numbers ? "numeric" : "text"; box.placeholder = t.live ? "Type here to search" : "Type here";
    type.querySelector("span").textContent = t.label; box.setAttribute("aria-label", t.label);
  } else if (t && document.activeElement !== box && !t.secret) box.value = t.text;
  if (!t) {
    if (boxFor !== null) { boxFor = null; box.value = ""; byHand = false; type.hidden = true; box.blur(); }
    if (!byHand) { box.value = ""; if (document.activeElement === box) box.blur(); }
    else if (!wants) { box.type = "text"; box.inputMode = "text"; box.placeholder = "Type here to search"; type.querySelector("span").textContent = "Search"; box.setAttribute("aria-label", "Search"); }
  }
  tick();
}
function tick() {
  const p = S.play;
  if (!p?.long || dragging) return;
  const now = Math.min(p.long, p.pos + (p.paused || !here ? 0 : Date.now() / 1000 - p.at));
  bar.value = now; from.textContent = hms(now); fill();
}
setInterval(tick, 500);

// ---- the channels, to scroll through on the phone

const pickList = h("select", { "aria-label": "Which channels", onchange: () => { store.set("padlist", pickList.value); load(); } });
const find = h("input", { type: "search", placeholder: "Find a channel", "aria-label": "Find a channel", autocomplete: "off", oninput: () => { clearTimeout(find.t); find.t = setTimeout(load, 250); } });
const rows = h("div", { className: "chrows" }), said = h("p", { className: "quiet", role: "status" }), scroll = h("div", { className: "chscroll" }, rows, said);
const more = h("div", { className: "chmore", hidden: true }, give2, saidList);
const sheet = h("div", { className: "chsheet", hidden: true, role: "dialog", "aria-label": "Channels" },
  h("header", null, h("h1", null, "Channels"), h("button", { type: "button", className: "btn", onclick: () => closeList() }, "Close")), h("div", { className: "chpick" }, pickList, find), more, scroll);
let run = 0, stopMore = null, asked = 0;
const markHere = () => { const on = S.play?.live ? S.play.ch : asked; for (const r of rows.children) { r.classList.toggle("here", +r.dataset.id === on); r.setAttribute("aria-current", String(+r.dataset.id === on)); } };

async function openList() {
  if (!link) return;
  sheet.hidden = false;
  if (!guarded) { guarded = true; history.pushState({ stay: 1 }, ""); } // swiping back closes the list
  said.textContent = "";
  try {
    const l = await call("lists", link.key); more.hidden = !l.can_add;
    const want = store.get("padlist", "");
    pickList.replaceChildren(...[h("option", { value: "" }, `All channels (${l.folders.reduce((n, f) => n + f.count, 0)})`), l.favs > 0 && h("option", { value: "*" }, `Favourites (${l.favs})`),
      l.folders.length > 1 && h("optgroup", { label: "Folders" }, l.folders.map(f => h("option", { value: `f:${f.id}` }, `${f.name} (${f.count})`))),
      l.groups.length > 1 && h("optgroup", { label: "Categories" }, l.groups.map(g => h("option", { value: `g:${g.name}` }, `${g.name} (${g.count})`)))].filter(Boolean));
    pickList.value = want;
    if (pickList.selectedIndex < 0) pickList.value = "";
    await load();
    rows.querySelector(".here")?.scrollIntoView({ block: "center" });
  } catch (e) { rows.replaceChildren(); said.textContent = e.message; }
}
function closeList() { sheet.hidden = true; run++; stopMore?.(); stopMore = null; find.blur(); }

async function load() {
  const mine = ++run;
  let n = 0;
  stopMore?.(); stopMore = null;
  const next = async () => {
    const part = await call(`channels?${channelQuery(pickList.value)}&q=${encodeURIComponent(find.value)}&offset=${n}`, link.key);
    if (mine !== run) return false;
    if (!n) { rows.replaceChildren(); scroll.scrollTop = 0; }
    n += part.length;
    rows.append(...part.map(row)); markHere();
    return part.length === 60;
  };
  let more = false;
  try { more = await next(); } catch (e) { if (mine === run) { rows.replaceChildren(); said.textContent = e.message; } return; }
  if (mine !== run) return;
  said.textContent = n ? "" : find.value ? "No channel with this name." : "No channels here yet.";
  if (more) stopMore = endless(rows, next, scroll);
}
const row = c => h("button", { type: "button", className: "chan", "data-id": c.id, onclick: () => { navigator.vibrate?.(8); asked = c.id; find.blur(); send({ do: "channel", v: c.id, list: pickList.value }); if (!S.play?.live) markHere(); } },
  logo(c), h("span", { className: "txt" }, h("span", { className: "pn clip" }, flag(c.flag), c.name), h("span", { className: "nx clip num" }, c.now ? c.now.title : c.next ? `${clock(c.next.start)} ${c.next.title}` : c.grp)),
  c.now && h("i", { className: "elapsed", style: { width: `${Math.min(100, (Date.now() / 1000 - c.now.start) / (c.now.stop - c.now.start) * 100)}%` } }));

// ---- hearing what the screen shows

async function listen() {
  ear?.abort();
  const me = ear = new AbortController(), mine = link;
  let v = -1, wait = 500;
  while (ear === me && link === mine) {
    try {
      const r = await poll(`look?v=${v}&here=${here}`, mine.key, me.signal, 18e3);
      if (ear !== me) return;
      if (r.v !== v || r.here !== here) {
        v = r.v; here = r.here; S = r.state || {};
        if (S.play) S.play.at = S.play.id === listen.id && S.play.pos === listen.pos && S.play.paused === listen.paused ? listen.at : Date.now() / 1000;
        listen.id = S.play?.id; listen.pos = S.play?.pos; listen.paused = S.play?.paused; listen.at = S.play?.at;
        paint();
      }
      wait = 500;
    } catch (e) {
      if (ear !== me || e.name === "AbortError") return;
      if (e.status === 404) return ended();
      here = false; paint(); where.textContent = "Looking for MyTV";
      await new Promise(go => setTimeout(go, wait));
      wait = Math.min(wait * 2, 4000);
      v = -1;
    }
  }
}
document.addEventListener("visibilitychange", () => { if (!document.hidden && link) listen(); else ear?.abort(); });
window.addEventListener("pageshow", e => { if (e.persisted && link) listen(); });
window.addEventListener("online", () => { if (link) listen(); });

// Swiping back by accident does not leave the remote: that takes a second time.
let guarded = false;
document.addEventListener("pointerdown", () => { if (!guarded && link) { guarded = true; history.pushState({ stay: 1 }, ""); } }, true);
window.addEventListener("popstate", () => { if (!guarded) return; guarded = false; if (!sheet.hidden) return closeList(); if (link) toast("Go back once more to leave. You stay connected."); });

function ended(why = "The connection with the screen has ended.") {
  link = null; queue.length = 0; ear?.abort(); closeList();
  paired.set(null); use.set(null);
  ask(why);
}
function ask(why) {
  main.replaceChildren(h("div", { className: "gate" }, h("div", null, h("h1", null, "Phone as remote"),
    why && h("p", { className: "quiet" }, why), waysIn(begin), h("p", null, h("a", { className: "link", href: "./" }, "Back to MyTV")))));
}
function begin() {
  link = paired.get(); S = {}; here = true; use.set("remote");
  main.replaceChildren(pad, sheet);
  paint(); listen();
}

const code = decodeURIComponent(location.hash.slice(1));
if (code) history.replaceState(null, "", location.pathname);
try { if (code) await join(code); } catch (e) { if (!paired.get()) ask(e.message); else toast(e.message); }
if (opened && !isTv()) { const m = await api("me").catch(() => null); if (m?.user && !m.tv) await api("logout", {}).catch(() => null); } // the list of screens asks to sign in again; the remote itself goes on
if (paired.get()) begin(); else if (!main.firstChild) ask();
window.addEventListener("hashchange", () => location.reload());
