// Edit a film or show: its own poster and banner, and the title.
import { h, icon, api, ApiError, picOf, toast, ui } from "./lib.js";

const FROM = { own: "Your own picture", tmdb: "From TMDB", folder: "From the folder with the video", video: "None yet, so MyTV shows a frame from the video" };

async function upload(path, file) {
  let r;
  try { r = await fetch("/api/" + path, { method: "PUT", body: file, headers: { "Content-Type": "application/octet-stream" } }); } catch { throw new ApiError("Can't reach the MyTV server. Is it still running?", 0); }
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new ApiError(typeof d.detail === "string" ? d.detail : "That did not work. Try again.", r.status);
  return d;
}

export function editTitle(d, again) {
  let changed = false;
  const parts = [["poster", "Poster", "Upright, for example 1000 x 1500"], ["backdrop", "Banner", "Wide, for example 1920 x 1080"]].map(([which, name, size]) => {
    const pic = h("div", { className: `artpic ${which}` }), from = h("div", { className: "small quiet" }), err = h("p", { className: "err small", role: "alert" });
    const url = h("input", { type: "url", placeholder: "https://", "aria-label": `Link to the ${name.toLowerCase()}`, spellcheck: false, autocapitalize: "none", autocomplete: "off", required: true });
    const line = h("form", { className: "addrform", hidden: true, noValidate: true, onsubmit: e => { e.preventDefault(); if (url.value.trim()) work(() => api(path, { url: url.value })); else url.focus(); } }, url, h("button", { className: "btn main" }, "Use"));
    const file = h("input", { type: "file", accept: "image/*", hidden: true, onchange: () => { const f = file.files[0]; file.value = ""; if (f) work(() => upload(path, f)); } });
    const path = `items/${d.id}/art/${which}`;
    const btn = (ic, text, fn) => h("button", { type: "button", className: "btn", onclick: fn }, icon(ic), text);
    const up = btn("send", "Upload", () => {
      if (navigator.userActivation && !navigator.userActivation.isActive) return void (err.textContent = "To upload with a phone as remote, open MyTV on the phone itself. Or use a link here.");
      file.click();
    });
    const link = btn("edit", "Link", () => { line.hidden = !line.hidden; err.textContent = ""; if (!line.hidden) url.focus(); });
    const back = btn("x", "Remove", () => work(() => api(path, undefined, "DELETE")));
    async function work(fn) {
      err.textContent = "";
      box.classList.add("working");
      for (const b of box.querySelectorAll("button")) b.disabled = true;
      try {
        Object.assign(d, await fn());
        changed = true;
        url.value = ""; line.hidden = true;
      } catch (e) { err.textContent = e.message; }
      for (const b of box.querySelectorAll("button")) b.disabled = false;
      box.classList.remove("working");
      paint();
      if (!box.contains(document.activeElement)) (line.hidden ? up : url).focus();
    }
    function paint() {
      const now = d.art_from[which];
      pic.replaceChildren(...(now === "video" ? [icon("photo")] : [h("img", { src: picOf(d.id, which, d.pv), alt: "", onerror: e => e.target.replaceWith(icon("photo")) })]));
      from.textContent = FROM[now];
      back.hidden = now !== "own";
    }
    const box = h("section", { className: "artedit" }, pic, h("div", null, h("b", null, name), from, h("div", { className: "small quiet" }, size), h("div", { className: "add" }, up, link, back), file), line, err);
    paint();
    return box;
  });
  const t = h("input", { value: d.title, required: true }), y = h("input", { value: d.year || "", inputMode: "numeric", pattern: "[0-9]{4}", placeholder: "For example 1999" });
  const dialog = ui.dialog(`Edit ${d.title}`, h("p", { className: "small quiet" }, "Your own pictures always go before the ones from TMDB."), parts,
    h("section", { className: "titleedit" }, h("h3", null, "Wrong title or film?"), ui.form("Save title", async () => {
      const r = await api(`items/${d.id}/match`, { title: t.value, year: +y.value || null });
      toast(r.found === null ? "Title saved" : r.found ? "Found. Description and pictures updated." : "Title saved, but TMDB does not know it.");
      changed = true;
    }, h("div", { className: "two" }, h("label", null, "Title", t), h("label", null, "Year", y)))));
  dialog.classList.add("editing");
  dialog.querySelector(".titleedit .acts button").textContent = "Close"; // the pictures are already saved
  dialog.addEventListener("close", () => { if (changed) again(); });
}
