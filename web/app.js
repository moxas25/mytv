// Pages and navigation.
import { h, icon, api, toast, clock, length, store, logo, star, channelRow, endless, flag, marks, ui, picOf, opened, stillHere, awayTooLong, isTv, choice } from "./lib.js";
import { setFullTv } from "./full.js";
import { saverFor, saverPanel } from "./idle.js";
import { addTo, collectionCard, collectionPage, newCollection } from "./lists.js";
import { findDialog, lookDialog, subsPanel } from "./subs.js";
import { forget, loadReminders, remind, reminderOf, reminding } from "./remind.js";
import { recordProgramme, recordShow, stopShow, cancelRecording, recordingsPage } from "./record.js";
import { editTitle } from "./edit.js";
import { ago, historyPage } from "./history.js";
import { foldersPage } from "./folders.js";
import { storagePanel } from "./storage.js";
import { openItem, openChannel, closePlayer, grow, isMini, nowPlaying, zap } from "./player.js";
import { editing, keyboard, remote, setRemote, setTv } from "./keys.js";
import { banner, shelfRow } from "./banner.js";
import { applyLayout, layout, onLayout, otherRow, tvHome, tvMode } from "./tvmode.js";
import { applyTheme, themePanel } from "./theme.js";
import { addressPanel, pill, showAddress as drawAddress } from "./address.js";
import { face, pickFace, whoPage } from "./who.js";
import { paired, use } from "./pair.js";
import { editList } from "./sources.js";
import { LIST_TYPES, listName, pickOnServer, sources } from "./pick.js";
import { openRemote, phoneSized, remoteBtn, resumeRemote, setRemoteTv } from "./remote.js";
import { tvScreen, powerMenu, wifiMenu, boxSettings } from "./box.js";
import { sharePage, openShared, closeViewer } from "./share.js";

const main = document.getElementById("main"), nav = document.getElementById("nav");
let me = null, screen = {}, avatars = [], page = 0, visits = 0;
window.cameFromApp = () => visits > 1;

const NAV = [["", "home", "Home"], ["library", "film", "Films & shows"], ["live", "live", "Live TV"], ["share", "send", "Share"], ["search", "search", "Search"], ["settings", "gear", "Settings"]];
nav.append(h("div", { className: "brand wide" }, h("img", { src: "icon.svg", alt: "", width: 40, height: 40 }), h("span", null, "MyTV")), ...NAV.map(([to, ic, label]) =>
  h("a", { className: `to at-${to || "home"}`, href: `#/${to}`, title: label }, icon(ic), h("span", null, label))));
const powerBtn = h("button", { className: "to at-power", title: "Turn off", type: "button", hidden: true, onclick: () => powerMenu(dialog) }, icon("power"), h("span", null, "Turn off"));
nav.append(powerBtn);
const meBtn = h("button", { className: "to at-me", type: "button", title: "You", onclick: () => meMenu() });
nav.append(meBtn);
/** The address of this MyTV, in the top corner of every page. */
const time = h("b", { className: "clock" });
main.before(h("div", { id: "address", className: "num" }, pill, remoteBtn, time));
const tellTime = () => { time.textContent = clock(Date.now() / 1000); };
tellTime();
setInterval(tellTime, 5000);
document.addEventListener("scroll", () => document.documentElement.classList.toggle("down", scrollY > 40), { passive: true });
const showAddress = () => { remoteBtn.tabIndex = remote() ? -1 : 0; return drawAddress(me || tv); }; // with arrow keys, it is in the menu under your name
setInterval(() => document.hidden || showAddress(), 30000); // it changes with another wifi network

saverFor(() => !!me);
let tv = false, box = false; // is this the TV box's own screen, and may this screen control the box

// ---- routes

// Going back shows the page where you left it, with the same film selected.
const spots = new Map();
let shownAt = location.hash, step = 0;
window.addEventListener("hashchange", () => {
  const at = document.activeElement;
  if (main.contains(at) || scrollY) spots.set(shownAt, { y: scrollY, href: main.contains(at) ? at.getAttribute("href") : null, n: main.contains(at) ? [...main.querySelectorAll(`[href="${CSS.escape(at.getAttribute("href") || "-")}"]`)].indexOf(at) : 0 });
  shownAt = location.hash;
});

async function route() {
  const now = window.navigation?.currentEntry?.index ?? step + 1, back = now < step;
  step = now;
  const [path, query] = location.hash.slice(2).split("?");
  const [name, id] = path.split("/");
  const q = new URLSearchParams(query || "");
  visits++;
  if (!me) return;
  closeViewer();
  if (["shared", "watch", "channel"].includes(name)) stopPolling();
  if (name === "shared") { closePlayer(); return openShared(id); }
  if (name === "watch") return openItem(id, q.has("t") ? +q.get("t") : undefined);
  if (name === "channel") return openChannel(id);
  if (!isMini()) closePlayer();
  const mine = ++page;
  stopPolling();
  const pages = { "": home, library, movies: () => library("movie"), shows: () => library("show"), item: () => title(id), collection: () => collectionPage(id, { card, again: route }), live, guide, folders, categories, recordings, history: () => historyPage(art), share, search: () => search(q.get("q") || "", q.get("in") || ""), settings };
  for (const a of nav.querySelectorAll("a.to")) {
    const to = a.getAttribute("href").slice(2);
    a.toggleAttribute("aria-current", to === name || (to === "library" && ["movies", "shows", "item", "collection"].includes(name)) || (to === "live" && ["guide", "folders", "categories", "recordings"].includes(name)));
  }
  let out;
  applyLayout();
  document.documentElement.classList.toggle("remote", remote());
  try { out = await (pages[name] || home)(); } catch (e) {
    if (e.status === 401) return;
    if (e.status === 0) setTimeout(() => mine === page && route(), 3000); // the server is restarting; go on by itself
    out = h("div", { className: "empty" }, h("h1", null, "This page did not load"), h("p", null, e.message), h("button", { className: "btn main", type: "button", onclick: route }, "Try again"));
  }
  if (mine !== page) return;
  main.replaceChildren(out);
  document.documentElement.classList.toggle("has-banner", !!out.querySelector(".banner"));
  document.documentElement.classList.toggle("on-stage", out.classList.contains("tvhome"));
  document.title = `${out.dataset.title || main.querySelector("h1")?.textContent || "Home"} | MyTV`;
  const spot = back && spots.get(location.hash);
  window.scrollTo(0, spot ? spot.y : 0);
  out.dispatchEvent(new Event("shown"));
  const was = spot && spot.href && remote() && main.querySelectorAll(`[href="${CSS.escape(spot.href)}"]`)[spot.n];
  if (was) { was.focus({ preventScroll: true }); was.scrollIntoView({ block: "nearest", inline: "nearest" }); }
  else if (remote() && document.activeElement === document.body) out.querySelector(".acts [data-first]:not(.banner *)")?.focus({ preventScroll: true });
}
window.addEventListener("hashchange", route);
window.addEventListener("listadded", () => { if (!document.querySelector("dialog[open]") && ["#/settings", "#/folders", "#/live", "#/guide", "#/", ""].includes(location.hash)) route(); });
window.addEventListener("signed-out", () => { if (me) { me = null; start(); } });

let poll;
const stopPolling = () => clearInterval(poll);

// ---- sign in

const early = () => { try { return !sessionStorage.getItem("kk.on"); } catch { return false; } }; // was this screen just turned on
const awake = () => { try { sessionStorage.setItem("kk.on", "1"); } catch { /* private mode */ } };

let watchHere = false; // on a phone: chose to watch, not to be the remote
let asked = !opened || isTv(); // on every device but a TV, opening MyTV starts with the sign in page
/** Signs out here, also on the server, and shows the sign in page. The page someone was on comes back after signing in. */
async function lock() { await api("logout", {}).catch(() => null); me = null; start(); }
const stay = () => { if (!me || tv || isTv() || remote()) return; const p = nowPlaying(); if (awayTooLong()) lock(); else if (!document.hidden || p && !p.paused) stillHere(); };
setInterval(stay, 30000);
document.addEventListener("visibilitychange", stay);

