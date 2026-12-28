// Edit an IPTV list: its name and guide, other lists and files that go into it, and what is in it already.
import { h, icon, api, toast, ui } from "./lib.js";
import { LIST_TYPES, listName, sources } from "./pick.js";

const n = (count, one) => `${count} ${one}${count === 1 ? "" : "s"}`;
const told = r => r.added ? `${r.name}: ${n(r.added, "new channel")} added${r.double ? `, ${r.double} skipped because they are already here` : ""}.` : `${r.name}: nothing new, all ${r.found} are already here.`;

/** `again`: draws the settings page again. */
export async function editList(id, again) {
  let changed = false;
  const body = h("div", { className: "listedit" });
  const d = ui.dialog("Edit list", body);
  d.classList.add("editing");
  d.addEventListener("close", () => { if (changed) again(); });
  const said = h("div", { role: "status", className: "said" });

  /** Runs something that changes the list, and shows how it is then. */
  async function work(btn, fn) {
    const err = btn.closest("section").querySelector(".err");
    err.textContent = "";
    for (const b of body.querySelectorAll("button")) b.disabled = true;
    try { await fn(); changed = true; } catch (e) { err.textContent = e.message; for (const b of body.querySelectorAll("button")) b.disabled = false; return; }
    await paint().catch(e => { err.textContent = e.message; });
    if (!err.textContent) d.scrollTop = 0; // the message is at the top
  }
  const err = () => h("p", { className: "err small", role: "alert" });
  const say = (lines, wrong = []) => said.replaceChildren(...lines.map(t => h("p", null, icon("check"), " ", t)), ...wrong.map(t => h("p", { className: "err" }, t)));

  async function paint() {
    const l = await api(`playlists/${id}`), total = l.own + l.parts.reduce((s, p) => s + p.count, 0);
    d.querySelector("h2").textContent = `Edit ${l.name}`;

    const name = h("input", { value: l.name, maxLength: 80, required: true }), epg = h("input", { type: "url", value: l.epg_url, placeholder: "Leave empty to use the one in the list", spellcheck: false });
    const basics = h("section", null, h("label", null, "Name of the folder in Live TV", name), h("label", null, "TV guide address (XMLTV)", epg), err(),
      h("div", null, h("button", { type: "button", className: "btn", onclick: e => work(e.currentTarget, async () => {
        await api(`playlists/${id}/name`, { name: name.value });
        if (epg.value.trim() !== l.epg_url) await api(`playlists/${id}/guide`, { epg_url: epg.value });
        say(["Saved."]);
      }) }, "Save")));

    const parts = l.parts.length > 0 && h("section", null, h("h3", null, "What is in it"),
      h("div", { className: "rows" }, h("div", { className: "row" }, h("div", null, h("b", null, "The list itself"), h("div", { className: "small quiet" }, n(l.own, "channel")))),
        l.parts.map(p => h("div", { className: "row" }, h("div", null, h("b", null, p.name), h("div", { className: "small quiet" }, n(p.count, "channel"))),
          h("button", { type: "button", className: "btn", onclick: e => work(e.currentTarget, async () => { await api(`playlists/${id}/parts/${p.id}/split`, {}); say([`${p.name} is a separate list again.`]); }) }, "Separate"),
          h("button", { type: "button", className: "btn square", title: `Take out ${p.name}`, "aria-label": `Take out ${p.name}`, onclick: e => {
            const b = e.currentTarget;
            if (!b.dataset.sure) { b.dataset.sure = "1"; b.classList.remove("square"); b.textContent = "Remove?"; return; }
            work(b, async () => { await api(`playlists/${id}/parts/${p.id}`, undefined, "DELETE"); say([`${p.name} is taken out.`]); });
          } }, icon("x"))))), err());

    if (l.subscription) return void body.replaceChildren(said, basics, h("p", { className: "small quiet" }, "This is a subscription with its own number of streams at once, so other lists can't be put into it."));

    const file = h("input", { type: "file", multiple: true, hidden: true, accept: LIST_TYPES, onchange: () => {
      const files = [...file.files];
      file.value = "";
      if (files.length) work(up, async () => {
        const out = [], wrong = [];
        for (const f of files) {
          up.lastChild.textContent = `Reading ${f.name}`;
          try { out.push(told(await api(`playlists/${id}/parts`, { name: listName(f.name), content: await f.text() }))); } catch (x) { wrong.push(x.message); }
        }
        say(out, wrong);
      });
    } });
    const up = h("button", { type: "button", className: "btn", onclick: () => {
      if (navigator.userActivation && !navigator.userActivation.isActive) return void (up.closest("section").querySelector(".err").textContent = "The remote can't open this window. Send the file from the phone itself, or take it from a USB drive.");
      file.click();
    } }, icon("folder"), "This device");
    const url = h("input", { type: "url", placeholder: "Or an address: http://…", "aria-label": "Address of a list", spellcheck: false, autocapitalize: "none" });
    const add = h("section", null, h("h3", null, "Add more channels"), h("p", { className: "small quiet" }, "Choose one or more M3U files. MyTV checks every channel and skips the ones that are already in this list."),
      sources(d, { device: up, into: id, label: l.name, server: path => work(add.querySelector("button"), async () => say([told(await api(`playlists/${id}/parts`, { path }))])), done: r => work(add.querySelector("button"), async () => say([told(r)])) }),
      h("div", { className: "addline" }, file, url, h("button", { type: "button", className: "btn", onclick: e => { if (!url.value.trim()) return url.focus(); work(e.currentTarget, async () => say([told(await api(`playlists/${id}/parts`, { url: url.value }))])); } }, "Add address")), err());

    const go = h("button", { type: "button", className: "btn main", disabled: true, onclick: () => {
      const picked = l.others.filter(o => boxes.get(o.id).checked);
      if (!go.dataset.sure) { go.dataset.sure = "1"; go.textContent = `Yes, put ${picked.length === 1 ? picked[0].name : `${picked.length} lists`} into ${l.name}`; return; }
      work(go, async () => { const r = await api(`playlists/${id}/merge`, { others: picked.map(o => o.id) }); say([`Merged. ${l.name} now has ${n(r.channels, "channel")}${r.double ? `, and ${r.double} double ones are gone` : ""}.`]); });
    } }, "Merge");
    const boxes = new Map(l.others.map(o => [o.id, h("input", { type: "checkbox", onchange: () => { delete go.dataset.sure; go.textContent = "Merge"; go.disabled = ![...boxes.values()].some(b => b.checked); } })]));
    const merge = l.others.length > 0 && h("section", null, h("h3", null, "Merge other lists into this one"),
      h("p", { className: "small quiet" }, `Their channels move to ${l.name} and the lists you choose go away. Favourites and recordings stay.`),
      h("div", { className: "rows" }, l.others.map(o => h("label", { className: "row check" }, boxes.get(o.id), h("div", null, h("b", null, o.name), h("div", { className: "small quiet" }, n(o.count, "channel"), o.double ? `, ${o.double === o.count ? "all" : o.double} already in ${l.name}` : ""))))), err(), h("div", null, go));

    body.replaceChildren(...[said, h("p", { className: "small quiet" }, n(total, "channel")), basics, parts, add, merge].filter(Boolean));
  }
  try { await paint(); } catch (e) { d.close(); toast(e.message); }
}
