// Typing and choosing with a remote control: a keyboard on the screen, and lists instead of drop-downs.
import { h, icon, store, ui } from "./lib.js";
import { tvMode } from "./tvmode.js";

let onTv = false, phoned = false;
export const setTv = v => { onTv = v; };
/** Is this screen used with a remote? The TV box always; other screens when someone turns it on in Settings. */
export const remote = () => phoned || store.get("remote", onTv || tvMode());
const paint = () => { for (const n of ["remote", "phoned"]) document.documentElement.classList.toggle(n, n === "remote" ? remote() : phoned); };
/** A phone is the remote, until someone uses the mouse or the keyboard here again. */
export function setPhoned(v) {
  if (v) typedIn = clicked = null;
  if (v !== phoned) { phoned = v; paint(); }
}
for (const n of ["pointerdown", "keydown"]) document.addEventListener(n, e => { if (phoned && e.isTrusted) setPhoned(false); }, true);
export const setRemote = v => { store.set("remote", v); paint(); };

// Every page is as long as the first one, so the keys underneath stay where they are.
const PAGES = {
  abc: "abcdefghijklmnopqrstuvwxyz-_1234567890.@'&",
  sym: ".,:;!?'\"-_@&/\\()[]{}<>+=*%#|^~`´$€£¥§°©®™•",
  acc: "éèêëàâäáãåçîïíìñôöóòõøùûüúýÿßæœ¿¡ăşšžćčğłę",
  num: "1234567890",
};

/** The keys themselves. type(text), back() and clear() change the text; done() is the last key. */
export function keyboard({ type, back, clear, done, numbers }) {
  let page = numbers ? "num" : "abc", big = false;
  const key = (label, fn, cls = "", name) => h("button", { type: "button", className: "key " + cls, "aria-label": name, onclick: fn }, label);
  const wide = (pic, label, fn, name) => h("button", { type: "button", className: "key pill", "aria-label": name, onclick: fn }, pic && icon(pic), h("span", null, label));
  const letters = h("div", { className: "keygrid" });
  const paint = () => {
    letters.replaceChildren(...[...PAGES[page]].map((c, i) => { const x = big ? c.toLocaleUpperCase() : c; return key(x, () => type(x), (/\d/.test(c) ? "digit" : "") + (i >= 28 && i < 35 ? " apart" : "")); }));
    shift.setAttribute("aria-pressed", String(big));
    sym.lastChild.textContent = page === "sym" ? "abc" : "#+=";
    acc.lastChild.textContent = page === "acc" ? "abc" : "éàü";
  };
  const go = p => { page = page === p ? "abc" : p; paint(); };
  const shift = wide("caps", "Caps", () => { big = !big; paint(); }, "Capital letters"), sym = wide("", "", () => go("sym"), "Signs"), acc = wide("", "", () => go("acc"), "Letters with accents");
  const del = wide("del", "Delete", back, "Delete the last letter"), empty = wide("x", "Clear", clear);
  const grid = h("div", { className: "keys" + (numbers ? " few" : "") }, letters,
    numbers ? h("div", { className: "keyrow" }, del, empty) : [h("div", { className: "keyrow" }, wide("space", "Space", () => type(" ")), del), h("div", { className: "keyrow" }, shift, sym, acc, empty)],
    done && h("button", { type: "button", className: "key pill main", onclick: done }, "Done"));
  paint();
  // A real keyboard still works while a key on the screen has the focus.
  grid.addEventListener("keydown", e => {
    if (e.ctrlKey || e.altKey || e.metaKey) return;
    if (e.key === "Backspace") { e.preventDefault(); e.stopPropagation(); back(); } else if (e.key.length === 1 && (e.key !== " " || !remote())) { e.preventDefault(); e.stopPropagation(); type(e.key); }
  });
  grid.addEventListener("paste", e => { const t = pasted(e); if (t) type(t); });
  return grid;
}
/** What someone pastes with Ctrl+V, on one line. */
function pasted(e) {
  const t = e.defaultPrevented ? "" : (e.clipboardData?.getData("text") || "").replace(/\s*[\r\n]+\s*/g, " ").trim();
  if (t) e.preventDefault();
  return t;
}

const TEXT = ["text", "search", "url", "password", "number", "email", "tel"];
const nameOf = el => el.getAttribute("aria-label") || el.placeholder || [...(el.closest("label")?.childNodes || [])].find(n => n.nodeType === 3)?.textContent.trim() || "Text";
const labelOf = el => [...(el.closest("label")?.childNodes || [])].find(n => n.nodeType === 3)?.textContent.trim() || nameOf(el);

function onward(el) {
  const all = [...(el.closest("form, dialog, main")?.querySelectorAll("input:not([data-skip]), select, button.main") || [])].filter(x => x.offsetParent && !x.disabled);
  (all[all.indexOf(el) + 1] || el).focus();
}
const put = (el, value) => { el.value = value; for (const n of ["input", "change"]) el.dispatchEvent(new Event(n, { bubbles: true })); };

