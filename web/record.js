// Recording: the questions, and the page with everything that was and will be recorded.
import { h, icon, api, toast, clock, length, marks, ui } from "./lib.js";
import { allReminders, remindersList } from "./remind.js";
import { moveDialog, moveNote } from "./move.js";

const day = t => {
  const d = new Date(t * 1000), n = new Date(), days = Math.round((new Date(d).setHours(0, 0, 0, 0) - new Date(n).setHours(0, 0, 0, 0)) / 864e5);
  return days === 0 ? "Today" : days === 1 ? "Tomorrow" : days === -1 ? "Yesterday" : d.toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" });
};
const epOf = r => [r.ep, r.subtitle].filter(Boolean).join(", ");
const size = b => b >= 1e9 ? `${(b / 1e9).toFixed(1)} GB` : `${Math.round((b || 0) / 1e6)} MB`;

async function plan(body) {
  const r = await api("recordings", body);
  await marks.load();
  toast(r.warning || (body.start <= Date.now() / 1000 ? "Recording. You can watch something else or close this screen." : `Will be recorded ${day(body.start).toLowerCase()} at ${clock(body.start)}`));
}

/** Record one programme from the guide. */
export const recordProgramme = (c, p) => plan({ channel_id: c.id, start: p.start, stop: p.stop, title: p.title, subtitle: p.subtitle, descr: p.descr, ep: p.ep, guide: true });

/** Record every episode of a show, also the ones that are not in the guide yet. */
export async function recordShow(c, title) {
  const r = await api("series", { channel_id: c.id, title });
  await marks.load();
  toast(r.error || (r.planned ? `Every episode of ${title} will be recorded. ${r.planned} ${r.planned === 1 ? "is" : "are"} planned now.` : `Every new episode of ${title} will be recorded.`));
}
export async function stopShow(s) {
  await api(`series/${s.id}`, undefined, "DELETE");
  await marks.load();
  toast(`${s.title} is not recorded any more. What you have stays.`);
}

export async function cancelRecording(id) {
  await api(`recordings/${id}`, undefined, "DELETE");
  await marks.load();
  toast("Recording cancelled");
}

/** The record button while watching. */
export async function recordNow(c, changed = () => {}) {
  await marks.load();
  const busy = marks.busy(c.id), t = Date.now() / 1000, p = (c.programmes || []).find(x => x.start <= t && x.stop > t);
  const act = fn => async () => { try { await fn(); d.close(); changed(); } catch (e) { toast(e.message); } };
  const row = (ic, text, fn, main) => h("button", { className: "btn" + (main ? " main" : ""), type: "button", onclick: act(fn) }, icon(ic), h("span", { className: "clip" }, text));
  const fixed = min => () => plan({ channel_id: c.id, start: Math.floor(t), stop: Math.floor(t) + min * 60, title: p?.title || c.name, descr: p?.descr });
  const d = ui.dialog(busy ? "Being recorded" : `Record ${c.name}`, h("div", { className: "powers" }, busy
    ? row("stop", "Stop now and keep it", async () => { await api(`recordings/${busy.id}/stop`, {}); toast("Stopped. It is in Recordings in a moment."); await marks.load(); }, true)
    : [p && row("rec", `${p.title}, until ${clock(p.stop)}`, () => recordProgramme(c, p), true), p && !marks.show(c.id, p.title) && row("shows", `Every episode of ${p.title}`, () => recordShow(c, p.title)), row("rec", "30 minutes", fixed(30), !p), row("rec", "1 hour", fixed(60)), row("rec", "2 hours", fixed(120)), row("rec", "4 hours", fixed(240))],
    h("button", { className: "btn", type: "button", onclick: () => d.close() }, icon("x"), "Cancel")));
}