async function start() {
  const toRemote = new URLSearchParams(location.search).get("to") === "remote"; // came here from the remote, to sign in
  if (phoneSized() && !toRemote && use.get() === "remote" && paired.get()) return location.replace("remote.html");
  let r = await api("me").catch(e => ({ error: e.message }));
  if (!r.error && !r.tv && r.user && !asked) { await api("logout", {}).catch(() => null); r = await api("me").catch(e => ({ error: e.message })); }
  if (!r.error) asked = true;
  const fresh = !r.error && early();
  if (r.error) setTimeout(() => document.getElementById("retry") && start(), 3000);
  else {
    if (r.tv && !tv) tvScreen();
    tv = !!r.tv; box = !!r.box;
    setTv(tv);
    setRemoteTv(tv);
    setFullTv(tv);
    document.documentElement.classList.toggle("tv", tv);
    powerBtn.hidden = !tv;
    screen = r.screen || {};
    if (screen.ask && (fresh || !r.user)) { await choosePerson(r.user?.id ?? screen.start); r = await api("me").catch(e => ({ error: e.message })); }
    else if (fresh && screen.start && r.user?.id !== screen.start && await api("who", { id: screen.start }).catch(() => null)) r = await api("me"); // the usual person of this screen
    screen = r.screen || screen; avatars = r.avatars || [];
  }
  const phone = !r.error && !tv && phoneSized() && !r.setup, first = phone && !toRemote && !watchHere && use.get() !== "watch"; // still has to choose
  me = !first && r.user || null;
  if (me) { stillHere(); watchHere = false; if (phone && !toRemote) use.set("watch"); }
  if (me && !tv && isTv()) await api("stay", { on: true }).catch(() => {});
  if (me && toRemote) return location.replace("remote.html");
  window.isAdmin = !!me?.is_admin;
  if (me) {
    applyTheme(me.theme);
    paintMe();
    if (fresh && store.get("start", "home") === "live" && ["", "#", "#/"].includes(location.hash)) {
      const last = await api("live/last").catch(() => ({}));
      history.replaceState(null, "", "#/live"); // so that Back in the player goes to the channels
      if (last.id) { awake(); nav.hidden = false; showAddress(); visits++; location.hash = `#/channel/${last.id}`; return; }
    }
    awake();
  }
  applyLayout();
  document.documentElement.classList.toggle("remote", remote());
  nav.hidden = !me;
  showAddress();
  remoteBtn.hidden = !me && !tv;
  reminding(!!me);
  resumeRemote(me || tv);
  if (me) return route();
  closePlayer();
  if (r.error) return main.replaceChildren(gate("MyTV", r.error, h("button", { className: "btn main", id: "retry", type: "button", onclick: start }, "Try again")));
  if (first) return main.replaceChildren(gate("MyTV", "What do you want to do?", h("div", { className: "choices" },
    choice("play", "Watch here", "Sign in and watch on this phone", () => { watchHere = true; start(); }),
    choice("remote", "Use as remote", paired.get() ? `Connected to ${paired.get().name}` : "Control MyTV on your TV or computer", () => location.replace("remote.html")))));
  const name = h("input", { name: "username", autocomplete: "username", required: true, maxLength: 40, autocapitalize: "none" });
  const pw = h("input", { name: "password", type: "password", autocomplete: r.setup ? "new-password" : "current-password", required: true, minLength: r.setup ? 6 : 1 });
  const keep = h("input", { type: "checkbox", "data-skip": "", checked: store.get("stay", tvMode() || remote() || phoneSized()) }), big = !tv && (!toRemote || phoneSized());
  main.replaceChildren(gate("MyTV", r.setup ? "Welcome. Make the first account; it manages this server." : toRemote ? "Sign in to use this phone as the remote." : "Sign in to watch.",
    form(r.setup ? "Create account" : "Sign in", async () => {
      await api(r.setup ? "setup" : "login", { name: name.value, password: pw.value });
      if (big) store.set("stay", keep.checked);
      await start();
    }, h("label", null, "Name", name), h("label", null, "Password", pw, r.setup && h("span", { className: "small" }, "At least 6 characters")),
      big && h("label", { className: "check" }, keep, h("span", null, phoneSized() ? "Keep me signed in" : "This is my TV", h("span", { className: "small", style: { display: "block" } }, phoneSized() ? "Only on your own phone" : "It stays signed in, also after standby")))),
    !tv && h("p", { style: { margin: "26px 0 0" } }, phone && !toRemote ? h("button", { type: "button", className: "link", onclick: () => { watchHere = false; use.set(null); start(); } }, "Back") : h("a", { className: "link", href: "remote.html" }, toRemote ? "Back" : "Use this device as a remote")),
    tv && h("div", { className: "boxbtns" }, h("button", { className: "btn", type: "button", onclick: openRemote }, icon("remote"), "Phone as remote"), h("button", { className: "btn", type: "button", onclick: () => wifiMenu(dialog, form) }, icon("wifi"), "Wifi"), h("button", { className: "btn", type: "button", onclick: () => powerMenu(dialog) }, icon("power"), "Turn off"))));
  name.focus();
}
async function choosePerson(last) {
  me = null; closePlayer(); stopPolling();
  page++; nav.hidden = true;
  document.documentElement.classList.remove("on-stage", "has-banner");
  applyLayout();
  document.documentElement.classList.toggle("remote", remote());
  await whoPage({ root: main, tv, power: () => powerMenu(dialog), last });
}
async function switchPerson() {
  try { if (!screen.people?.length) screen = await api("screen", {}); await choosePerson(me?.id); } catch (e) { return toast(e.message); }
  history.replaceState(null, "", "#/");
  await start();
}
const paintMe = () => meBtn.replaceChildren(face(me), h("span", null, me.name));
function meMenu() {
  const d = dialog(me.name, h("div", { className: "powers" }, [...(isMini() ? [["play", "Back to the video", grow]] : []), ["shows", "Switch person", switchPerson], ["clock", "History", () => { location.hash = "#/history"; }], phoneSized() ? ["remote", "Use as remote", () => location.replace("remote.html")] : ["remote", "Phone as remote", openRemote], ["gear", "Settings", () => { location.hash = "#/settings"; }], ["back", "Sign out", signOut]].map(([ic, l, fn]) =>
    h("button", { className: "btn", type: "button", onclick: () => { d.close(); fn(); } }, icon(ic), l))));
}
async function signOut() { use.set(null); await api("logout", {}).catch(() => null); me = null; history.replaceState(null, "", "#/"); start(); }
const gate = (t, text, ...kids) => h("div", { className: "gate" }, h("div", null, h("h1", { className: "brand" }, t), h("p", { className: "quiet" }, text), ...kids));

/** A form with one main button, that shows what went wrong above it. */
function form(action, submit, ...kids) {
  const err = h("p", { className: "err", role: "alert" });
  const go = h("button", { className: "btn main" }, action);
  const cancel = h("button", { className: "btn", type: "button", onclick: e => e.target.closest("dialog").close() }, "Cancel");
  const f = h("form", { onsubmit: async e => {
    e.preventDefault();
    err.textContent = "";
    go.disabled = true;
    try { await submit(); f.closest("dialog")?.close(); } catch (x) { err.textContent = x.message; }
    go.disabled = false;
  } }, ...kids, err, h("div", { className: "acts" }, cancel, go));
  f.setErr = t => (err.textContent = t);
  queueMicrotask(() => { if (!f.closest("dialog")) cancel.remove(); });
  return f;
}

function dialog(heading, ...kids) {
  const d = h("dialog", { "aria-label": heading, onclose: () => d.remove() }, h("h2", null, heading), ...kids);
  d.addEventListener("click", e => { if (e.target === d) d.close(); });
  document.body.append(d);
  d.showModal();
  d.addEventListener("keydown", e => { if (e.key === "Escape") e.stopPropagation(); }); // closes this one, and does not go back a page
  return d;
}

function confirmBox(heading, text, action, fn) {
  dialog(heading, h("p", { className: "quiet", style: { "margin-bottom": "18px" } }, text), form(action, fn));
}

Object.assign(ui, { dialog, form, confirmBox });
const every = (fn, ms) => { stopPolling(); poll = setInterval(fn, ms); };

// ---- pieces

const COLOURS = ["#4b3f8f", "#2c6b74", "#8a3f5d", "#3f6a45", "#8a5a2c", "#355a9c"];
function art(c, still) {
  const src = w => picOf(c.id, w, c.pv);
  const box = h("div", { className: "art" + (still ? " still" : ""), style: { "--c": COLOURS[c.id % COLOURS.length] } });
  const label = c.kind === "episode" && still ? null : h("div", { className: "made-up wide" }, c.title);
  const pic = still ? (c.thumb ? "thumb" : c.backdrop ? "backdrop" : null) : c.poster ? "poster" : c.thumb ? "thumb" : null;
  const from = !pic && !still && c.kind === "show" && c.first_episode ? `/api/items/${c.first_episode}/image/thumb` : pic && src(pic);
  if (from) {
    box.append(h("img", { src: from, alt: "", loading: "lazy", onerror: e => { e.target.remove(); label?.classList.add("solid"); } }));
    if (pic !== "poster" && !still) box.append(label);
  } else if (label) { label.classList.add("solid"); box.append(label); }
  if (c.position > 0 && c.duration) box.append(h("i", { className: "bar", style: { width: Math.min(100, c.position / c.duration * 100) + "%" } }));
  if (c.watched) box.append(h("span", { className: "seen", title: "Watched" }, icon("check")));
  else if (c.fresh) box.append(h("span", { className: "seen new" }, c.kind === "show" && c.fresh > 1 ? `${c.fresh} new` : "New"));
  else if (c.kind === "show" && c.left && c.left < c.episodes) box.append(h("span", { className: "seen", title: "Episodes left to watch" }, c.left));
  return box;
}
function card(c, { still, resume } = {}) {
  const ep = c.kind === "episode";
  const picture = art(c, still), play = resume || c.kind !== "show" ? c.id : null;
  if (play) picture.append(h("button", { className: "quick", type: "button", tabIndex: -1, title: "Play", "aria-label": `Play ${c.title}`, onclick: e => { e.preventDefault(); location.hash = `#/watch/${play}`; } }, icon("play")));
  const box = h("a", { className: "card", href: resume ? `#/watch/${c.id}` : `#/item/${c.id}` }, picture,
    h("div", { className: "name clip" }, ep ? c.show_title : c.title), c.why && h("div", { className: "small quiet clip num" }, goOn(c)),
    h("div", { className: "small quiet clip" }, c.why ? `Watched ${ago(c.seen_at)}` : c.count > 1 ? `${c.count} new episodes` : ep ? `S${c.season} E${c.episode}, ${c.title}` : resume && c.position ? `${length(c.duration - c.position)} left`
      : c.kind === "show" ? `${c.episodes} episode${c.episodes === 1 ? "" : "s"}` : c.year || length(c.duration)));
  if (c.why) picture.append(h("button", { className: "drop", type: "button", tabIndex: -1, title: "Remove from Continue watching", "aria-label": `Remove ${ep ? c.show_title : c.title} from Continue watching`, onclick: async e => {
    e.preventDefault();
    try { await api(`items/${c.id}/hide`, {}); } catch (x) { return toast(x.message); }
    const row = box.closest("section");
    box.remove();
    if (!row.querySelector(".card")) row.remove();
  } }, icon("x")));
  return box;
}
const shelf = (heading, list, opts = {}, more, moreText = "See all") => list.length > 0 && h("section", null,
  shelfRow(heading, h("div", { className: "shelf" + (opts.still ? " stills" : "") }, list.map(c => card(c, opts))), more && h("a", { href: more }, moreText)));

