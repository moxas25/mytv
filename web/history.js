// What you watched, by day.
import { h, icon, api, toast, clock, length, ui, endless } from "./lib.js";

const dayOf = t => new Date(t * 1000).setHours(0, 0, 0, 0);
/** "Today", "Yesterday", "3 days ago" or a date. */
export function ago(t) {
  const n = Math.round((new Date().setHours(0, 0, 0, 0) - dayOf(t)) / 864e5);
  return n <= 0 ? "today" : n === 1 ? "yesterday" : n < 7 ? `${n} days ago` : `on ${new Date(t * 1000).toLocaleDateString([], { day: "numeric", month: "short", ...(n > 300 && { year: "numeric" }) })}`;
}
const heading = t => { const a = ago(t); return a === "today" ? "Today" : a === "yesterday" ? "Yesterday" : new Date(t * 1000).toLocaleDateString([], { weekday: "long", day: "numeric", month: "long" }); };

export async function historyPage(art) {
  const days = h("div"), none = h("p", { className: "quiet" });
  let last = null, wall = null, seen = null, gone = 0;
  const empty = () => { none.textContent = days.children.length ? "" : "What you watch shows up here."; clear.hidden = !days.children.length; };
  const tile = c => {
    const box = h("div", { className: "tile" }, h("a", { className: "card", href: `#/watch/${c.id}` }, art(c, true),
      h("div", { className: "name clip" }, c.kind === "episode" ? c.show_title : c.title), c.kind === "episode" && h("div", { className: "small quiet clip" }, `S${c.season} E${c.episode}, ${c.title}`),
      h("div", { className: "small quiet clip num" }, `${clock(c.played)}, ${c.watched ? "finished" : `${length(c.duration - c.position)} left`}`)),
      h("div", { className: "tools" }, h("button", { className: "tool", type: "button", title: "Remove from your history", "aria-label": `Remove ${c.title} from your history`, onclick: async () => {
        try { await api(`history/${c.id}`, undefined, "DELETE"); } catch (e) { return toast(e.message); }
        const sec = box.closest("section"), next = (box.nextElementSibling || box.previousElementSibling)?.querySelector("a");
        box.remove(); gone++;
        if (!sec.querySelector(".tile")) sec.remove(); else next?.focus();
        empty();
      } }, icon("x"))));
    return box;
  };
  async function more() {
    const list = await api(`history${last ? `?before=${last}` : ""}`);
    for (const c of list) {
      if (dayOf(c.played) !== seen) {
        seen = dayOf(c.played);
        days.append(h("section", null, h("div", { className: "sec" }, h("h2", null, heading(c.played))), wall = h("div", { className: "wall stills" })));
      }
      wall.append(tile(c));
      last = c.played;
    }
    return list.length === 60;
  }
  const clear = h("button", { className: "btn", type: "button", onclick: () => ui.confirmBox("Clear your history?", "This list becomes empty. What you are watching and your check marks stay.", "Clear history", async () => { await api("history", undefined, "DELETE"); days.replaceChildren(); empty(); }) }, icon("x"), "Clear history");
  const next = await more();
  empty();
  const out = h("div", null, h("div", { className: "head full" }, h("h1", null, "History"), clear), days, none);
  if (next) out.addEventListener("shown", () => endless(out, more));
  return out;
}
