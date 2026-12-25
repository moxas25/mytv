// Full screen, for the whole page. That way it stays while you go from a film back to Home.
const root = document.documentElement;
const kiosk = matchMedia("(display-mode: fullscreen)"); // F11, or the TV box
let tv = false, nudge = async () => false, later = false;
export const full = { mine: false }; // the player asked for it, so it goes away together with the film
export const setFullTv = v => { tv = v; };
/** `fn("wake" | "f11")` lets the program on this computer press a key, and tells whether it could. */
export const setNudge = fn => { nudge = fn; };
export const isFull = () => tv || !!document.fullscreenElement || kiosk.matches;
export const waitsForClick = () => later;

const changed = () => {
  if (!document.fullscreenElement) full.mine = false;
  if (isFull()) later = false;
  window.dispatchEvent(new Event("fullchange"));
};
document.addEventListener("fullscreenchange", changed);
kiosk.addEventListener("change", changed);

const pause = ms => new Promise(r => setTimeout(r, ms));
const ask = () => root.requestFullscreen ? root.requestFullscreen().then(() => true, () => false) : Promise.resolve(false);

/** A browser wants a real key or click first. When there was none, the program on this computer presses a key; else the next click does it. */
export async function goFull() {
  if (isFull() || await ask()) return true;
  if (await nudge("wake").catch(() => false)) {
    await pause(120);
    if (await ask()) return true;
    if (await nudge("f11").catch(() => false)) { await pause(700); if (isFull()) return true; }
  }
  later = true;
  window.dispatchEvent(new Event("fullchange"));
  return false;
}
export async function leaveFull() {
  later = false;
  if (tv) return false;
  if (document.fullscreenElement) { await document.exitFullscreen().catch(() => {}); await pause(250); }
  if (kiosk.matches && !document.fullscreenElement) await nudge("f11").catch(() => false); // someone pressed F11, and only that key ends it
  return !isFull();
}
for (const n of ["click", "keydown"]) document.addEventListener(n, e => { 
  if (!later || !e.isTrusted || e.key === "Escape") return;
  later = false;
  ask();
  if (n === "click" && e.target.closest?.("#player") && !e.target.closest("button, input")) { e.preventDefault(); e.stopPropagation(); } // it was for full screen, not to pause
}, true);
