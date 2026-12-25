// The watchlist, and collections that people put together themselves.
import { h, icon, api, picOf, toast, ui } from "./lib.js";

/** Four posters in one picture. */
const mosaic = c => h("div", { className: "mosaic" + (c.items.length < 4 ? " one" : "") }, c.items.slice(0, c.items.length < 4 ? 1 : 4).map(i => {
  const src = i.poster ? picOf(i.id, "poster", i.pv) : i.backdrop ? picOf(i.id, "backdrop", i.pv, "&small=1") : i.thumb ? picOf(i.id, "thumb", i.pv) : i.first_episode ? picOf(i.first_episode, "thumb") : null;
  return src && h("img", { src, alt: "", loading: "lazy", onerror: e => e.target.remove() });
}), !c.items.length && icon("stack"));
const many = n => `${n} title${n === 1 ? "" : "s"}`;
export const collectionCard = c => h("a", { className: "card", href: `#/collection/${c.id}` }, h("div", { className: "art" }, mosaic(c)), h("div", { className: "name clip" }, c.name), h("div", { className: "small quiet" }, many(c.count)));

export function newCollection(item, done) {
  const name = h("input", { required: true, maxLength: 80, placeholder: "For example Ramadan evenings" });
  ui.dialog("New collection", ui.form("Make collection", async () => { const r = await api("collections", { name: name.value, item }); done(r.id, name.value.trim()); }, h("label", null, "Name", name)));
  name.focus();
}

/** Which collections a film is in. */
export async function addTo(d) {
  const all = (await api(`collections?item=${d.id}`)).filter(c => c.mine);
  if (!all.length) return newCollection(d.id, (_id, name) => toast(`Added to ${name}`));
  const box = ui.dialog("Add to a collection", h("div", { className: "rows" }, all.map(c => h("div", { className: "row" }, h("label", { className: "check" },
    h("input", { type: "checkbox", checked: c.has, onchange: async e => { const x = e.target; try { await api(`collections/${c.id}/items`, { items: [d.id], on: x.checked }); } catch (err) { x.checked = !x.checked; toast(err.message); } } }),
    h("span", null, c.name, h("span", { className: "small", style: { display: "block" } }, many(c.count))))))),
  h("div", { className: "acts", style: { "margin-top": "18px" } }, h("button", { type: "button", className: "btn", onclick: () => { box.close(); newCollection(d.id, (_id, name) => toast(`Added to ${name}`)); } }, icon("plus"), "New collection"), h("button", { type: "button", className: "btn main", onclick: () => box.close() }, "Done")));
}

export async function collectionPage(id, { card, again }) {
  const c = await api(`collections/${id}`);
  const order = h("select", { "aria-label": "Sort by", onchange: async () => { await api(`collections/${id}`, { sort: order.value }).catch(e => toast(e.message)); again(); } },
    [["added", "In the order I added them"], ["year", "By year"], ["title", "By title"]].map(([v, l]) => h("option", { value: v, selected: v === c.sort }, l)));
  const rename = () => {
    const name = h("input", { value: c.name, required: true, maxLength: 80 });
    ui.dialog("Rename collection", ui.form("Save name", async () => { await api(`collections/${id}`, { name: name.value }); again(); }, h("label", null, "Name", name)));
  };
  const remove = () => ui.confirmBox(`Remove ${c.name}?`, "Only the collection goes away. The films and shows stay.", "Remove collection", async () => { await api(`collections/${id}`, undefined, "DELETE"); location.hash = "#/library?show=collections"; });
  return h("div", null, h("div", { className: "head full" }, h("h1", null, c.name), c.mine && c.items.length > 1 && order),
    c.mine && h("div", { className: "acts", style: { "margin-bottom": "24px" } }, h("button", { type: "button", className: "btn main", "data-first": "", onclick: () => choose(c, again) }, icon("plus"), "Add films and shows"),
      h("button", { type: "button", className: "btn", onclick: rename }, icon("pen"), "Rename"), h("button", { type: "button", className: "btn", onclick: remove }, icon("x"), "Remove")),
    h("div", { className: "wall" }, c.items.map(i => card(i))), !c.items.length && h("p", { className: "quiet" }, "Nothing in this collection yet."));
}

/** Tick everything that belongs in it. */
async function choose(c, again) {
  const all = await api("browse/all?sort=title"), on = new Set(c.items.map(i => i.id)), was = new Set(on);
  const list = h("div", { className: "rows choose" }), count = h("span", { className: "small quiet" });
  const find = h("input", { type: "search", placeholder: "Search", "aria-label": "Search in your films and shows", oninput: () => paint() });
  const tell = () => { count.textContent = `${on.size} chosen`; };
  const paint = () => {
    const q = find.value.trim().toLowerCase(), some = all.filter(i => !q || i.title.toLowerCase().includes(q));
    list.replaceChildren(...some.map(i => h("label", { className: "check row" }, h("input", { type: "checkbox", checked: on.has(i.id), onchange: e => { e.target.checked ? on.add(i.id) : on.delete(i.id); tell(); } }),
      h("span", null, i.title, h("span", { className: "small", style: { display: "block" } }, [i.kind === "show" ? "Show" : "Film", i.year].filter(Boolean).join(", "))))));
    if (!some.length) list.append(h("p", { className: "quiet" }, "Nothing found."));
  };
  const d = ui.dialog(`Add to ${c.name}`, find, list, h("div", { className: "acts", style: { "margin-top": "16px", "align-items": "center" } }, count, h("button", { type: "button", className: "btn", onclick: () => d.close() }, "Cancel"),
    h("button", { type: "button", className: "btn main", onclick: async () => {
      const more = [...on].filter(i => !was.has(i)), less = [...was].filter(i => !on.has(i));
      try {
        if (more.length) await api(`collections/${c.id}/items`, { items: more, on: true });
        if (less.length) await api(`collections/${c.id}/items`, { items: less, on: false });
        d.close(); again();
      } catch (e) { toast(e.message); }
    } }, "Save")));
  d.classList.add("choosing");
  paint(); tell();
}
