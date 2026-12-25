// The address of this MyTV: the label in the corner, and its part of Settings.
import { h, icon, api, toast } from "./lib.js";

let now = null;
const parts = a => [h("b", { className: "clip" }, a.host), a.port && h("span", null, `:${a.port}`)];

export const pill = h("div", { className: "addr", hidden: true, title: "The address of MyTV for your other devices" }); // only text: the button next to it is the remote

/** Asks for the address again: it changes with another network, and with the name in Settings. */
export async function showAddress(on) {
  now = on ? (await api("address").catch(() => null))?.address : null;
  if (typeof now === "string") { // the program is older than this page: it was not restarted after an update
    const [host, port] = now.split(":");
    now = { host, port, scan: `http://${now}` };
  }
  pill.hidden = !now;
  if (now) pill.replaceChildren(...parts(now));
}

export function addressPanel(changed) {
  const name = h("input", { placeholder: "For example tv.home", "aria-label": "Name", spellcheck: false, autocapitalize: "none", autocomplete: "off", maxLength: 253 });
  const state = h("p", { className: "small addrstate", role: "status" }), offer = h("div", { className: "add" }), save = h("button", { className: "btn main" }, "Save");
  const say = r => {
    state.className = `small addrstate ${r.ok ? "quiet" : "warn"}`;
    state.replaceChildren(...(r.name && r.ok ? [icon("check"), `Works. MyTV shows this name instead of the IP address.`] : r.why ? [h("span", null, r.why, " MyTV already shows the name.")] : []));
  };
  const put = async v => {
    save.disabled = true;
    state.className = "small addrstate busy";
    state.textContent = v.trim() ? "Checking the name" : "";
    try {
      const r = await api("settings/address", { name: v });
      name.value = r.name.replace(/^http:\/\//, "");
      say(r);
      if (r.name) offer.replaceChildren(); else toast("The IP address is shown again");
      changed();
    } catch (e) { state.className = "small addrstate warn"; state.textContent = e.message; }
    save.disabled = false;
  };
  const out = h("section", { className: "panel" }, h("div", { className: "sec" }, h("h2", null, "Address")),
    h("p", { className: "quiet", style: { "margin-bottom": "14px" } }, "A name is easier to remember than an IP address. Set the name in your router or DNS server first, then enter it here. Leave it empty to show the IP address."),
    h("form", { className: "addrform", onsubmit: e => { e.preventDefault(); put(name.value); } }, name, save), state, offer);
  api("settings/address").then(r => {
    if (!name.value) name.value = r.name.replace(/^http:\/\//, "");
    say(r);
    if (r.suggestion) offer.replaceChildren(h("button", { type: "button", className: "btn", onclick: () => put(r.suggestion) }, `Use ${r.suggestion}`), h("span", { className: "small quiet", style: { "align-self": "center" } }, "This computer already has this name. Most phones and computers understand it."));
  }).catch(() => {});
  return out;
}
