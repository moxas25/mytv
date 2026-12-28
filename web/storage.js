// USB drives and NAS folders: the part of Settings where they show up and are chosen for films and shows.
import { h, icon, api, toast, ui } from "./lib.js";

const size = b => b >= 1e12 ? `${(b / 1e12).toFixed(1)} TB` : b >= 1e9 ? `${Math.round(b / 1e9)} GB` : `${Math.round(b / 1e6)} MB`;

/** Signs in to a NAS, lets you pick one of its shared folders, and then goes on with done(path). */
function addNas(done) {
  const address = h("input", { required: true, placeholder: "For example 192.168.1.20", spellcheck: false, autocapitalize: "none", autocomplete: "off" });
  const user = h("input", { autocomplete: "off", autocapitalize: "none", spellcheck: false }), pass = h("input", { type: "password", autocomplete: "off" });
  ui.dialog("Connect a NAS", h("p", { className: "quiet", style: { "margin-bottom": "16px" } }, "The address is in the app or on the web page of your NAS. The user name and password are those of the NAS itself."), ui.form("Next", async () => {
    const r = await api("nas/shares", { address: address.value, username: user.value, password: pass.value });
    pickShare(r, { host: r.host, username: user.value, password: pass.value }, done);
  }, h("label", null, "Address of the NAS", address), h("label", null, "User name", user), h("label", null, "Password", pass, h("span", { className: "small" }, "Leave both empty if the NAS lets everyone in"))));
}

function pickShare(found, login, done) {
  const err = h("p", { className: "err", role: "alert" });
  const use = async share => {
    err.textContent = "";
    const all = [...d.querySelectorAll("button")];
    all.forEach(b => (b.disabled = true));
    try { const r = await api("nas", { ...login, share }); d.close(); toast(`${share} is connected`); done(r.path); } catch (e) { err.textContent = e.message; }
    all.forEach(b => (b.disabled = false));
  };
  const name = h("input", { value: found.share, required: true, spellcheck: false, autocapitalize: "none", autocomplete: "off" });
  const d = ui.dialog("Choose a shared folder", found.shares.length > 0
    ? h("div", { className: "picker" }, found.shares.map(s => h("button", { type: "button", onclick: () => use(s) }, icon("folder"), s)))
    : h("form", { onsubmit: e => { e.preventDefault(); use(name.value); } }, h("label", null, "Name of the shared folder", name, h("span", { className: "small" }, "The NAS does not tell which folders it shares. You find the name in the settings of the NAS.")), h("div", { className: "acts" }, h("button", { className: "btn main" }, "Connect"))),
  err, h("div", { className: "acts", style: { "margin-top": "16px" } }, h("button", { className: "btn", type: "button", onclick: () => d.close() }, "Cancel")));
}

/** Returns the panel and a function that looks again; Settings calls that every few seconds. */
export function storagePanel({ addLibrary, addLive, changed, tvBox }) {
  const rows = h("div", { className: "rows" }), add = h("div", { className: "add" });
  let last = "";
  const use = path => [h("button", { className: "btn", type: "button", onclick: () => addLibrary("movies", path) }, icon("plus"), "Add films or shows"), h("button", { className: "btn", type: "button", onclick: () => addLive(path) }, icon("live"), "Add live TV")];
  const used = n => n ? `, ${n} folder${n === 1 ? "" : "s"} in use` : "";
  function paint(s) {
    const now = JSON.stringify(s, (k, v) => k === "free" ? undefined : v);
    if (now === last) return;
    last = now;
    const focus = document.activeElement?.closest?.(".row")?.dataset.path;
    rows.replaceChildren(...s.drives.map(d => h("div", { className: "row", "data-path": d.path }, icon("usb"), h("div", null, h("b", null, d.name), h("div", { className: "small quiet num" }, `${size(d.size)}${used(d.used)}`)), use(d.path))),
      ...s.nas.map(n => h("div", { className: "row", "data-path": n.path }, icon("nas"), h("div", null, h("b", null, n.name), h("div", { className: "small quiet" }, `NAS ${n.host}${used(n.used)}`),
        !n.connected && h("div", { className: "small " + (n.problem === "Connecting" ? "busy" : "warn") }, n.problem)), n.connected && use(n.path),
        h("button", { className: "btn square", type: "button", title: `Disconnect ${n.name}`, "aria-label": `Disconnect ${n.name}`, onclick: () => ui.confirmBox(`Disconnect ${n.name}?`,
          n.used ? "Its films and shows go away from MyTV, and what everyone watched in them. The files stay on the NAS." : "The files stay on the NAS.", "Disconnect", async () => { await api(`nas/${n.id}`, undefined, "DELETE"); changed(); }) }, icon("x")))),
      ...(s.drives.length + s.nas.length ? [] : [h("p", { className: "quiet" }, s.container ? "MyTV runs in a container and sees the folders that were connected to it. Connect a USB drive or NAS folder as a volume under /media, then use Add a folder." : tvBox ? "Plug in a USB drive and it shows up here. MyTV only reads it, so you can pull it out at any time." : "Plug in a USB drive and it shows up here.")]));
    if (focus) [...rows.children].find(r => r.dataset?.path === focus)?.querySelector("button")?.focus({ preventScroll: true });
    add.replaceChildren(...(s.can_nas ? [h("button", { className: "btn", type: "button", onclick: () => addNas(path => { changed(); addLibrary("movies", path); }) }, icon("plus"), "Connect a NAS")] : []));
  }
  const look = async () => { const s = await api("storage").catch(() => null); if (s) paint(s); };
  look();
  return { panel: h("section", { className: "panel" }, h("div", { className: "sec" }, h("h2", null, "USB and NAS")), rows, add), look };
}