const phoneGear = () => h("a", { className: "btn square phone-only", href: "#/settings", "aria-label": "Settings" }, icon("gear"));

// ---- home

async function home() {
  const [d] = await Promise.all([api("home"), marks.load()]);
  zap.list = d.channels;
  if (!d.libraries && !d.playlists) {
    return h("div", null, h("div", { className: "head" }, h("h1", null, `Hi ${me.name}`), phoneGear()),
      h("div", { className: "empty" }, h("h2", null, "Nothing to watch yet"),
        me.is_admin ? [h("p", null, "Choose a folder with films or shows on this computer, or connect your IPTV subscription."),
          h("div", { className: "acts" }, h("button", { className: "btn main", type: "button", onclick: () => addLibrary() }, icon("folder"), "Add a folder"),
            h("button", { className: "btn", type: "button", onclick: () => addPlaylist() }, icon("live"), "Add IPTV"))]
          : h("p", null, "The administrator of this server still has to add films, shows or channels.")));
  }
  const live = d.channels.length > 0 && h("section", null,
    h("div", { className: "sec" }, h("h2", null, "On now"), h("a", { href: "#/guide" }, "TV guide")),
    h("div", { className: "listing" }, d.channels.slice(0, 12).map(c => channelRow(c))));
  const stage = tvMode() && tvHome(d);
  if (stage) return stage;
  const top = d.banner.length ? banner(d.banner, phoneGear()) : h("div", { className: "head" }, h("h1", null, `Hi ${me.name}`), phoneGear());
  const added = [...d.movies, ...d.shows].sort((a, b) => b.added - a.added || b.id - a.id).slice(0, 24);
  return h("div", { "data-title": "Home" }, top,
    shelf("Continue watching", d.continue, { still: true, resume: true }, "#/history", "History"), shelf("Your watchlist", d.watchlist || [], {}, "#/library?show=watchlist"), shelf("New episodes", d.new || [], { still: true, resume: true }), live, shelf("New in your collection", added, {}, "#/library"),
    shelf("Recorded", d.recordings, { still: true, resume: true }, "#/recordings"), shelf("Your favourites", d.favs),
    d.collections?.some(c => c.count) && h("section", null, shelfRow("Collections", h("div", { className: "shelf" }, d.collections.filter(c => c.count).map(collectionCard)), h("a", { href: "#/library?show=collections" }, "See all"))),
    d.movies.length > 0 && d.shows.length > 0 && [shelf("Films", d.movies, {}, "#/movies"), shelf("Shows", d.shows, {}, "#/shows")],
    d.places.map(g => shelf(g.name, g.items, {}, `#/library?in=${encodeURIComponent(g.place)}`)),
    d.genres.map(g => shelf(g.name, g.items, {}, `#/library?genre=${encodeURIComponent(g.name)}`)),
    !live && !d.continue.length && !d.movies.length && !d.shows.length && !d.recordings.length && h("p", { className: "quiet" }, "Still reading your folders and playlists. Titles appear here as they are found."));
}

// ---- films and shows

/** Films and shows together, with a filter. */
async function library(only) {
  const KINDS = [["all", "All"], ["movie", "Films"], ["show", "Shows"], ["watchlist", "Watchlist"], ["collections", "Collections"]];
  const asked = new URLSearchParams(location.hash.split("?")[1] || "");
  let kind = only || asked.get("show") || store.get("kind", "all"), genre = asked.get("genre") || "", dir = asked.get("in") || ""; // dir: the category someone is in, Animated/Anime
  if (genre || dir) kind = "all";
  const sort = store.get("sort", "added"), [all, mine, sets] = await Promise.all([api(`browse/all?sort=${sort}`), api("watchlist"), api("collections")]);
  if (!all.length) return h("div", { className: "empty" }, h("h1", null, "Films & shows"), h("p", null, "Add a folder with films or shows and they show up here."),
    me.is_admin && h("button", { className: "btn main", type: "button", onclick: () => addLibrary() }, icon("folder"), "Add a folder"));
  const grid = h("div", { className: "wall" }), none = h("p", { className: "quiet" });
  const tabs = h("div", { className: "tabs" }, KINDS.map(([v, l]) => h("button", { type: "button", "data-v": v, onclick: () => { kind = v; store.set("kind", v); keep(); paint(); } }, l)));
  const add = h("button", { type: "button", className: "btn", onclick: () => newCollection(null, id => { location.hash = `#/collection/${id}`; }) }, icon("plus"), "New collection");
  const order = h("select", { "aria-label": "Sort by", onchange: () => { store.set("sort", order.value); route().then(() => main.querySelector("[aria-label='Sort by']")?.focus()); } },
    [["added", "Newest first"], ["title", "By title"], ["year", "By year"], ["rating", "By rating"]].map(([v, l]) => h("option", { value: v, selected: v === sort }, l)));
  const genres = [...new Set(all.flatMap(c => c.genres))].sort();
  const pickGenre = h("select", { "aria-label": "Genre", hidden: !genres.length, onchange: () => { genre = pickGenre.value; paint(); } }, h("option", { value: "" }, "All genres"), genres.map(g => h("option", { value: g, selected: g === genre }, g)));
  // Categories are the folders on the disk. Every step down gets its own row: All, Animated, Marvel, and under it All in Animated, Anime, Cartoon.
  const low = s => (s || "").toLowerCase(), inside = (c, d) => !d || low(c.place) === low(d) || low(c.place).startsWith(low(d) + "/");
  const cats = h("div", { className: "cats", role: "group", "aria-label": "Categories" });
  const keep = () => history.replaceState(null, "", "#/library" + (dir ? `?in=${encodeURIComponent(dir)}` : ""));
  function paintCats(list) {
    const at = document.activeElement?.dataset?.cat, rows = [];
    if (dir && !list.some(c => inside(c, dir))) { dir = ""; keep(); }
    const steps = dir ? dir.split("/") : [];
    for (let n = 0; n <= steps.length; n++) {
      const up = steps.slice(0, n).join("/"), here = list.filter(c => inside(c, up)), subs = new Map();
      for (const c of here) {
        const name = (c.place || "").split("/")[n];
        if (!name) continue;
        const s = subs.get(low(name)) || { name, count: 0 };
        s.count++; subs.set(low(name), s);
      }
      if (!subs.size) break;
      const chip = (label, to, count, on) => h("button", { type: "button", className: "cat", "data-cat": `${n}:${low(to)}`, "aria-pressed": String(on), onclick: () => { dir = to; keep(); paint(); } }, label, h("span", { className: "num" }, count));
      rows.push(h("div", null, chip(n ? `All in ${steps[n - 1]}` : "All", up, here.length, steps.length === n), [...subs.values()].sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true })).map(s => chip(s.name, up ? `${up}/${s.name}` : s.name, s.count, low(steps[n]) === low(s.name)))));
    }
    cats.replaceChildren(...rows);
    if (at) [...cats.querySelectorAll(".cat")].find(b => b.dataset.cat === at)?.focus({ preventScroll: true });
  }
  function paint() {
    const lists = ["watchlist", "collections"].includes(kind);
    const ofKind = c => kind === "all" || c.kind === kind;
    if (!lists) paintCats(all.filter(ofKind));
    const list = kind === "collections" ? sets : kind === "watchlist" ? mine : all.filter(c => ofKind(c) && inside(c, dir) && (!genre || c.genres.includes(genre)));
    cats.hidden = lists; order.hidden = lists; pickGenre.hidden = lists || !genres.length; add.hidden = kind !== "collections";
    tabs.querySelectorAll("button").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.v === kind)));
    grid.replaceChildren(...list.map(c => kind === "collections" ? collectionCard(c) : card(c)));
    none.textContent = list.length ? "" : kind === "watchlist" ? "Your watchlist is empty. Open a film or show and choose Watchlist to keep it here." : kind === "collections" ? "No collections yet. Put films and shows together that belong together. Only you see them." : genre ? "Nothing with this genre." : kind === "movie" ? "No films yet." : "No shows yet.";
  }
  paint();
  return h("div", null, h("div", { className: "head full" }, h("h1", null, "Films & shows"), tabs, pickGenre, order, add), cats, grid, none);
}

