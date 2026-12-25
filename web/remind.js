// Reminders for programmes on TV.
import { h, icon, api, clock, toast, ui } from "./lib.js";

const EARLY = 60; // seconds before the start
let list = [], ahead = 0, on = false, shown = new Map(), open = null;
export const reminderOf = (channel, start) => list.find(r => r.channel_id === channel && Math.abs(r.start - start) < 60);
export const allReminders = () => list;

export async function loadReminders() {
  if (!on) return list;
  const r = await api("reminders").catch(() => null);
  if (r) { list = r.list; ahead = r.now - Date.now() / 1000; look(); } // go by the clock of the server
  return list;
}
export function reminding(v) { on = v; list = []; if (v) loadReminders(); }
export async function remind(c, p) {
  await api("reminders", { channel_id: c.id, title: p.title, start: p.start, stop: p.stop });
  await loadReminders();
  toast(`You get a message a minute before ${clock(p.start)}, on every screen where you are signed in`);
}
export async function forget(r, quiet) {
  list = list.filter(x => x.id !== r.id);
  await api(`reminders/${r.id}`, undefined, "DELETE").catch(() => {});
  if (!quiet) toast("Reminder removed");
}

function look() {
  const now = Date.now() / 1000 + ahead;
  if (open && !list.some(r => r.id === open.r.id)) open.d.close(); // answered on another screen
  if (open) return;
  const r = list.find(x => x.start - EARLY <= now && x.stop - 60 > now && !shown.has(x.id));
  if (!r) return;
  shown.set(r.id, true);
  if (location.hash === `#/channel/${r.channel_id}`) return void forget(r, true); // already watching it
  window.dispatchEvent(new Event("wake"));
  const left = Math.round((r.start - now) / 60), go = () => { d.close(); forget(r, true); location.hash = `#/channel/${r.channel_id}`; };
  const d = ui.dialog(r.title, h("p", { className: "quiet num" }, `${r.start - now > 20 ? left > 0 ? `Starts in ${left} minute${left === 1 ? "" : "s"}` : "Starts now" : now - r.start < 90 ? "Starts now" : `Started at ${clock(r.start)}`} on ${r.channel}`),
    h("div", { className: "acts", style: { "margin-top": "18px" } }, h("button", { type: "button", className: "btn", onclick: () => { d.close(); forget(r, true); } }, "Not now"), h("button", { type: "button", className: "btn main", onclick: go }, icon("play"), "Watch")));
  d.classList.add("reminder");
  open = { r, d };
  const quit = setTimeout(() => d.close(), 5 * 60e3);
  d.addEventListener("close", () => { clearTimeout(quit); open = null; });
  d.querySelector(".btn.main").focus();
}
setInterval(look, 5000);
setInterval(loadReminders, 60000);

export function remindersList(again) {
  return list.length > 0 && h("section", null, h("div", { className: "sec" }, h("h2", null, "Reminders")), h("div", { className: "rows" }, list.map(r => h("div", { className: "row" }, icon("bell"),
    h("div", null, h("b", null, r.title), h("div", { className: "small quiet num" }, `${new Date(r.start * 1000).toLocaleDateString([], { weekday: "long" })} ${clock(r.start)}, ${r.channel}`)),
    h("button", { type: "button", className: "btn", onclick: async () => { await forget(r); again(); } }, "Remove")))));
}
