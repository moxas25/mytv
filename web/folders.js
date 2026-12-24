// The Folders tab (one folder for every IPTV list in Settings) and the Categories tab (the groups inside them).
// Both can have a flag, which their channels take over.
import { h, icon, api, toast, store, flag, ui } from "./lib.js";

let names = null; // code -> name in the language of the browser, plus words to search on
async function countries() {
  if (names) return names;
  const codes = await api("flags"), dn = l => { try { return new Intl.DisplayNames([l], { type: "region" }); } catch { return null; } };
  const mine = dn(navigator.language), en = dn("en"), nl = dn("nl");
  const extra = { arab: "Arabic", eu: "European Union", un: "United Nations", "iq-kr": "Kurdistan", "gb-eng": "England", "gb-sct": "Scotland", "gb-wls": "Wales", "gb-nir": "Northern Ireland", "es-ct": "Catalonia", "es-ga": "Galicia", "es-pv": "Basque Country" };
  const more = { arab: "arabisch", nl: "holland", gb: "engeland england verenigd koninkrijk", us: "amerika america", "iq-kr": "koerdisch kurdish", "gb-sct": "schotland", "gb-eng": "engeland" };
  const get = (d, c) => { try { return d?.of(c.toUpperCase()) || ""; } catch { return ""; } };
  names = codes.map(c => ({ code: c, name: extra[c] || get(mine, c) || get(en, c) || c, words: [c, extra[c], more[c], get(mine, c), get(en, c), get(nl, c)].filter(Boolean).join("|").toLowerCase() }))
    .sort((a, b) => a.name.localeCompare(b.name));
  return names;
}

async function pickFlag(kind, folder, done) {
  const all = await countries();
  const grid = h("div", { className: "flags" }), q = h("input", { type: "search", placeholder: "Find a country", "aria-label": "Find a country", oninput: () => paint() });
  const set = async code => { try { await api(`live/${kind}/flag`, { [folder.id ? "id" : "name"]: folder.id || folder.name, flag: code }); d.close(); done(); } catch (e) { toast(e.message); } };
  function paint() {
    const t = q.value.trim().toLowerCase();
    const first = c => `|${c.words}`.includes(`|${t}`) ? 0 : 1; // names that start with it come before names that contain it
    grid.replaceChildren(...all.filter(c => !t || c.words.includes(t)).sort((a, b) => t ? first(a) - first(b) : 0).map(c => h("button", { type: "button", "aria-pressed": String(c.code === folder.flag), onclick: () => set(c.code) }, flag(c.code), h("span", { className: "clip" }, c.name))));
  }
  const d = ui.dialog(`Flag for ${folder.name}`, h("div", { style: { display: "grid", gap: "14px" } }, q, grid, h("div", { className: "acts" }, folder.flag && h("button", { className: "btn", type: "button", onclick: () => set(null) }, "No flag"), h("button", { className: "btn", type: "button", onclick: () => d.close() }, "Close"))));
  paint();
  q.focus();
}

export function rename(folder, done) {
  const name = h("input", { value: folder.name, required: true, maxLength: 80 });
  ui.dialog("Rename folder", ui.form("Save", async () => { await api(`playlists/${folder.id}/name`, { name: name.value }); done(); }, h("label", null, "Name", name)));
  name.select();
}

/** kind is "folders" or "groups" (the categories). */
export async function foldersPage({ kind, tabs, me, empty, add }) {
  const mine = kind === "folders", word = mine ? "folder" : "category", words = mine ? "folders" : "categories";
  let list = await api(`live/${kind}`);
  if (!list.length) return empty();
  const grid = h("div", { className: "folders" }), none = h("p", { className: "quiet" });
  const find = h("input", { type: "search", placeholder: `Find a ${word}`, "aria-label": `Find a ${word}`, oninput: () => paint() });
  const suggest = h("button", { className: "btn", type: "button", onclick: async () => {
    try { const r = await api(`live/${kind}/flags`, {}); toast(r.filled ? `${r.filled} ${r.filled === 1 ? word : words} got a flag` : `No other ${word} names a country. Press the flag on a ${word} to choose one.`); reload(); } catch (e) { toast(e.message); }
  } }, icon("flag"), "Add flags by name");
  const reload = async () => { list = await api(`live/${kind}`); paint(); };
  const open = (folder, group) => { store.set("folder", folder); store.set("group", group); location.hash = "#/live"; };
  const tile = (face, name, sub, go, ...tools) => h("div", { className: "folder" }, h("button", { className: "open", type: "button", onclick: go }, h("span", { className: "face" }, face), h("span", null, h("b", { className: "clip", title: name }, name), sub && h("span", { className: "small quiet num" }, sub))), ...tools);
  function paint() {
    const t = find.value.trim().toLowerCase(), show = list.filter(g => g.name.toLowerCase().includes(t));
    find.hidden = list.length < 7;
    suggest.hidden = !me.is_admin || !list.some(g => !g.flag);
    none.textContent = show.length ? "" : `No ${word} with this name.`;
    grid.replaceChildren(...(t || mine ? [] : [tile(icon("star", "on"), "Favourites", "", () => open("", "*"))]),
      ...show.map(g => tile(flag(g.flag) || icon("folder"), g.name, `${g.count} channel${g.count === 1 ? "" : "s"}`, () => mine ? open(String(g.id), "") : open("", g.name),
        me.is_admin && mine && h("button", { className: "tool", type: "button", title: "Rename", "aria-label": `Rename ${g.name}`, onclick: () => rename(g, reload) }, icon("edit")),
        me.is_admin && h("button", { className: "tool", type: "button", title: "Choose a flag", "aria-label": `Choose a flag for ${g.name}`, onclick: () => pickFlag(kind, g, reload) }, icon("flag")))));
  }
  paint();
  return h("div", null, h("div", { className: "head full" }, h("h1", null, mine ? "Folders" : "Categories"), tabs), h("div", { className: "tools-row" }, find, suggest, me.is_admin && mine && h("button", { className: "btn", type: "button", onclick: add }, icon("plus"), "Add IPTV")), grid, none);
}
