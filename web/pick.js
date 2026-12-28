// Where an M3U file comes from: this device, a USB drive or folder of the computer that runs MyTV, or the phone that is the remote.
import { h, icon, api, toast, ui } from "./lib.js";
import { fromPhone, onTvBox } from "./remote.js";

/** What a file window may show. Phones don't always know what an M3U is and would make it grey, so there everything can be chosen. */
export const LIST_TYPES = matchMedia("(pointer: coarse)").matches ? "" : ".m3u,.m3u8,audio/x-mpegurl,application/vnd.apple.mpegurl";
export const listName = file => file.replace(/^.*[\\/]/, "").replace(/\.m3u8?$/i, "");

/** Browses the drives of the computer that runs MyTV. `chosen` gets the path of one file. */
export function pickOnServer(chosen, start = "") {
  const at = h("p", { className: "small quiet clip" }), list = h("div", { className: "picker tall" });
  const d = ui.dialog("Choose an M3U file", at, list, h("div", { className: "acts", style: { "margin-top": "16px" } }, h("button", { className: "btn", type: "button", onclick: () => d.close() }, "Cancel")));
  const open = async path => {
    let r;
    try { r = await api(`folders?lists=true&path=${encodeURIComponent(path)}`); } catch (e) { return toast(e.message); }
    at.textContent = r.path || "Where is the file?";
    list.replaceChildren(...[
      r.parent != null && h("button", { type: "button", onclick: () => open(r.parent) }, icon("up"), "Up one folder"),
      r.files.map(f => h("button", { type: "button", className: "file", onclick: () => { d.close(); chosen(f.path); } }, icon("live"), f.name)),
      r.folders.map(f => h("button", { type: "button", onclick: () => open(f.path) }, icon("folder"), f.name)),
      r.path && !r.files.length && h("p", { className: "small quiet", style: { padding: "12px" } }, r.folders.length ? "No M3U files here. Look in one of the folders." : "No M3U files here.")].flat().filter(Boolean));
    list.scrollTop = 0;
    (list.querySelector(".file") || list.querySelectorAll("button")[r.parent != null && r.folders.length ? 1 : 0])?.focus();
  };
  open(start);
}

/** The buttons for all three. `device`: opens the file window of this device. `into`: the list it goes into, when there is one. */
export function sources(d, { device, server, into = null, label, done }) {
  return h("div", { className: "fromwhere" }, h("div", { className: "addline" }, !onTvBox() && device, h("button", { type: "button", className: "btn", onclick: () => pickOnServer(server) }, icon("usb"), "USB drive or folder")), fromPhone(d, { into, label }, done));
}
