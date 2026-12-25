// TV mode: icons on the left, rows below, and above them the film that is selected.
import { h, icon, api, length, clock, logo, flag, store, picOf } from "./lib.js";
import { ago } from "./history.js";

const wide = matchMedia("(min-width: 801px)");
export const layout = () => store.get("layout", "top");
export const tvMode = () => layout() === "tv" && wide.matches;
export function applyLayout() { document.documentElement.classList.toggle("tvmode", tvMode()); }
export const onLayout = fn => wide.addEventListener("change", fn);

const details = new Map(); // descriptions, once fetched
const lately = {};         // the selected card of each row, for up and down

function picture(c) {
  const img = (id, which) => `/api/items/${id}/image/${which}`;
  if (c.kind === "episode" || c.kind === "recording" || c.kind === "shared") return c.thumb ? img(c.id, "thumb") : null;
  return c.backdrop ? picOf(c.id, "backdrop", c.pv, "&small=1") : c.thumb ? img(c.id, "thumb") : c.kind === "show" && c.first_episode ? img(c.first_episode, "thumb") : null;
}
const large = c => c.backdrop ? picOf(c.id, "backdrop", c.pv) : c.show_backdrop ? picOf(c.parent_id, "backdrop", c.show_pv) : picture(c);
const nameOf = c => c.kind === "episode" ? c.show_title : c.title;

function filmCard(c, resume) {
  const src = picture(c), text = h("span", { className: "ttl" }, nameOf(c), c.kind === "episode" && h("small", { className: "num" }, `S${c.season} E${c.episode}`));
  const mark = c.logo && c.backdrop && h("img", { className: "mark", src: picOf(c.id, "logo", c.pv), alt: c.title, loading: "lazy", onerror: e => e.target.replaceWith(text) });
  return h("a", { className: "tcard", href: resume ? `#/watch/${c.id}` : `#/item/${c.id}`, "aria-label": nameOf(c) }, src && h("img", { src, alt: "", loading: "lazy", onerror: e => e.target.remove() }), mark || text,
    c.position > 0 && c.duration > 0 && h("i", { className: "bar", style: { width: Math.min(100, c.position / c.duration * 100) + "%" } }), c.watched > 0 ? h("span", { className: "seen" }, icon("check")) : c.fresh > 0 && h("span", { className: "seen new" }, (c.count || c.kind === "show") && Math.max(c.count || 0, c.fresh) > 1 ? `${Math.max(c.count || 0, c.fresh)} new` : "New"));
}
function channelCard(c) {
  const t = Date.now() / 1000;
  return h("a", { className: "tcard chan-card", href: `#/channel/${c.id}`, "aria-label": `Watch ${c.name}` }, logo(c), h("span", { className: "ttl" }, c.now?.title || c.name, h("small", null, c.name)),
    c.now && h("i", { className: "bar", style: { width: Math.min(100, (t - c.now.start) / (c.now.stop - c.now.start) * 100) + "%" } }));
}

export function tvHome(d) {
  const back = [h("div", { className: "tpic" }), h("div", { className: "tpic" })], say = h("div", { className: "tsay" });
  let front = 0, shown = null, timer;
  function show(c, channel) {
    if (shown === c) return;
    shown = c;
    clearTimeout(timer);
    const fact = (...x) => h("div", { className: "facts num" }, x.filter(Boolean).map(f => f.nodeType ? f : h("span", null, f)));
    const paint = overview => say.replaceChildren(...(channel ? [h("h1", null, c.now?.title || c.name), fact(h("span", null, flag(c.flag), c.name), c.now && `${clock(c.now.start)} to ${clock(c.now.stop)}`, c.next && `Then: ${c.next.title}`), c.now?.descr && h("p", null, c.now.descr)]
      : [c.logo ? h("img", { className: "biglogo", src: picOf(c.id, "logo", c.pv), alt: c.title, onerror: e => e.target.replaceWith(h("h1", null, c.title)) }) : h("h1", null, nameOf(c)),
        fact(c.rating && h("span", { className: "rate" }, icon("star", "on"), c.rating.toFixed(1)), c.kind === "episode" && `Season ${c.season}, episode ${c.episode}: ${c.title}`, c.year, c.kind === "show" ? `${c.episodes} episode${c.episodes === 1 ? "" : "s"}` : c.position > 0 ? `${length(c.duration - c.position)} left`  : length(c.duration), c.why ? c.why === "resume" ? `Watched ${ago(c.seen_at)}` : c.why === "new" ? "New episode" : "Next episode" : c.genres?.slice(0, 2).join(", ")),
        overview && h("p", null, overview)]).filter(Boolean));
    paint(details.get(c.id));
    // Wait a moment with the big picture and the text: someone may just be passing by.
    timer = setTimeout(async () => {
      const src = channel ? null : large(c), next = back[front = 1 - front];
      next.replaceChildren(...(src ? [h("img", { src, alt: "", onerror: e => e.target.remove() })] : []));
      next.classList.add("on");
      back[1 - front].classList.remove("on");
      if (!channel && !details.has(c.id)) {
        const full = await api(`items/${c.id}`).catch(() => ({}));
        details.set(c.id, full.overview || "");
        if (shown === c && full.overview) paint(full.overview);
      }
    }, 160);
  }
  const rows = h("div", { className: "trows" });
  function row(name, list, make, channel) {
    if (!list?.length) return;
    const shelf = h("div", { className: "shelf tshelf" }), el = h("section", { className: "trow", "data-row": name }, h("h2", null, name), shelf);
    for (const c of list) {
      const card = make(c);
      const on = () => { rows.querySelectorAll(".trow.on, .tcard.on").forEach(x => x.classList.remove("on")); el.classList.add("on"); card.classList.add("on"); show(c, channel); };
      card.addEventListener("focus", () => { on(); lately[name] = card; el.scrollIntoView({ block: "start", behavior: "smooth" }); });
      card.addEventListener("mousemove", () => { if (!card.classList.contains("on")) on(); });
      shelf.append(card);
    }
    rows.append(el);
  }
  const added = [...d.movies, ...d.shows].sort((a, b) => b.added - a.added || b.id - a.id).slice(0, 24);
  row("Continue watching", d.continue, c => filmCard(c, true));
  row("Your watchlist", d.watchlist, c => filmCard(c));
  row("New episodes", d.new, c => filmCard(c, true));
  row("New in your collection", added, c => filmCard(c));
  row("On now", d.channels, channelCard, true);
  row("Your favourites", d.favs, c => filmCard(c));
  for (const s of d.collections || []) row(s.name, s.items, c => filmCard(c));
  if (d.movies.length && d.shows.length) { row("Films", d.movies, c => filmCard(c)); row("Shows", d.shows, c => filmCard(c)); }
  for (const g of d.genres) row(g.name, g.items, c => filmCard(c));
  row("Recorded", d.recordings, c => filmCard(c, true));
  const out = h("div", { className: "tvhome", "data-title": "Home" }, h("div", { className: "tstage" }, back, say), rows);
  out.addEventListener("shown", () => rows.querySelector(".tcard")?.focus({ preventScroll: true }));
  return rows.children.length ? out : null;
}

/** Up and down between rows: back to the card you had there. */
export function otherRow(from, d) {
  const row = from.closest(".trow"), to = d > 0 ? row.nextElementSibling : row.previousElementSibling;
  if (!to) return null;
  const was = lately[to.dataset.row];
  return was && to.contains(was) ? was : to.querySelector(".tcard");
}