async function title(id) {
  const d = await api(`items/${id}`);
  const show = d.kind === "show", ep = d.kind === "episode";
  const target = show ? d.next : d;
  const resume = target?.position > 0;
  const back = d.backdrop ? picOf(d.id, "backdrop", d.pv) : d.show_backdrop ? picOf(d.parent_id, "backdrop", d.show_pv)
    : `/api/items/${show ? d.first_episode : d.id}/image/thumb`;
  const seenBtn = h("button", { className: "btn", type: "button", onclick: async () => { await api(`items/${d.id}/watched`, { watched: !d.watched }); route(); } },
    icon("check", d.watched ? "" : "quiet"), d.watched ? "Mark as not watched" : "Mark as watched");
  const fav = h("button", { className: "btn", type: "button", "aria-pressed": String(!!d.fav), onclick: async () => {
    d.fav = !d.fav;
    await api(`items/${d.id}/fav`, { on: d.fav }).catch(e => toast(e.message));
    fav.firstChild.replaceWith(icon("star", d.fav ? "on" : "")); fav.setAttribute("aria-pressed", String(d.fav));
  } }, icon("star", d.fav ? "on" : ""), "Favourite");
  const own = ["movie", "show"].includes(d.kind), listed = own && h("button", { className: "btn", type: "button", "aria-pressed": String(!!d.listed), onclick: async () => {
    try { await api(`items/${d.id}/list`, { on: !d.listed }); } catch (e) { return toast(e.message); }
    d.listed = !d.listed;
    listed.firstChild.replaceWith(icon("mark", d.listed ? "on" : "")); listed.setAttribute("aria-pressed", String(d.listed));
  } }, icon("mark", d.listed ? "on" : ""), "Watchlist");
  const more = [own && ["stack", "Add to a collection", () => addTo(d).catch(e => toast(e.message))],
    me.is_admin && ["movie", "episode"].includes(d.kind) && ["subs", "Find subtitles", () => findDialog(d, me.is_admin, () => {}).catch(e => toast(e.message))],
    d.continuing && ["x", "Remove from Continue watching", async () => { try { await api(`items/${d.id}/hide`, {}); } catch (e) { return toast(e.message); } d.continuing = 0; toast("Removed. It comes back when you watch it again."); route(); }]].filter(Boolean);
  const moreBtn = more.length > 0 && h("button", { className: "btn", type: "button", onclick: () => { const x = dialog(d.title, h("div", { className: "powers" }, more.map(([ic, l, fn]) => h("button", { className: "btn", type: "button", onclick: () => { x.close(); fn(); } }, icon(ic), l)))); } }, icon("dots"), "More");
  const facts = [ep && `Season ${d.season}, episode ${d.episode}`, d.year, !show && length(d.duration), d.rating && `${d.rating.toFixed(1)} on TMDB`, ...(d.genres || []).slice(0, 3),
    show && `${d.episodes} episode${d.episodes === 1 ? "" : "s"}`, d.video && `${d.video.height}p${d.video.hdr ? " HDR" : ""}`].filter(Boolean);
  const top = h("div", { className: "top" + (ep ? " flat" : "") }, !ep && art({ ...d, position: 0, watched: 0, left: 0 }),
    h("div", null, ep && h("a", { className: "link", href: `#/item/${d.parent_id}` }, d.show_title), h("h1", null, d.title), h("div", { className: "facts num" }, facts.map(f => h("span", null, f)))),
    h("div", { className: "more" }, d.overview && h("p", { className: "about" }, d.overview),
      h("div", { className: "acts" },
        target && h("a", { className: "btn main", "data-first": "", href: `#/watch/${target.id}` }, icon("play"), show ? `${resume ? "Resume" : "Play"} S${target.season} E${target.episode}` : resume ? "Resume" : "Play"),
        resume && h("a", { className: "btn", href: `#/watch/${target.id}?t=0` }, "Play from the start"), listed, fav, seenBtn,
        me.is_admin && !ep && !["shared", "recording"].includes(d.kind) && h("button", { className: "btn", type: "button", onclick: () => editTitle(d, route) }, icon("pen"), "Edit"), moreBtn)));
  const out = h("div", { className: "title-page" }, h("div", { className: "behind" }, h("img", { src: back, alt: "", onerror: e => e.target.remove() })), top);
  if (show && d.coming) top.querySelector(".facts").after(h("p", { className: "airs" }, `Season ${d.coming.season}, episode ${d.coming.episode} comes out on ${airs(d.coming.air)}`));
  if (show) out.append(episodes(d));
  else if (d.next) out.append(h("section", null, h("div", { className: "sec" }, h("h2", null, "Next episode")), h("div", { className: "eps" }, episode(d.next))));
  return out;
}

function episode(e) {
  return h("a", { className: "ep", href: `#/item/${e.id}` }, art(e, true),
    h("div", null, h("div", { className: "t" }, `${e.episode}. ${e.title}`), h("div", { className: "small quiet num" }, length(e.duration)), e.overview && h("p", { className: "d" }, e.overview)),
    h("button", { className: "btn square", type: "button", "aria-label": `Play ${e.title}`, onclick: x => { x.preventDefault(); location.hash = `#/watch/${e.id}`; } }, icon("play")));
}
const airs = air => new Date(`${air}T12:00`).toLocaleDateString([], { weekday: "long", day: "numeric", month: "long", ...(air.slice(0, 4) !== String(new Date().getFullYear()) && { year: "numeric" }) });
/** An episode that exists, but is not in the collection. */
const lacking = e => h("div", { className: "ep lacking" }, h("div", { className: "art still" }, h("span", { className: "num" }, `S${e.season} E${e.episode}`)),
  h("div", null, h("div", { className: "t" }, `${e.episode}. ${e.title || `Episode ${e.episode}`}`), h("div", { className: "small quiet" }, `Not in your collection. First shown ${airs(e.air).replace(/^\S+ /, "")}.`)));
function episodes(d) {
  let all = store.get("missing", false), now = d.next?.season ?? d.list[0]?.season;
  const box = h("div", { className: "eps" }), sel = h("select", { "aria-label": "Season", style: { width: "auto" }, onchange: () => { now = +sel.value; paint(); } });
  function paint() {
    const list = all ? [...d.list, ...(d.missing || []).map(e => ({ ...e, lacking: true }))].sort((a, b) => !a.season - !b.season || a.season - b.season || a.episode - b.episode) : d.list;
    const seasons = [...new Set(list.map(e => e.season))];
    if (!seasons.includes(now)) now = seasons[0];
    sel.replaceChildren(...seasons.map(s => h("option", { value: s }, s ? `Season ${s}` : "Specials")));
    sel.value = now;
    box.replaceChildren(...list.filter(e => e.season === now).map(e => e.lacking ? lacking(e) : episode(e)));
  }
  paint();
  const miss = d.missing?.length > 0 && h("button", { className: "btn", type: "button", "aria-pressed": String(all), onclick: () => { all = !all; store.set("missing", all); miss.setAttribute("aria-pressed", String(all)); miss.textContent = say(); paint(); } });
  const say = () => all ? "Hide missing episodes" : `Show ${d.missing.length} missing episode${d.missing.length === 1 ? "" : "s"}`;
  if (miss) miss.textContent = say();
  return h("section", null, h("div", { className: "sec" }, h("h2", null, "Episodes"), sel, miss), box);
}

/** Where someone is with it: "S1 E3, 12 min left" */
function goOn(c) {
  const ep = c.kind === "episode" ? `S${c.season} E${c.episode}` : "";
  return c.why === "resume" ? [ep, `${length(c.duration - c.position)} left`].filter(Boolean).join(", ") : `${c.why === "new" ? "New" : "Next"}: ${ep}, ${c.title}`;
}

// ---- live TV

/** Two lists to choose from: the folder (an IPTV list from Settings) and the category inside it. */
async function groupPicker(onchange) {
  const folders = await api("live/folders"), total = folders.reduce((n, f) => n + f.count, 0);
  const pick = h("select", { "aria-label": "Folder", hidden: folders.length < 2, onchange: async () => { store.set("folder", pick.value); await fill(); store.set("group", sel.value); onchange(); } },
    h("option", { value: "" }, "All folders"), folders.map(f => h("option", { value: f.id }, `${f.name} (${f.count})`)));
  const sel = h("select", { "aria-label": "Category", onchange: () => { store.set("group", sel.value); onchange(); } });
  const choose = (el, value) => { el.value = value; if (el.selectedIndex < 0) el.value = ""; };
  async function fill() {
    const groups = await api(`live/groups${pick.value ? `?folder=${pick.value}` : ""}`), n = groups.reduce((n, g) => n + g.count, 0);
    sel.replaceChildren(h("option", { value: "" }, `All channels (${n})`), h("option", { value: "*" }, "Favourites"), ...groups.map(g => h("option", { value: g.name }, `${g.name} (${g.count})`)));
    choose(sel, store.get("group", ""));
  }
  choose(pick, store.get("folder", ""));
  await fill();
  return { pick, sel, total, query: () => (pick.value ? `folder=${pick.value}&` : "") + (sel.value === "*" ? "fav=true" : sel.value ? `group=${encodeURIComponent(sel.value)}` : "") };
}
const liveTabs = on => h("div", { className: "tabs" }, [["live", "Channels"], ["guide", "Guide"], ["folders", "Folders"], ["categories", "Categories"], ["recordings", "Recordings"]].map(([to, l]) => h("a", { href: `#/${to}`, "aria-current": to === on ? "page" : null }, l)));
const noChannels = () => h("div", null, h("div", { className: "head" }, h("h1", null, "Live TV")), h("div", { className: "empty" }, h("h2", null, "No channels yet"),
  h("p", null, "Add the M3U address or the login you got from your IPTV provider."),
  me.is_admin && h("button", { className: "btn main", type: "button", onclick: () => addPlaylist() }, icon("plus"), "Add IPTV")));