// The text that someone is typing now, so that a phone can type it too. `asked`: someone pressed OK on the field, and did not just pass it.
let field = null, fields = 0;
export function typing() {
  if (field) return field;
  const at = document.activeElement;
  if (textual(at) && at.type !== "search" && !at.closest(".findbox")) { // someone stands on a field: the phone can fill it right away
    at.typingId ||= ++fields;
    return { id: at.typingId, label: labelOf(at), secret: at.type === "password", numbers: at.type === "number" || at.inputMode === "numeric", get: () => at.value, set: v => put(at, at.maxLength > 0 ? v.slice(0, at.maxLength) : v), done: () => onward(at) };
  }
  const q = document.querySelector(".findbox input, main input[type=search]");
  if (!q || q.offsetParent === null || document.querySelector("dialog[open], #player:not([hidden])")) return null;
  q.typingId ||= ++fields;
  return { id: q.typingId, label: q.getAttribute("aria-label") || "Search", live: true, get: () => q.value, set: v => { if (v !== q.value) { q.value = v; q.dispatchEvent(new Event("input", { bubbles: true })); } }, done: () => {} };
}

const textual = el => !!el?.matches?.("input") && TEXT.includes(el.type) && !el.readOnly && !el.disabled && el.offsetParent !== null;
/** The phone opened its keyboard: go to a field to type in. False when there is none here. */
export function toField() {
  if (typing()) return true;
  const d = [...document.querySelectorAll("dialog[open]")].at(-1), el = [...((d || document.querySelector("#main .gate"))?.querySelectorAll("input") || [])].find(textual);
  el?.focus();
  return !!el;
}

function typeIn(el) {
  let text = el.value, open = el.type !== "password";
  const max = el.maxLength > 0 ? el.maxLength : 2000;
  const line = h("div", { className: "typed", "aria-live": "polite" });
  const show = () => { line.replaceChildren(h("span", null, text ? (open ? text : "•".repeat(text.length)) : h("i", null, el.placeholder || "")), h("b")); line.scrollLeft = 1e6; };
  const add = c => { text = (text + c).slice(0, max); show(); };
  const done = () => { put(el, text); d.close(); onward(el); };
  const d = ui.dialog(labelOf(el), line, el.type === "password" && h("button", { type: "button", className: "link", onclick: e => { open = !open; e.target.textContent = open ? "Hide the password" : "Show the password"; show(); } }, "Show the password"),
    keyboard({ numbers: el.type === "number" || el.inputMode === "numeric", type: add, back: () => { text = [...text].slice(0, -1).join(""); show(); }, clear: () => { text = ""; show(); }, done }));
  d.classList.add("typing");
  const paste = e => { const t = pasted(e); if (t) add(t); }; // also when no key has the focus
  document.addEventListener("paste", paste);
  const mine = field = { asked: true, id: ++fields, label: labelOf(el), secret: el.type === "password", numbers: el.type === "number" || el.inputMode === "numeric", get: () => text, set: v => { text = v.slice(0, max); show(); }, done };
  d.addEventListener("close", () => { document.removeEventListener("paste", paste); if (field === mine) field = null; });
  show();
  d.querySelector(".keygrid .key").focus();
}

function pick(el, options) {
  const d = ui.dialog(labelOf(el), h("div", { className: "picker" }, options.map(o => h("button", { type: "button", "aria-pressed": String(o.value === el.value), onclick: () => { put(el, o.value); d.close(); el.isConnected && el.focus(); } }, o.label))));
  const on = d.querySelector("[aria-pressed=true]") || d.querySelector(".picker button");
  on?.focus();
  on?.scrollIntoView({ block: "center" });
}
const two = n => String(n).padStart(2, "0");
const days = () => Array.from({ length: 15 }, (_, i) => { const d = new Date(); d.setDate(d.getDate() + i); return { value: `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}`, label: i ? d.toLocaleDateString([], { weekday: "long", day: "numeric", month: "long" }) : "Today" }; });
const times = now => [...new Set([now, ...Array.from({ length: 288 }, (_, i) => `${two(i / 12 | 0)}:${two(i % 12 * 5)}`)])].filter(Boolean).sort().map(t => ({ value: t, label: t }));

function open(el) {
  if (el.matches("select")) return pick(el, [...el.options].map(o => ({ value: o.value, label: o.textContent })));
  if (el.type === "date") return pick(el, days());
  if (el.type === "time") return pick(el, times(el.value));
  typeIn(el);
}
const opens = el => el.matches?.("select") || (el.matches?.("input") && !el.readOnly && !el.dataset.inline && [...TEXT, "date", "time"].includes(el.type));

let typedIn = null, clicked = null; // someone with a real keyboard: then Enter just sends the form
export const editing = el => el === typedIn || el === clicked;
document.addEventListener("input", e => { if (e.isTrusted) typedIn = e.target; });
document.addEventListener("focusin", e => { if (e.target !== typedIn) typedIn = null; if (e.target !== clicked) clicked = null; });
document.addEventListener("keydown", e => {
  if (e.key !== "Enter" || !remote() || !opens(e.target) || e.target === typedIn) return;
  e.preventDefault(); e.stopPropagation();
  open(e.target);
}, true);
// Someone with a mouse has a real keyboard too, and wants to paste: then a field is just a field. Not on the TV box.
document.addEventListener("mousedown", e => { if (!onTv && opens(e.target)) clicked = e.target; else if (onTv && remote() && opens(e.target)) { e.preventDefault(); e.target.focus(); open(e.target); } }, true);
