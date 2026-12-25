// When nobody touches anything: pictures from your own collection, or a dark screen after the sleep timer.
import { h, api, clock, picOf, store } from "./lib.js";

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

/** `dark`: only a dim clock, for people who fell asleep. */
export async function show(dark) {
  if (here) return;
  const time = h("div", { className: "stime num" }), name = h("div", { className: "sname wide" }), words = h("div", { className: "swords" }, time, name), pics = [h("div", { className: "spic" }), h("div", { className: "spic" })];
  const box = h("dialog", { className: "saver" + (dark ? " dark" : ""), "aria-label": "Screensaver" }, pics, words);
  let list = [], at = 0, front = 0, timer;
  const me = here = { end() { clearInterval(timer); clearInterval(ticks); here = null; box.close(); box.remove(); } };
  const tell = () => { time.textContent = clock(Date.now() / 1000); };
  const ticks = setInterval(tell, 2000);
  // The words move around, so they don't burn into the screen.
  const move = () => { words.style.left = `${6 + Math.random() * 50}%`; words.style.top = `${dark || !list.length ? 10 + Math.random() * 65 : 66 + Math.random() * 14}%`; };
  function next() {
    move();
    if (!list.length) return;
    const c = list[at++ % list.length], img = h("img", { src: picOf(c.id, "backdrop", c.pv), alt: "", className: calm.matches ? "" : at % 2 ? "in" : "out" });
    img.onload = () => { if (here !== me) return; const p = pics[front = 1 - front]; p.replaceChildren(img); p.classList.add("on"); pics[1 - front].classList.remove("on"); name.textContent = [c.title, c.year && ` ${c.year}`].filter(Boolean).join(""); };
  }
  tell();
  (document.fullscreenElement || document.body).append(box);
  box.addEventListener("cancel", e => e.preventDefault());
  box.showModal();
  if (!dark && signedIn()) list = await api("backdrops").catch(() => []);
  if (here !== me) return;
  next();
  timer = setInterval(next, dark ? 60e3 : 14e3);
}
