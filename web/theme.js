// Colors of the app. Someone picks a background and an accent; everything else is worked out from those two.
import { h, icon, api, toast, store } from "./lib.js";

const THEMES = [["Night", ""], ["Black", "#000000,#ffd23f"], ["Violet", "#120a24,#b974ff"], ["Red", "#141414,#f0383b"], ["Ocean", "#06222e,#36c9e0"], ["Forest", "#0e211a,#7ddf9a"],
  ["Sunset", "#2a1420,#ff8a5c"], ["Rose", "#2a0f22,#ff7ab8"], ["Daylight", "#f1f3f9,#3854d6"], ["Mint", "#e4f3ed,#0c7a58"]];
const NORMAL = "#1b2447,#ffd23f";
const BACKS = ["#000000", "#16181d", "#1b2447", "#0b1f3a", "#120a24", "#2a0f22", "#2b0f12", "#2a1420", "#241a0e", "#0e211a", "#06222e", "#33373f", "#f1f3f9", "#ffffff"];
const ACCENTS = ["#ffd23f", "#ffab2e", "#ff8a5c", "#f0383b", "#ff7ab8", "#b974ff", "#7d8cff", "#3f8cff", "#36c9e0", "#3ddbb0", "#7ddf9a", "#b8e04a", "#ffffff", "#3854d6"];

const rgb = x => [1, 3, 5].map(i => parseInt(x.slice(i, i + 2), 16) / 255);
const light = x => { const [r, g, b] = rgb(x).map(c => c <= .03928 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4); return .2126 * r + .7152 * g + .0722 * b; };
const contrast = (a, b) => { const [x, y] = [light(a), light(b)].sort((p, q) => q - p); return (x + .05) / (y + .05); };
function hsl(x) {
  const [r, g, b] = rgb(x), max = Math.max(r, g, b), min = Math.min(r, g, b), l = (max + min) / 2, d = max - min;
  if (!d) return [0, 0, l];
  return [(max === r ? (g - b) / d + (g < b ? 6 : 0) : max === g ? (b - r) / d + 2 : (r - g) / d + 4) * 60, d / (1 - Math.abs(2 * l - 1)), l];
}
function hex(hue, s, l) {
  s = Math.max(0, Math.min(1, s)); l = Math.max(0, Math.min(1, l));
  const f = n => { const k = (n + hue / 30) % 12, c = l - s * Math.min(l, 1 - l) * Math.max(-1, Math.min(k - 3, 9 - k, 1)); return Math.round(c * 255).toString(16).padStart(2, "0"); };
  return `#${f(0)}${f(8)}${f(4)}`;
}

export function colors(theme) {
  let [back, accent] = theme.split(",");
  let [hue, s, l] = hsl(back);
  const dark = light(back) < .3, paper = dark ? hex(hue, Math.min(s, .5) * .6, .97) : hex(hue, Math.min(s, .6), .11);
  const step = n => hex(hue, s * (1 - .06 * n), dark ? l + .073 * n : l - .05 * n);
  // A color in between is hard to read on: go darker or lighter until text stands out everywhere.
  while (contrast(paper, step(2)) < 4.6 && l > 0 && l < 1) l += dark ? -.01 : .01;
  back = hex(hue, s, l);
  let hl = dark ? .79 : .34, haze = "";
  do haze = hex(hue, Math.min(s, dark ? .45 : .35), hl); while (contrast(haze, step(2)) < 4.6 && (hl += dark ? .02 : -.02) > .1 && hl < .97);
  let [ah, as, al] = hsl(accent);
  while (contrast(accent, back) < 2.6 && (dark ? al < .98 : al > .02)) { al += dark ? .02 : -.02; accent = hex(ah, as, al); }
  return { night: back, dusk: step(1), "dusk-2": step(2), line: dark ? step(3) : hex(hue, s * .5, l - .24), paper, haze,
    lamp: accent, "lamp-2": hex(ah, as, al + (al > .85 ? -.08 : .08)), "on-lamp": contrast("#11131c", accent) >= contrast("#ffffff", accent) ? "#11131c" : "#ffffff",
    warn: dark ? "#ffb4ac" : "#a4201b", scheme: dark ? "dark" : "light" };
}

export function applyTheme(theme) {
  const st = document.documentElement.style, c = colors(theme || NORMAL);
  for (const [k, v] of Object.entries(c)) if (k === "scheme") st.colorScheme = v; else theme ? st.setProperty(`--${k}`, v) : st.removeProperty(`--${k}`);
  document.querySelector("meta[name=theme-color]").content = c.night;
  store.set("theme", theme || "");
}
applyTheme(store.get("theme", "")); // at once, so the page does not start in other colors

/** The part of Settings. */
export function themePanel(me) {
  let now = me.theme || "";
  const box = h("div", { style: { display: "grid", gap: "18px" } });
  let timer;
  const set = theme => {
    now = me.theme = theme;
    applyTheme(theme);
    paint();
    clearTimeout(timer);
    timer = setTimeout(() => api("me/look", { theme }).catch(e => toast(e.message)), 400);
  };
  const parts = () => (now || NORMAL).split(",");
  const dot = (color, on, label, fn) => h("button", { type: "button", className: "dot", style: { "--d": color }, "aria-label": label, title: label, "aria-pressed": String(on), "data-k": label, onclick: fn }, icon("check"));
  const any = (label, i) => { const el = h("input", { type: "color", value: parts()[i], "aria-label": label, title: "Any color", onchange: () => { const p = parts(); p[i] = el.value; set(p.join(",")); } }); return el; };
  function paint() {
    const focus = document.activeElement?.dataset?.k, p = parts();
    box.replaceChildren(
      h("div", { className: "themes" }, THEMES.map(([n, t]) => {
        const [b, a] = (t || NORMAL).split(",");
        return h("button", { type: "button", className: "theme", "aria-pressed": String(t === now), "data-k": n, onclick: () => set(t) }, h("span", { className: "sample", style: { "--b": b, "--a": a } }), n);
      })),
      h("div", null, h("b", { className: "small" }, "Background"), h("div", { className: "dotrow" }, BACKS.map(c => dot(c, p[0] === c, `Background ${c}`, () => set(`${c},${p[1]}`))), any("Any background color", 0))),
      h("div", null, h("b", { className: "small" }, "Accent"), h("div", { className: "dotrow" }, ACCENTS.map(c => dot(c, p[1] === c, `Accent ${c}`, () => set(`${p[0]},${c}`))), any("Any accent color", 1))));
    if (focus) [...box.querySelectorAll("button")].find(b => b.dataset.k === focus)?.focus({ preventScroll: true });
  }
  paint();
  return h("section", { className: "panel" }, h("div", { className: "sec" }, h("h2", null, "Colors")), h("p", { className: "quiet", style: { "margin-bottom": "14px" } }, "Only for you, on every screen where you sign in."), box);
}
