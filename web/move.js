// Moving a shared video or a recording to Films or Shows.
import { h, api, toast, ui } from "./lib.js";

/** Shows how far a move is, or why it did not work. */
export const moveNote = m => m && (m.error ? h("div", { className: "small warn" }, m.error) : h("div", { className: "small busy" }, m.done ? `Moving, ${Math.floor(m.done / m.size * 100)}%` : "Moving"));

export async function moveDialog(id, done = () => {}) {
  let o;
  try { o = await api(`items/${id}/move`); } catch (e) { return toast(e.message); }
  const g = o.guess;
  if (!o.libraries.length) return ui.dialog("Move to Films or Shows", h("p", { className: "quiet" }, "There is no folder with films or shows yet. Add one in Settings first."), h("div", { className: "acts", style: { "margin-top": "18px" } }, h("a", { className: "btn main", href: "#/settings", onclick: e => e.target.closest("dialog").close() }, "Open Settings")));
  const lib = h("select", { onchange: () => paint() }, o.libraries.map(l => h("option", { value: l.id }, `${l.name} (${l.path})`)));
  lib.value = (o.libraries.find(l => l.kind === g.kind) || o.libraries[0]).id;
  const num = (v, max) => h("input", { type: "number", min: 0, max, value: v ?? "", inputMode: "numeric" });
  const title = h("input", { value: g.title, required: true, maxLength: 120, "list": "showlist", autocomplete: "off" }), year = num(g.year, 2100), season = num(g.season, 99), episode = num(g.episode, 999), name = h("input", { value: g.name, maxLength: 120 });
  const titleText = h("span"), shows = h("datalist", { id: "showlist" }, o.shows.map(s => h("option", { value: s })));
  const film = h("label", null, "Year", year), show = h("div", { style: { display: "grid", gap: "16px" } }, h("div", { className: "two" }, h("label", null, "Season", season), h("label", null, "Episode", episode)), h("label", null, "Name of the episode", name, h("span", { className: "small" }, "You can leave this empty")));
  const isShow = () => o.libraries.find(l => l.id === +lib.value).kind === "shows";
  function paint() {
    const s = isShow();
    film.hidden = s; show.hidden = !s;
    titleText.textContent = s ? "Name of the show" : "Title";
    season.required = episode.required = s;
  }
  paint();
  ui.dialog("Move to Films or Shows", ui.form("Move", async () => {
    const n = x => x.value === "" ? null : +x.value;
    await api(`items/${id}/move`, { library_id: +lib.value, title: title.value, year: isShow() ? null : n(year), season: isShow() ? n(season) : null, episode: isShow() ? n(episode) : null, name: isShow() ? name.value : "" });
    toast(`Moving to ${isShow() ? "Shows" : "Films"}`);
    done();
  }, h("label", null, "Folder", lib), h("label", null, titleText, title, shows), film, show));
}
