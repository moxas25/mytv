// Subtitles: how they look, their timing, and finding them on OpenSubtitles.
import { h, icon, api, store, toast, ui } from "./lib.js";
import { mixer } from "./theme.js";

// ---- the look, for this screen

const SIZES = [["70", "Small"], ["100", "Normal"], ["140", "Large"], ["190", "Extra large"]];
const BACKS = [["none", "None"], ["half", "See-through"], ["full", "Solid"]];
const COLORS = ["#ffffff", "#ffe14d", "#8cff8c", "#7de3ff", "#ffb3d9"];
const NORMAL = { size: "100", color: "#ffffff", back: "half" };
export const look = () => ({ ...NORMAL, ...store.get("sublook", {}) });

const sheet = document.head.appendChild(h("style"));
/** The browser draws the subtitles itself and only listens to a style sheet with plain values. */
export function applyLook(l = look()) {
  const back = { none: "transparent", half: "rgba(0,0,0,.6)", full: "#000" }[l.back], edge = l.back === "none" ? "0 0 3px #000, 0 0 3px #000, 0 0 6px #000, 0 2px 4px #000" : "none";
  sheet.textContent = `#player video::cue { font-family: Archivo, sans-serif; font-size: ${l.size}%; color: ${l.color}; background: ${back}; text-shadow: ${edge}; }
    .subsample span { font-size: ${22 * l.size / 100}px; color: ${l.color}; background: ${back}; text-shadow: ${edge}; }`;
}
applyLook();

/** `timing` is only there while something plays: {get, set}, in seconds. */
export function lookDialog(timing) {
  let l = look();
  const save = more => { l = { ...l, ...more }; store.set("sublook", l); applyLook(l); paint(); };
  const box = h("div", { className: "sublook" });
  const choice = (name, now, list, fn) => h("div", { className: "tabs" }, list.map(([v, t]) => h("button", { type: "button", "data-k": name + v, "aria-pressed": String(v === now), onclick: () => fn(v) }, t)));
  const line = (name, ...kids) => h("div", { className: "lookrow" }, h("b", null, name), h("div", null, kids));
  function paint() {
    const at = document.activeElement?.dataset?.k, own = !COLORS.includes(l.color);
    box.replaceChildren(h("div", { className: "subsample" }, h("span", null, "This is how it looks")),
      line("Size", choice("s", l.size, SIZES, size => save({ size }))),
      line("Color", h("div", { className: "dotrow" }, COLORS.map(c => h("button", { type: "button", className: "dot", style: { "--d": c }, "aria-label": `Color ${c}`, title: c, "aria-pressed": String(c === l.color), "data-k": c, onclick: () => save({ color: c }) }, icon("check"))),
        h("button", { type: "button", className: "btn more", "aria-pressed": String(own), "data-k": "own", onclick: () => mixer([l.color], 0, c => applyLook({ ...l, color: c }), c => c ? save({ color: c }) : applyLook(l), ["Text"], "Color of the subtitles") }, own ? h("i", { className: "dotlet", style: { background: l.color } }) : icon("plus"), "Custom"))),
      line("Background", choice("b", l.back, BACKS, back => save({ back }))),
      ...(timing ? [line("Timing", h("div", { className: "timing" }, h("button", { type: "button", className: "btn", "data-k": "early", onclick: () => { timing.set(timing.get() - .5); paint(); } }, "Earlier"),
        h("span", { className: "num" }, `${timing.get() > 0 ? "+" : ""}${timing.get().toFixed(1)} s`), h("button", { type: "button", className: "btn", "data-k": "late", onclick: () => { timing.set(timing.get() + .5); paint(); } }, "Later")))] : []));
    if (at) [...box.querySelectorAll("button")].find(b => b.dataset.k === at)?.focus();
  }
  paint();
  const d = ui.dialog("Subtitles", box, h("div", { className: "acts", style: { "margin-top": "20px" } }, h("button", { type: "button", className: "btn main", onclick: () => d.close() }, "Done")));
  box.querySelector("[aria-pressed=true]")?.focus();
}

// ---- finding them