/** Record any channel at any time, also without a guide. */
async function recordAt(done) {
  const groups = await api("live/groups");
  const pad = n => String(n).padStart(2, "0"), soon = new Date(Math.ceil(Date.now() / 9e5) * 9e5);
  const group = h("select", { onchange: () => fill() }, groups.map(g => h("option", { value: g.name }, g.name))), chan = h("select", { required: true });
  const date = h("input", { type: "date", required: true, value: `${soon.getFullYear()}-${pad(soon.getMonth() + 1)}-${pad(soon.getDate())}` });
  const from = h("input", { type: "time", required: true, value: `${pad(soon.getHours())}:${pad(soon.getMinutes())}` }), to = h("input", { type: "time", required: true, value: `${pad((soon.getHours() + 1) % 24)}:${pad(soon.getMinutes())}` });
  const name = h("input", { maxLength: 200, placeholder: "Name of the channel" });
  async function fill() {
    const all = [];
    for (let part; !part || part.length === 200;) { part = await api(`live/channels?limit=200&offset=${all.length}&group=${encodeURIComponent(group.value)}`); all.push(...part); }
    chan.replaceChildren(...all.map(c => h("option", { value: c.id }, c.name)));
  }
  await fill();
  ui.dialog("Record at a set time", ui.form("Record", async () => {
    const start = new Date(`${date.value}T${from.value}`) / 1000;
    let stop = new Date(`${date.value}T${to.value}`) / 1000;
    if (stop <= start) stop += 86400; // past midnight
    await plan({ channel_id: +chan.value, start, stop, title: name.value });
    done();
  }, h("label", null, "Category", group), h("label", null, "Channel", chan), h("label", null, "Day", date), h("div", { className: "two" }, h("label", null, "From", from), h("label", null, "Until", to)), h("label", null, "Name", name)));
}

