// The big picture at the top of Home, and rows of posters with arrows.
import { h, icon, api, toast, length, picOf } from "./lib.js";

const SHOW = 9000; // how long each title stays

export function banner(list, extra) {
  let at = 0, timer;
  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const pics = list.map((c, i) => h("div", { className: "pic" }));
  const load = i => { // only fetch a picture when it is about to be shown
    const c = list[i], src = c.backdrop ? picOf(c.id, "backdrop", c.pv) : c.kind === "show" ? `/api/items/${c.first_episode}/image/thumb` : c.thumb ? `/api/items/${c.id}/image/thumb` : null;
    if (src && !pics[i].firstChild) pics[i].append(h("img", { src, alt: "", onerror: e => e.target.remove() }));
  };
  const text = h("div", { className: "say" });
  const dots = h("div", { className: "dots" }, list.map((c, i) => h("button", { type: "button", tabIndex: -1, "aria-label": `Show ${c.title}`, onclick: () => go(i) })));
  const arrow = (ic, label, d) => h("button", { className: "round", type: "button", title: label, "aria-label": label, onclick: () => go(at + d) }, icon(ic));

  function words(c) {
    const fav = h("button", { className: "round", type: "button", title: "Favourite", "aria-label": `Favourite: ${c.title}`, "aria-pressed": String(!!c.fav), onclick: async () => {
      c.fav = !c.fav;
      fav.replaceChildren(icon("star", c.fav ? "on" : ""));
      fav.setAttribute("aria-pressed", String(!!c.fav));
      await api(`items/${c.id}/fav`, { on: !!c.fav }).catch(e => toast(e.message));
    } }, icon("star", c.fav ? "on" : ""));
    const facts = [c.rating && h("span", { className: "rate" }, icon("star", "on"), c.rating.toFixed(1)), c.year, c.kind === "show" ? `${c.episodes} episode${c.episodes === 1 ? "" : "s"}` : length(c.duration), ...c.genres.slice(0, 3)].filter(Boolean);
    return [h("h1", null, c.title), h("div", { className: "facts num" }, facts.map(f => f.nodeType ? f : h("span", null, f))), c.overview && h("p", null, c.overview),
      h("div", { className: "acts" }, h("a", { className: "btn main", "data-first": "", href: `#/watch/${c.play.id}` }, icon("play"), c.play.label), fav,
        h("a", { className: "round", href: `#/item/${c.id}`, title: "More about this", "aria-label": `More about ${c.title}` }, icon("info")))];
  }
  function go(i) {
    const inside = text.contains(document.activeElement) ? [...text.querySelectorAll("a, button")].indexOf(document.activeElement) : -1;
    at = (i + list.length) % list.length;
    load(at);
    pics.forEach((p, n) => p.classList.toggle("on", n === at));
    [...dots.children].forEach((b, n) => b.setAttribute("aria-pressed", String(n === at)));
    text.replaceChildren(...words(list[at]).filter(Boolean));
    if (inside >= 0) text.querySelectorAll("a, button")[inside]?.focus();
    clearTimeout(timer);
    if (list.length > 1 && !calm) timer = setTimeout(next, SHOW);
  }
  function next() {
    if (!el.isConnected) return; // another page is open
    if (el.matches(":hover, :focus-within") || document.hidden || scrollY > innerHeight / 2) { timer = setTimeout(next, 3000); return; } // don't change what someone is about to press
    go(at + 1);
    setTimeout(() => load((at + 1) % list.length), 1500);
  }
  const el = h("div", { className: "banner", role: "region", "aria-label": "Highlighted" }, h("div", { className: "pics" }, pics), text,
    list.length > 1 && h("div", { className: "turn" }, h("div", { className: "arrows" }, arrow("left", "Previous title", -1), arrow("right", "Next title", 1)), dots), extra);
  let x0 = null;
  el.addEventListener("touchstart", e => { x0 = e.touches[0].clientX; }, { passive: true });
  el.addEventListener("touchend", e => { const d = x0 == null ? 0 : e.changedTouches[0].clientX - x0; if (Math.abs(d) > 60) go(at + (d < 0 ? 1 : -1)); });
  go(0);
  // The first picture change waits until the page is really there.
  clearTimeout(timer);
  if (list.length > 1 && !calm) timer = setTimeout(next, SHOW);
  return el;
}

/** A heading with arrows, and under it a row that scrolls sideways. */
export function shelfRow(heading, shelf, more) {
  const push = d => shelf.scrollBy({ left: d * shelf.clientWidth * .82, behavior: "smooth" });
  const b = (ic, label, d) => h("button", { className: "round small", type: "button", tabIndex: -1, title: label, "aria-label": `${label}: ${heading}`, onclick: () => push(d) }, icon(ic));
  const left = b("left", "Back", -1), right = b("right", "Further", 1), arrows = h("div", { className: "arrows" }, left, right);
  const look = () => {
    left.disabled = shelf.scrollLeft < 8;
    right.disabled = shelf.scrollLeft > shelf.scrollWidth - shelf.clientWidth - 8;
    arrows.hidden = left.disabled && right.disabled;
  };
  shelf.addEventListener("scroll", look, { passive: true });
  new ResizeObserver(look).observe(shelf);
  return [h("div", { className: "sec" }, h("h2", null, heading), more, arrows), shelf];
}