const folders = () => foldersPage({ kind: "folders", tabs: liveTabs("folders"), me, empty: noChannels, add: () => addPlaylist() });
const categories = () => foldersPage({ kind: "groups", tabs: liveTabs("categories"), me, empty: noChannels });
const recordings = () => recordingsPage({ tabs: liveTabs("recordings"), poll: every, me });

async function live() {
  const [g] = await Promise.all([groupPicker(() => load()), marks.load()]);
  if (!g.total) return noChannels();
  const box = h("div", { className: "listing" }), note = h("p", { className: "quiet" });
  let timer, stop, run = 0;
  const find = h("input", { type: "search", placeholder: "Find a channel", "aria-label": "Find a channel", oninput: () => { clearTimeout(timer); timer = setTimeout(load, 250); } });
  async function load() {
    const mine = ++run, list = [];
    stop?.();
    const next = async () => {
      const part = await api(`live/channels?${g.query()}&q=${encodeURIComponent(find.value)}&offset=${list.length}&limit=60`);
      if (mine !== run) return false;
      if (!list.length) box.replaceChildren();
      list.push(...part);
      zap.list = list;
      box.append(...part.map(c => channelRow(c)));
      return part.length === 60;
    };
    const more = await next().catch(e => { toast(e.message); return false; });
    if (mine !== run) return;
    note.textContent = list.length ? "" : g.sel.value === "*" && !find.value ? "No favourites yet. Press the star next to a channel to keep it here." : "No channel matches. Check the folder, the category or the spelling.";
    if (more) stop = endless(box, next);
  }
  const out = h("div", null, h("div", { className: "head full" }, h("h1", null, "Live TV"), liveTabs("live"), g.pick, g.sel, find), box, note);
  out.addEventListener("shown", load);
  return out;
}

async function guide() {
  const HOURS = 6;
  const [g] = await Promise.all([groupPicker(() => load()), marks.load()]);
  if (!g.total) return noChannels();
  let start = 0, stop, run = 0;
  const half = t => Math.floor(t / 1800) * 1800;
  const grid = h("div", { className: "guide", tabIndex: 0, "aria-label": "TV guide" });
  const day = h("span", { className: "quiet num" });
  const move = d => { start += d * 3600; load(); };
  async function load() {
    const mine = ++run, now = Date.now() / 1000;
    stop?.();
    const ppm = parseFloat(getComputedStyle(grid).getPropertyValue("--ppm")), col = parseFloat(getComputedStyle(grid).getPropertyValue("--col"));
    const x = t => (t - start) / 60 * ppm, width = HOURS * 60 * ppm;
    day.textContent = new Date(start * 1000).toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" });
    const times = h("div", { className: "times", style: { width: col + width + "px" } }, h("div", { className: "corner" }));
    for (let t = start; t < start + HOURS * 3600; t += 1800) times.append(h("span", { className: "num", style: { left: col + x(t) + "px" } }, clock(t)));
    const rows = h("div", { style: { width: col + width + "px" } });
    const list = [];
    const next = async () => {
      const part = await api(`live/guide?start=${start}&hours=${HOURS}&${g.query()}&offset=${list.length}&limit=40`);
      if (mine !== run) return false;
      list.push(...part);
      zap.list = list;
      for (const c of part) {
        const row = h("div", { className: "grow" }, h("a", { className: "who", href: `#/channel/${c.id}`, title: c.name }, logo(c), flag(c.flag), h("span", { className: "nm" }, c.name)));
        for (const p of c.programmes) {
          const a = Math.max(p.start, start), b = Math.min(p.stop, start + HOURS * 3600);
          if (b - a < 60) continue;
          const rec = marks.of(c.id, p);
          row.append(h("button", { type: "button", title: p.title, "data-at": `${c.id}/${p.start}`, className: "prog" + (rec ? " rec" : "") + (reminderOf(c.id, p.start) ? " bell" : "") + (p.start <= now && p.stop > now ? " now" : p.stop <= now ? " past" : ""),
            style: { left: col + x(a) + 1 + "px", width: (b - a) / 60 * ppm - 2 + "px" }, onclick: () => programme(c, p, () => grid.querySelectorAll(`[data-at="${c.id}/${p.start}"]`).forEach(e => { e.classList.toggle("rec", !!marks.of(c.id, p)); e.classList.toggle("bell", !!reminderOf(c.id, p.start)); })) }, h("b", { className: "clip" }, p.title), h("span", { className: "quiet num clip" }, clock(p.start))));
        }
        if (!c.programmes.length) row.append(h("button", { type: "button", className: "prog none", style: { left: col + 1 + "px", width: width - 2 + "px" }, onclick: () => (location.hash = `#/channel/${c.id}`) }, "No guide for this channel"));
        rows.append(row);
      }
      return part.length === 40;
    };
    const more = await next().catch(e => { toast(e.message); return false; });
    if (mine !== run) return;
    const line = now > start && now < start + HOURS * 3600 && h("i", { className: "line", style: { left: col + x(now) + "px" } });
    const wrap = h("div", { style: { position: "relative", width: col + width + "px" } }, times, rows, line);
    const left = grid.scrollLeft;
    grid.replaceChildren(list.length ? wrap : h("p", { className: "quiet", style: { padding: "18px" } }, "No favourites yet. Press the star next to a channel to keep it here."));
    grid.scrollTo(left, 0);
    if (more) stop = endless(rows, next, grid);
  }
  const btn = (l, f) => h("button", { type: "button", onclick: f }, l);
  const toNow = () => { start = half(Date.now() / 1000); grid.scrollLeft = 0; load(); };
  const out = h("div", null, h("div", { className: "head full" }, h("h1", null, "TV guide"), liveTabs("guide"), g.pick, g.sel, day,
    h("div", { className: "tabs" }, btn("Earlier", () => move(-3)), btn("Now", toNow), btn("Later", () => move(3)))), grid);
  out.addEventListener("shown", toNow);
  return out;
}

function programme(c, p, changed = () => {}) {
  const now = Date.now() / 1000, rec = marks.of(c.id, p), bell = reminderOf(c.id, p.start);
  const all = marks.show(c.id, p.title);
  const act = fn => async e => { e.currentTarget.disabled = true; try { await fn(); } catch (x) { toast(x.message); } d.close(); changed(); };
  const d = dialog(p.title,
    h("p", { className: "quiet num" }, `${new Date(p.start * 1000).toLocaleDateString([], { weekday: "long" })} ${clock(p.start)} to ${clock(p.stop)} on ${c.name}`),
    (p.subtitle || p.ep) && h("p", { style: { "margin-top": "10px", "font-weight": 620 } }, [p.ep, p.subtitle].filter(Boolean).join(", ")), p.descr && h("p", { style: { "margin-top": "10px" } }, p.descr),
    h("div", { className: "acts", style: { "margin-top": "20px" } }, h("button", { className: "btn", type: "button", onclick: () => d.close() }, "Close"),
      p.start > now + 60 && h("button", { className: "btn", type: "button", onclick: act(() => bell ? forget(bell) : remind(c, p)) }, icon(bell ? "x" : "bell"), bell ? "Remove reminder" : "Remind me"),
      p.stop > now && (me.is_admin || rec?.status === "busy") && (rec ? h("button", { className: "btn", type: "button", onclick: rec.status === "busy" ? () => { d.close(); location.hash = "#/recordings"; } : act(() => cancelRecording(rec.id)) }, icon(rec.status === "busy" ? "rec" : "x"), rec.status === "busy" ? "Being recorded" : "Cancel recording")
        : h("button", { className: "btn" + (p.start > now ? " main" : ""), type: "button", onclick: act(() => recordProgramme(c, p)) }, icon("rec"), "Record")),
      all ? all.mine && h("button", { className: "btn", type: "button", onclick: act(() => stopShow(all)) }, icon("x"), "Stop recording this show")
        : me.is_admin && h("button", { className: "btn", type: "button", onclick: act(() => recordShow(c, p.title)) }, icon("shows"), "Record every episode"),
      p.start <= now && p.stop > now && h("button", { className: "btn main", type: "button", onclick: () => { d.close(); location.hash = `#/channel/${c.id}`; } }, icon("play"), "Watch now")));
}

// ---- share

const share = () => sharePage({ tv, me, ask: confirmBox, poll: every });

// ---- search

const FIND = [["movie", "film", "Films"], ["show", "shows", "Shows"], ["live", "live", "Live TV"]];