/** The Recordings page. */
export async function recordingsPage({ tabs, poll, me }) {
  const all = async () => { const [d, series] = await Promise.all([api("recordings"), api("series")]); return { ...d, series, reminders: allReminders() }; };
  const box = h("div"), note = h("p", { className: "small quiet" });
  let last = "";
  function paint(d) {
    d.series ||= [];
    const now = JSON.stringify(d);
    if (now === last) return;
    last = now;
    note.textContent = d.free == null ? "The folder for recordings can't be found. Is the drive connected?" : `${size(d.free)} free for recordings. Your computer has to be on, but nobody has to watch.`;
    const del = (r, text) => h("button", { className: "btn square", type: "button", title: text, "aria-label": `${text}: ${r.title}`, onclick: () => ui.confirmBox(`${text}?`, r.status === "planned" ? `${r.title} will not be recorded.` : `${r.title} is deleted from the computer.`, r.status === "planned" ? "Cancel recording" : "Delete", async () => { await api(`recordings/${r.id}`, undefined, "DELETE"); refresh(); }) }, icon("x"));
    const when = r => `${day(r.start)} ${clock(r.start)} to ${clock(r.stop)}, ${r.channel}`;
    const line = r => h("div", { className: "row" }, r.status === "planned" ? icon("clock") : h("i", { className: "recdot big" }),
      h("div", null, h("b", null, r.title), (r.ep || r.subtitle) && h("div", { className: "small" }, epOf(r)), h("div", { className: "small quiet num" }, r.status === "finishing" ? "Almost ready" : when(r)), r.error && h("div", { className: "small warn" }, r.error)),
      r.mine && r.status === "busy" && h("button", { className: "btn", type: "button", onclick: async () => { await api(`recordings/${r.id}/stop`, {}); toast("Stopping"); } }, icon("stop"), "Stop and keep"),
      r.mine && r.status !== "finishing" && del(r, r.status === "planned" ? "Cancel" : "Delete"));
    const tile = r => h("div", { className: "tile" }, h("a", { className: "card", href: `#/watch/${r.item_id}` },
      h("div", { className: "art still" }, r.thumb && h("img", { src: `/api/items/${r.item_id}/image/thumb`, alt: "", loading: "lazy" }), h("span", { className: "seen num" }, r.watched ? icon("check") : icon("play"), length(r.duration)),
        r.position > 0 && h("i", { className: "bar", style: { width: r.position / r.duration * 100 + "%" } })),
      h("div", { className: "name clip" }, r.title), (r.ep || r.subtitle) && h("div", { className: "small quiet clip" }, epOf(r)), h("div", { className: "small quiet clip" }, `${day(r.start)}, ${r.channel}`), r.error && h("div", { className: "small warn" }, r.error)),
      moveNote(d.moving[r.item_id]),
      h("div", { className: "tools" }, me.is_admin && h("button", { className: "tool wide", type: "button", title: "Move to Films or Shows", "aria-label": `Move ${r.title} to Films or Shows`, onclick: () => moveDialog(r.item_id, refresh) }, icon("move"), "Move"),
        r.mine && h("button", { className: "tool", type: "button", title: "Delete", "aria-label": `Delete ${r.title}`, onclick: () => ui.confirmBox(`Delete ${r.title}?`, "The recording is deleted from the computer.", "Delete", async () => { await api(`recordings/${r.id}`, undefined, "DELETE"); refresh(); }) }, icon("x"))));
    const good = d.done.filter(r => r.status === "done" && r.item_id), bad = d.done.filter(r => r.status === "failed");
    box.replaceChildren(...[
      remindersList(refresh),
      d.busy.length && h("section", null, h("div", { className: "sec" }, h("h2", null, "Recording now")), h("div", { className: "rows" }, d.busy.map(line))),
      d.planned.length && h("section", null, h("div", { className: "sec" }, h("h2", null, "Coming up")), h("div", { className: "rows" }, d.planned.map(line))),
      d.series.length && h("section", null, h("div", { className: "sec" }, h("h2", null, "Every episode")), h("div", { className: "rows" }, d.series.map(s => h("div", { className: "row" }, icon("shows"),
        h("div", null, h("b", null, s.title), h("div", { className: "small quiet num" }, `${s.channel}, ${s.planned ? `${s.planned} planned` : "nothing in the guide now"}${s.done ? `, ${s.done} recorded` : ""}`), s.error && h("div", { className: "small warn" }, s.error)),
        s.mine && h("button", { className: "btn square", type: "button", title: "Stop recording this show", "aria-label": `Stop recording ${s.title}`, onclick: () => ui.confirmBox(`Stop recording ${s.title}?`, "New episodes are not recorded any more. What you already have stays.", "Stop recording", async () => { await stopShow(s); refresh(); }) }, icon("x")))))),
      good.length && h("section", null, h("div", { className: "sec" }, h("h2", null, "Recorded")), h("div", { className: "wall stills" }, good.map(tile))),
      bad.length && h("section", null, h("div", { className: "sec" }, h("h2", null, "Did not work")), h("div", { className: "rows" }, bad.map(r => h("div", { className: "row" }, icon("x"), h("div", null, h("b", null, r.title), h("div", { className: "small quiet num" }, when(r)), h("div", { className: "small warn" }, r.error)), r.mine && del(r, "Delete"))))),
      !d.busy.length && !d.planned.length && !d.done.length && !d.series.length && !d.reminders.length && h("div", { className: "empty" }, h("h2", null, "No recordings yet"), h("p", null, me.is_admin ? "Choose a programme in the guide and press Record, or press the red dot while you watch a channel." : "What an administrator records shows up here."), h("a", { className: "btn main", href: "#/guide" }, "Open the guide")),
    ].filter(Boolean));
  }
  const refresh = async () => { const d = await all().catch(() => null); if (d) paint(d); };
  paint(await all());
  const out = h("div", null, h("div", { className: "head full" }, h("h1", null, "Recordings"), tabs, me.is_admin && h("button", { className: "btn", type: "button", onclick: () => recordAt(refresh).catch(e => toast(e.message)) }, icon("clock"), "Record at a set time")), box, note);
  out.addEventListener("shown", () => poll(refresh, 3000));
  return out;
}