/** `got(subs, at)` gets the new list and the place of the new one in it. */
export async function findDialog(item, isAdmin, got) {
  const s = await api("opensubs");
  if (!s.ready) {
    const d = ui.dialog("Find subtitles", h("p", null, "MyTV looks for subtitles on OpenSubtitles.com. That needs a free key once."), h("p", { className: "quiet", style: { margin: "10px 0 20px" } }, isAdmin ? "Settings, Subtitles tells how to get one." : "Ask the administrator of this MyTV to add one in Settings."),
      h("div", { className: "acts" }, h("button", { type: "button", className: "btn", onclick: () => d.close() }, "Close"), isAdmin && h("button", { type: "button", className: "btn main", onclick: () => { d.close(); location.hash = "#/settings"; } }, "Open Settings")));
    return;
  }
  const first = store.get("findlang", navigator.language.slice(0, 2));
  const lang = h("select", { "aria-label": "Language", onchange: () => { store.set("findlang", lang.value); go(); } }, Object.entries(s.languages).sort((a, b) => a[1].localeCompare(b[1])).map(([v, l]) => h("option", { value: v, selected: v === (s.languages[first] ? first : "en") }, l)));
  const list = h("div", { className: "rows found", role: "status" });
  let run = 0;
  async function go() {
    const mine = ++run;
    list.replaceChildren(h("p", { className: "quiet busy" }, "Searching"));
    let all;
    try { all = await api(`items/${item.id}/findsubs?lang=${lang.value}`); } catch (e) { if (mine === run) list.replaceChildren(h("p", { className: "err" }, e.message)); return; }
    if (mine !== run) return;
    list.replaceChildren(...(all.length ? all.map(x => {
      const b = h("button", { type: "button", className: "row", disabled: x.have, onclick: async () => {
        for (const o of list.querySelectorAll("button")) o.disabled = true;
        note.textContent = "Getting it";
        try {
          const r = await api(`items/${item.id}/findsubs`, { file_id: x.file_id, lang: lang.value });
          d.close();
          toast(`Subtitles added.${r.left != null ? ` ${r.left} more today.` : ""}`);
          got(r.subs, r.at);
        } catch (e) { note.textContent = e.message; note.className = "small warn"; for (const o of list.querySelectorAll("button")) o.disabled = false; }
      } }, icon("subs"));
      const note = h("div", { className: "small quiet" }, x.have ? "You have this one" : [x.match && "Made for this file", x.trusted && "Trusted maker", x.deaf && "For the hard of hearing", x.machine && "Translated by a computer", `${x.downloads.toLocaleString()} downloads`].filter(Boolean).join(", "));
      b.append(h("div", null, h("b", { className: "clip" }, x.name), note));
      return b;
    }) : [h("p", { className: "quiet" }, "Nothing found in this language.")]));
  }
  const d = ui.dialog("Find subtitles", h("label", null, "Language", lang), list, h("p", { className: "small quiet" }, "From OpenSubtitles.com"));
  d.classList.add("finding");
  go();
}

export function subsPanel(s, again) {
  const key = h("input", { type: "password", autocomplete: "off", placeholder: s.opensubs ? "A key is saved. Enter a new one to replace it." : "API key" });
  const name = h("input", { autocomplete: "off", value: s.os_user || "", autocapitalize: "none", spellcheck: false }), pw = h("input", { type: "password", autocomplete: "new-password", placeholder: s.os_user ? "Saved" : "" });
  return h("section", { className: "panel" }, h("div", { className: "sec" }, h("h2", null, "Subtitles")),
    h("p", { className: "quiet", style: { "margin-bottom": "14px" } }, "Find subtitles for a film or episode with ", h("b", null, "Find subtitles"), " in the player or on its page. Make a free account on ",
      h("a", { className: "link", href: "https://www.opensubtitles.com/consumers", target: "_blank", rel: "noopener" }, "opensubtitles.com/consumers"), ", choose New consumer there, and paste the key here. With your user name and password you get more downloads per day."),
    ui.form("Save", async () => { await api("settings/opensubs", { key: key.value, name: name.value, password: pw.value }); toast("Saved. The key works."); again(); }, h("label", null, "Key", key),
      h("div", { className: "two" }, h("label", null, "User name (not needed)", name), h("label", null, "Password", pw))),
    s.opensubs && h("button", { type: "button", className: "link", style: { "margin-top": "12px" }, onclick: async () => { await api("settings/opensubs", undefined, "DELETE"); toast("Key removed"); again(); } }, "Remove the key"));
}