async function search(first, only) {
  const box = h("div");
  let timer, run = 0;
  const q = h("input", { type: "search", value: first, placeholder: "Film, show, channel or programme", "aria-label": "Search", style: { "flex": "1 1 240px" }, oninput: () => { clearTimeout(timer); timer = setTimeout(go, 250); } });
  async function go() {
    const mine = ++run, text = q.value.trim();
    const at = new URLSearchParams({ ...(text && { q: text }), ...(only && { in: only }) });
    history.replaceState(null, "", at.size ? `#/search?${at}` : "#/search");
    if (!text && only === "live") {
      const { channels } = await api("home").catch(() => ({ channels: [] }));
      if (mine === run && channels.length) zap.list = channels;
      if (mine === run) box.replaceChildren(...(channels.length ? [h("section", null, h("div", { className: "sec" }, h("h2", null, "On now")), h("div", { className: "listing" }, channels.map(c => channelRow(c))))] : []));
      return;
    }
    if (!text) {
      const some = (await api(`browse/${only || "all"}?sort=added`).catch(() => [])).slice(0, 18);
      if (mine === run) box.replaceChildren(...(some.length ? [h("section", null, h("div", { className: "sec" }, h("h2", null, "New in your collection")), h("div", { className: "wall" }, some.map(c => card(c))))] : []));
      return;
    }
    const r = await api(`search?q=${encodeURIComponent(text)}&only=${only}`).catch(e => { toast(e.message); });
    if (mine !== run || !r) return;
    const titles = r.items.filter(i => i.kind !== "episode"), eps = r.items.filter(i => i.kind === "episode");
    if (r.channels.length) zap.list = r.channels;
    box.replaceChildren(...[
      titles.length && h("section", null, h("div", { className: "sec" }, h("h2", null, { movie: "Films", show: "Shows" }[only] || "Films, shows and shared videos")), h("div", { className: "wall" }, titles.map(c => card(c)))),
      r.channels.length && h("section", null, h("div", { className: "sec" }, h("h2", null, "Channels")), h("div", { className: "listing" }, r.channels.map(c => channelRow(c)))),
      r.programmes.length && h("section", null, h("div", { className: "sec" }, h("h2", null, "On TV")), h("div", { className: "rows" }, r.programmes.map(p =>
        h("a", { className: "row", href: `#/channel/${p.channel_id}`, onclick: e => { if (p.start > Date.now() / 1000) { e.preventDefault(); programme({ id: p.channel_id, name: p.channel }, p); } } }, logo({ name: p.channel, logo: p.logo }), flag(p.flag),
          h("div", null, h("b", null, p.title), h("div", { className: "small quiet num" }, `${p.start < Date.now() / 1000 ? "On now" : new Date(p.start * 1000).toLocaleDateString([], { weekday: "short" }) + " " + clock(p.start)}, ${p.channel}`)))))),
      eps.length && h("section", null, h("div", { className: "sec" }, h("h2", null, "Episodes")), h("div", { className: "wall stills" }, eps.map(c => card(c, { still: true })))),
      !r.items.length && !r.channels.length && !r.programmes.length && h("p", { className: "quiet" }, `Nothing found for “${text}”.`),
    ].filter(Boolean));
  }
  const far = remote(), keys = far || matchMedia("(min-width: 801px) and (pointer: fine)").matches, type = v => { q.value = v; clearTimeout(timer); timer = setTimeout(go, 300); };
  if (keys) q.dataset.inline = "1";
  if (far) q.tabIndex = -1;
  const kinds = h("div", { className: "keyrow kinds" }, FIND.map(([v, pic, name]) => h("button", { type: "button", className: "key pill", "aria-pressed": String(v === only), onclick: e => {
    only = only === v ? "" : v;
    kinds.childNodes.forEach((b, i) => b.setAttribute("aria-pressed", String(FIND[i][0] === only)));
    go();
  } }, icon(pic), h("span", null, name))));
  const board = keys && keyboard({ type: c => type(q.value + c), back: () => type([...q.value].slice(0, -1).join("")), clear: () => type("") });
  const out = h("div", { "data-title": "Search" }, keys ? h("div", { className: "find" }, h("div", { className: "findkeys", onmousedown: e => { if (!far && e.target.closest("button")) e.preventDefault(); } }, h("label", { className: "findbox" }, icon("search"), q), kinds, board), box)
    : [h("div", { className: "head full" }, h("h1", null, "Search"), q), kinds, box]);
  out.addEventListener("shown", () => { far ? board.querySelector(".keygrid .key").focus() : q.focus(); go(); });
  return out;
}

// ---- settings

async function settings() {
  const account = () => h("section", { className: "panel" }, h("div", { className: "sec" }, h("h2", null, "Your account")),
    h("div", { className: "row" }, h("button", { className: "facebtn", type: "button", title: "Choose your picture", "aria-label": "Choose your picture", onclick: () => pickFace(me, avatars, () => { paintMe(); route(); }) }, face(me)), h("div", null, h("b", null, me.name), h("div", { className: "small quiet" }, me.is_admin ? "Administrator" : "Viewer")),
      h("button", { className: "btn", type: "button", onclick: switchPerson }, "Switch person"),
      h("button", { className: "btn", type: "button", onclick: changePassword }, "Change password"),
      h("button", { className: "btn", type: "button", onclick: signOut }, "Sign out")));
  if (!me.is_admin) return h("div", null, h("div", { className: "head" }, h("h1", null, "Settings")), screenPanel(), saverPanel(), themePanel(me), account(), source());
  const [s, users] = await Promise.all([api("settings"), api("users")]);
  const del = (label, fn) => h("button", { className: "btn square", type: "button", "aria-label": label, title: label, onclick: fn }, icon("x"));

  const scan = h("span", { className: "small quiet" });
  const libs = h("section", { className: "panel" }, h("div", { className: "sec" }, h("h2", null, "Films and shows"), scan),
    h("div", { className: "rows" }, s.libraries.map(l => h("div", { className: "row" }, icon(l.kind === "movies" ? "film" : "shows"),
      h("div", null, h("b", null, l.name), h("div", { className: "small quiet" }, `${l.path}, ${l.count} video${l.count === 1 ? "" : "s"}`), l.missing && h("div", { className: "small warn" }, "This folder can't be found. Is the drive connected?")),
      del(`Remove ${l.name}`, () => confirmBox(`Remove ${l.name}?`, "The library and what everyone watched in it go away. Your video files stay where they are.", "Remove library", async () => { await api(`libraries/${l.id}`, undefined, "DELETE"); route(); }))))),
    h("div", { className: "add" }, h("button", { className: "btn", type: "button", onclick: () => addLibrary() }, icon("plus"), "Add a folder"),
      s.libraries.length > 0 && h("button", { className: "btn", type: "button", onclick: async () => { await api("scan", {}); toast("Looking for new files"); } }, "Look for new files")));

  const streamPick = p => {
    const s = h("select", { "aria-label": `Streams at the same time for ${p.name}`, onchange: async () => { try { await api(`playlists/${p.id}/streams`, { max_streams: +s.value }); toast("Saved"); } catch (e) { toast(e.message); } } },
      h("option", { value: 0 }, p.told_streams ? `${p.told_streams} (from provider)` : "Automatic"), [1, 2, 3, 4, 5, 10].map(n => h("option", { value: n }, n)));
    s.value = p.max_streams || 0;
    return s;
  };
  const rows = {};
  const src = h("section", { className: "panel" }, h("div", { className: "sec" }, h("h2", null, "Live TV")),
    h("div", { className: "rows" }, s.playlists.map(p => {
      const info = rows[p.id] = h("div", { className: "small" });
      return h("div", { className: "row" }, icon("live"), h("div", null, h("b", null, p.name), h("div", { className: "small quiet" }, p.url + (p.parts ? ` and ${p.parts} more` : "")), info),
        h("label", { className: "streams small" }, "Streams at once", streamPick(p)),
        h("button", { className: "btn", type: "button", onclick: () => editList(p.id, route) }, icon("edit"), "Edit"),
        h("button", { className: "btn", type: "button", onclick: async () => { await api(`playlists/${p.id}/refresh`, {}); tick(); } }, "Refresh"),
        del(`Remove ${p.name}`, () => confirmBox(`Remove ${p.name}?`, "Its channels, guide and favourites go away. Your subscription does not change.", "Remove source", async () => { await api(`playlists/${p.id}`, undefined, "DELETE"); route(); })));
    })), h("div", { className: "add" }, h("button", { className: "btn", type: "button", onclick: () => addPlaylist() }, icon("plus"), "Add IPTV")),
    h("div", { className: "rows", style: { "margin-top": "12px" } }, h("div", { className: "row" }, icon("rec"), h("div", null, h("b", null, "Recordings"), h("div", { className: "small quiet" }, `Kept in ${s.recordings}`)), h("button", { className: "btn", type: "button", onclick: () => recordFolder(s.recordings) }, "Change folder"))));

  const key = h("input", { type: "password", autocomplete: "off", placeholder: s.tmdb ? "A key is saved. Enter a new one to replace it." : "TMDB API key" });
  const lang = h("select", null, [["en-US", "English"], ["nl-NL", "Nederlands"], ["fr-FR", "Français"], ["de-DE", "Deutsch"], ["es-ES", "Español"], ["it-IT", "Italiano"], ["ar-SA", "العربية"], ["tr-TR", "Türkçe"]].map(([v, l]) => h("option", { value: v, selected: v === s.language }, l)));
  const info = h("section", { className: "panel" }, h("div", { className: "sec" }, h("h2", null, "Posters and descriptions")),
    h("p", { className: "quiet", style: { "margin-bottom": "14px" } }, "With a free key from themoviedb.org, MyTV looks up posters, descriptions and episode names. Without one it uses a frame from the video. This product uses the TMDB API but is not endorsed or certified by TMDB."),
    form("Save", async () => { await api("settings", { tmdb_key: key.value || null, language: lang.value }); toast("Saved"); key.value = ""; }, h("label", null, "Key", key), h("label", null, "Language", lang)));

  const people = h("section", { className: "panel" }, h("div", { className: "sec" }, h("h2", null, "People")),
    h("div", { className: "rows" }, users.map(u => h("div", { className: "row" }, h("div", null, h("b", null, u.name), h("div", { className: "small quiet" }, u.is_admin ? "Administrator" : "Viewer")),
      u.id !== me.id && del(`Remove ${u.name}`, () => confirmBox(`Remove ${u.name}?`, "Their favourites and what they watched go away too.", "Remove person", async () => { await api(`users/${u.id}`, undefined, "DELETE"); route(); }))))),
    h("div", { className: "add" }, h("button", { className: "btn", type: "button", onclick: addPerson }, icon("plus"), "Add a person")));

  const disks = storagePanel({ addLibrary, addLive: path => addPlaylist(path), changed: () => route(), tvBox: box });
  let was = null, turn = 0;
  async function tick() {
    if (++turn % 2 === 0) disks.look();
    const st = await api("status").catch(() => null);
    if (!st) return;
    scan.className = "small quiet" + (st.scan.scanning ? " busy" : "");
    scan.textContent = st.scan.scanning ? `${st.scan.text} ${st.scan.total ? `${st.scan.done} of ${st.scan.total}` : ""}` : "";
    for (const p of st.playlists) {
      const el = rows[p.id];
      if (!el) continue;
      const busy = !["ok", "error"].includes(p.status);
      el.className = "small " + (busy ? "busy" : p.status === "error" ? "warn" : "quiet");
      el.textContent = busy ? p.status : p.status === "error" ? p.error : `${p.channel_count} channels, ${p.programme_count ? `${p.programme_count} programmes in the guide` : "no guide"}`;
      if (!busy && p.status === "ok" && p.error) el.append(h("div", { className: "warn" }, p.error));
    }
    if (was && !st.scan.scanning) { was = false; if (!document.querySelector("dialog")) route(); }
    was = st.scan.scanning;
  }
  const out = h("div", null, h("div", { className: "head" }, h("h1", null, "Settings")), screenPanel(), saverPanel(), themePanel(me), account(), box && boxSettings(dialog, form), addressPanel(showAddress), src, libs, disks.panel, info, subsPanel(s, route), people,
    h("p", { className: "small quiet" }, `MyTV ${s.version}. Videos that need converting use the ${s.encoder}.`), source(),
    !tv && h("p", { className: "small quiet" }, "Do you like MyTV? ", h("a", { className: "link", href: "https://github.com/sponsors/moxas25", target: "_blank", rel: "noopener" }, "Support it on GitHub")));
  out.addEventListener("shown", () => { tick(); poll = setInterval(tick, 2000); });
  return out;
}

/** The license asks to show everyone who uses it where the code is. */
const source = () => h("p", { className: "small quiet" }, "MyTV is free software, under the AGPL. ", tv ? "The source code is on github.com/moxas25/mytv." : h("a", { className: "link", href: "https://github.com/moxas25/mytv", target: "_blank", rel: "noopener" }, "Source code"));

/** Settings that belong to the screen you are looking at, not to a person. */
function screenPanel() {
  const choice = (now, list, fn) => { const t = h("div", { className: "tabs" }, list.map(([v, l]) => h("button", { type: "button", "aria-pressed": String(v === now), onclick: e => { t.querySelectorAll("button").forEach(b => b.setAttribute("aria-pressed", String(b === e.currentTarget))); fn(v); } }, l))); return t; };
  const row = (title, text, ...kids) => h("div", { className: "row" }, h("div", null, h("b", null, title), text && h("div", { className: "small quiet" }, text)), ...kids);
  const save = async body => { try { screen = await api("screen", body); } catch (e) { toast(e.message); } const n = [...box.querySelectorAll(FOCUS)].indexOf(document.activeElement); box.replaceWith(box = build()); if (n >= 0) box.querySelectorAll(FOCUS)[n]?.focus(); };
  const flip = (title, text, on, fn) => h("div", { className: "row" }, h("label", { className: "check" }, h("input", { type: "checkbox", checked: on, onchange: e => fn(e.target.checked) }), h("span", null, title, h("span", { className: "small", style: { display: "block" } }, text))));
  const build = () => {
    const who = h("select", { "aria-label": "Starts with", style: { width: "auto" }, onchange: () => save({ start: +who.value }) }, (screen.people?.length ? screen.people : [me]).map(p => h("option", { value: p.id, selected: p.id === (screen.start ?? me.id) }, p.name)));
    return h("div", { className: "rows" },
      h("div", { className: "wide-only" }, row("Layout", "TV mode has icons on the left and is made for a remote", choice(layout(), [["top", "Menu on top"], ["tv", "TV mode"]], async v => { store.set("layout", v); applyLayout(); document.documentElement.classList.toggle("remote", remote()); await route(); main.querySelector(".wide-only [aria-pressed=true]")?.focus(); }))),
      row("When it turns on", "Live TV opens on the channel you watched last", choice(store.get("start", "home"), [["home", "Home"], ["live", "Live TV"]], v => store.set("start", v))),
      !tv && flip(phoneSized() ? "Keep me signed in" : "This is my TV", phoneSized() ? "MyTV doesn't ask for your password again on this phone. Turn this off on a phone that others use too." : "It stays signed in, also after standby or a restart. Anyone at this screen can then use your account.", isTv(), v => { store.set("stay", v); api("stay", { on: v }).catch(e => toast(e.message)); }),
      tv && me.is_admin && flip("Ask who is watching when it turns on", "Everyone picks their own name. When this is off, it starts with one person.", !!screen.ask, v => save({ ask: v })),
      tv && me.is_admin && !screen.ask && row("Starts with", screen.people?.length > 1 ? "" : "Others can be chosen here after they signed in on this screen once", who),
      tv && screen.ask && flip("Let me in without my password", `On this screen, anyone can then choose ${me.name}.`, !!screen.open, v => save({ open: v })),
      row("Subtitles", "Their size, color and background", h("button", { type: "button", className: "btn", onclick: () => lookDialog() }, icon("subs"), "Change")),
      flip("Skip the intro by itself", "MyTV finds the opening by comparing the sound of the episodes in a season. When this is off, you get a button.", store.get("autoskip", false), v => store.set("autoskip", v)),
      flip("Ask if you are still watching", "After 4 episodes in a row without anyone touching the remote, mouse or screen.", store.get("still", true), v => store.set("still", v)),
      flip("Use this screen with a remote", "Shows a keyboard on the screen when you have to type.", remote(), v => setRemote(v)));
  };
  let box = build();
  return h("section", { className: "panel" }, h("div", { className: "sec" }, h("h2", null, "This screen")), h("p", { className: "quiet", style: { "margin-bottom": "14px" } }, "Every TV, computer and phone has its own."), box);
}

function changePassword() {
  const a = h("input", { type: "password", required: true, autocomplete: "current-password" }), b = h("input", { type: "password", required: true, minLength: 6, autocomplete: "new-password" });
  dialog("Change password", form("Change password", async () => { await api("password", { current: a.value, new: b.value }); toast("Password changed"); }, h("label", null, "Current password", a), h("label", null, "New password", b)));
}
function addPerson() {
  const n = h("input", { required: true, maxLength: 40, autocomplete: "off" }), p = h("input", { type: "password", required: true, minLength: 6, autocomplete: "new-password" }), a = h("input", { type: "checkbox" });
  dialog("Add a person", form("Add person", async () => { await api("users", { name: n.value, password: p.value, is_admin: a.checked }); route(); },
    h("label", null, "Name", n), h("label", null, "Password", p, h("span", { className: "small" }, "At least 6 characters")), h("label", { className: "check" }, a, "Can change settings")));
}

/** A text box with a Browse button and a list of folders on the server. */
function folderField(start = "", look = false) {
  const path = h("input", { required: true, value: start, placeholder: "Folder on the computer that runs MyTV", spellcheck: false });
  const list = h("div", { className: "picker", hidden: true });
  const open = async p => {
    try {
      const r = await api(`folders?path=${encodeURIComponent(p)}`);
      if (r.path) path.value = r.path;
      list.hidden = false;
      list.replaceChildren(...(r.parent != null ? [h("button", { type: "button", onclick: () => open(r.parent) }, icon("up"), "Up one folder")] : []),
        ...r.folders.map(f => h("button", { type: "button", onclick: () => open(f.path) }, icon("folder"), f.name)),
        ...(r.folders.length ? [] : [h("p", { className: "small quiet", style: { padding: "12px" } }, "No folders in here. You can use this folder.")]));
      list.scrollTop = 0;
    } catch (e) { toast(e.message); }
  };
  if (look) open(start);
  return { path, parts: [h("label", null, "Folder", h("div", { className: "inline" }, path, h("button", { className: "btn", type: "button", onclick: () => open(path.value) }, "Browse"))), list] };
}

function recordFolder(now) {
  const f = folderField(now);
  dialog("Folder for recordings", form("Use this folder", async () => { await api("settings", { recordings: f.path.value }); toast("Saved"); route(); }, h("p", { className: "quiet" }, "An hour of television takes about 2 to 4 GB. What you already recorded stays where it is."), f.parts));
}

function addLibrary(kind = "movies", start = "") {
  const type = h("select", null, h("option", { value: "movies", selected: kind === "movies" }, "Films"), h("option", { value: "shows", selected: kind === "shows" }, "Shows"));
  const f = folderField(start, !!start);
  dialog("Add a folder", form("Add folder", async () => {
    await api("libraries", { name: type.value === "movies" ? "Films" : "Shows", kind: type.value, path: f.path.value });
    location.hash === "#/settings" ? route() : (location.hash = "#/settings");
  }, h("label", null, "What is in it", type),
    f.parts));
}

function addPlaylist(usb = "") {
  const name = h("input", { placeholder: "For example Belgium", maxLength: 80 });
  const url = h("input", { type: "url", placeholder: "http://…", spellcheck: false, autocapitalize: "none" });
  let file = null, path = ""; // the file of this device, or where it is on the computer that runs MyTV
  const chosen = h("p", { className: "chosen", role: "status" });
  const choose = (f, p) => { file = f; path = p; chosen.replaceChildren(icon("check"), f ? f.name : p.replace(/^.*[\\/]/, "")); url.value = ""; };
  url.addEventListener("input", () => { file = null; path = ""; chosen.replaceChildren(); });
  const files = h("input", { type: "file", hidden: true, accept: LIST_TYPES, onchange: () => { if (files.files[0]) choose(files.files[0], ""); } });
  const device = h("button", { type: "button", className: "btn", onclick: () => {
    if (navigator.userActivation && !navigator.userActivation.isActive) return void toast("The remote can't open this window. Send the file from the phone itself, or take it from a USB drive.");
    files.click();
  } }, icon("folder"), "This device");
  const host = h("input", { placeholder: "http://server:port", spellcheck: false, autocapitalize: "none" }), user = h("input", { autocomplete: "off", autocapitalize: "none" }), pass = h("input", { type: "password", autocomplete: "off" });
  const epg = h("input", { type: "url", placeholder: "Leave empty to use the one from your provider", spellcheck: false });
  const from = h("div");
  const a = h("div", { style: { display: "grid", gap: "16px" } }, h("label", null, "Playlist address", url), h("div", { className: "listfile" }, h("b", null, "Or a playlist file"), from, files, chosen));
  const b = h("div", { hidden: true, style: { display: "grid", gap: "16px" } }, h("label", null, "Server address", host), h("label", null, "Username", user), h("label", null, "Password", pass));
  let type = "m3u";
  const tabs = h("div", { className: "tabs", style: { "justify-self": "start" } }, [["m3u", "M3U playlist"], ["xtream", "Xtream login"]].map(([v, l]) => h("button", { type: "button", "aria-pressed": String(v === type), onclick: e => {
    type = v; a.hidden = v !== "m3u"; b.hidden = v === "m3u";
    tabs.querySelectorAll("button").forEach(x => x.setAttribute("aria-pressed", String(x === e.target)));
  } }, l)));
  const show = () => { ["#/settings", "#/folders"].includes(location.hash) ? route() : (location.hash = "#/settings"); };
  const d = dialog("Add IPTV", form("Add source", async () => {
    const f = type === "m3u" && !url.value && file, p = type === "m3u" && !url.value && path;
    await api("playlists", { type, name: name.value || (f || p ? listName(f ? f.name : p) : ""), path: p || "", url: type === "m3u" ? url.value : host.value, username: user.value, password: pass.value, epg_url: epg.value, content: f ? await f.text() : "" });
    show();
  }, tabs, a, b, h("label", null, "TV guide address (XMLTV)", epg), h("label", null, "Name of the folder in Live TV", name)));
  const take = p => { choose(null, p); d.querySelector(".acts .main").focus(); };
  from.replaceWith(sources(d, { device, server: take, label: "a list of channels", done: r => { d.close(); toast(`${r.name} added: ${r.added} channel${r.added === 1 ? "" : "s"}`); show(); } }));
  if (usb) pickOnServer(take, usb);
}

// ---- moving around with a remote control or the arrow keys

let beforeMini = null;
const DIR = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
let lastInPage = null;
main.addEventListener("focusin", e => { lastInPage = e.target; });
onLayout(() => { applyLayout(); if (me && main.firstChild && !document.querySelector("dialog[open]") && location.hash.slice(2).split("/")[0] === "") route(); });
const FOCUS = "a[href], button:not(:disabled):not([tabindex='-1']), input:not([tabindex='-1']), select";
document.addEventListener("keydown", e => {
  const d = DIR[e.key], from = document.activeElement, dialogs = document.querySelectorAll("dialog[open]");
  if (e.key === "Escape" && remote() && !dialogs.length && !["", "#/", "#"].includes(location.hash)) { e.preventDefault(); return window.cameFromApp() ? history.back() : void (location.hash = "#/"); }
  if (e.key === "Escape" && remote() && !dialogs.length && isMini()) { e.preventDefault(); return grow(); } // back on Home: to the video
  if (!d || e.ctrlKey || e.altKey || e.metaKey || e.shiftKey || (from.matches?.("input[type=range]") && (d[0] || !from.closest(".mixer")))) return;
  if (!remote() || editing(from)) { // with a real keyboard, these keys also work inside the fields
    if (from.matches?.("select") || (from.matches?.("input") && (d[0] || ["checkbox", "date", "time", "number"].includes(from.type)))) return;
  }
  const scope = dialogs[dialogs.length - 1] || document.querySelector("#player:not([hidden]) :is(.side, .menu)") || document;
  const nowhere = from === document.body || from === main || !from.isConnected;
  if (scope === document && isMini() && from.closest?.(".miniui")) { // the picture in the corner: the picture, pause, stop, and the other way back to the page
    const all = [...document.querySelectorAll("#player .miniui button")], n = all.indexOf(from) + (d[0] + d[1]);
    e.preventDefault();
    return (n < 0 ? beforeMini?.isConnected ? beforeMini : nav.querySelector("[aria-current]") : all[Math.min(n, all.length - 1)])?.focus({ preventScroll: true });
  }
  const to = x => {
    e.preventDefault();
    if (x.closest(".miniui")) { beforeMini = from; x = document.querySelector("#player .miniui .big"); }
    x.focus({ preventScroll: true });
    if (x.closest(".tshelf")) return x.scrollIntoView({ block: "nearest", inline: "center" });
    if (x.closest(".banner")) window.scrollTo(0, 0);
    else if (!nav.contains(x)) x.scrollIntoView(x.closest(".shelf") ? { block: "center", inline: "center" } : { block: "nearest", inline: "nearest" });
  };
  const rail = tvMode(); // then the menu is on the left, and left and right go to it
  if (rail && scope === document && from.closest?.(".trow") && d[1]) { const x = otherRow(from, d[1]); e.preventDefault(); return x && x.focus({ preventScroll: true }); }
  const first = scope === document && main.querySelector("[data-first]");
  if (first && (nowhere || (!rail && d[1] > 0 && nav.contains(from) && scrollY < 40))) return to(first); // down from the menu on top
  if (rail && scope === document && nav.contains(from) && d[0]) {
    if (d[0] < 0) return e.preventDefault();
    const was = lastInPage?.isConnected && main.contains(lastInPage) ? lastInPage : main.querySelector(".tcard");
    if (was) { e.preventDefault(); return was.focus({ preventScroll: true }); }
  }
  if (rail && scope === document && nowhere && d[0] < 0) { e.preventDefault(); return nav.querySelector("[aria-current]")?.focus(); }
  const own = x => (d[1] && x.closest(".findkeys")) || x.closest("dialog, nav, main"), row = d[0] && from.closest(".shelf");
  const a = nowhere ? { left: 0, right: 0, top: 0, bottom: 0 } : (from.closest(".chan") || from).getBoundingClientRect();
  const wideA = !nowhere && from.closest(".row, .cats > div")?.getBoundingClientRect() || a;
  const all = [...(row || scope).querySelectorAll(FOCUS)].filter(x => x !== from && x.offsetParent);
  const line = !nowhere && d[0] && from.closest(".cats > div"); // left and right stay in a row of categories
  const nearest = list => {
    let best = null, score = Infinity;
    for (const x of list) {
      if (line && list === mine && !line.contains(x)) continue;
      const b = (x.matches(".cover") ? x.parentElement : x).getBoundingClientRect();
      const ahead = d[0] > 0 ? b.left - a.right : d[0] < 0 ? a.left - b.right : d[1] > 0 ? b.top - a.bottom : a.top - b.bottom;
      const wideB = x.closest(".row, .cats > div")?.getBoundingClientRect() || b; // up and down, a whole line counts, not only the button at its end
      if (rail && d[0] < 0 && list === mine && (b.bottom <= a.top || b.top >= a.bottom)) continue; // nothing beside it: to the menu
      if (ahead < -4 || (!b.width && !b.height)) continue;
      const off = d[0] ? Math.max(0, b.top - a.bottom, a.top - b.bottom) * 6 + Math.abs(b.top - a.top) * .5 : Math.max(0, wideB.left - wideA.right, wideA.left - wideB.right) * 3 + Math.abs(b.left - a.left) * (wideB === b ? .3 : .02);
      const s = Math.max(0, ahead) + off;
      if (s < score) { score = s; best = x; }
    }
    return best;
  };
  // Left and right stay in the menu or in the page. Up and down only go to the other one from the edge.
  const mine = nowhere ? all.filter(x => !rail || !nav.contains(x)) : all.filter(x => own(x) === own(from)), crosses = rail ? d[0] : d[1];
  const others = nowhere || !crosses ? [] : [...scope.querySelectorAll(FOCUS)].filter(x => x.offsetParent && own(x) !== own(from) && !(d[1] > 0 && from.closest(".findkeys")));
  const best = nearest(mine) || (main.contains(from) && scope === document && crosses < 0 && nav.querySelector("[aria-current]")) || nearest(others);
  if (row) e.preventDefault();
  if (best) to(best.closest(".banner") && !from.closest?.(".banner") && first || best);
});

start();
