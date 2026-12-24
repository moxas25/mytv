// Only on a TV box: turning it off, wifi, and telling the box that this screen still works.
import { h, icon, api, toast } from "./lib.js";

const wait = ms => new Promise(r => setTimeout(r, ms));

/** Called once on the TV's own screen. */
export function tvScreen() {
  const beat = () => fetch("/api/box/alive", { method: "POST" }).catch(() => {});
  beat();
  setInterval(beat, 20000);
  let timer;
  const hide = () => document.documentElement.classList.add("quiet-cursor");
  window.addEventListener("pointermove", () => { document.documentElement.classList.remove("quiet-cursor"); clearTimeout(timer); timer = setTimeout(hide, 4000); });
  hide();
}

// ---- power

export async function powerMenu(dialog) {
  const b = await api("box/busy").catch(() => null), at = t => new Date(t * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  const lost = b?.recording.length ? `${b.recording[0].title} is being recorded until ${at(b.recording[0].until)}. Turning off stops that.` : b?.soon ? `${b.soon.title} will be recorded at ${at(b.soon.start)}. That only works when the box is on.` : "";
  const act = (action, text) => async () => {
    try { await api("box/power", { action }); } catch (e) { return toast(e.message); }
    d.close();
    const bye = h("div", { className: "bye" }, h("p", { className: "wide" }, text));
    document.body.append(bye);
    if (action !== "restart") return;
    await wait(8000);
    for (;;) { try { if ((await fetch("/api/me")).ok) return location.reload(); } catch { /* still starting */ } await wait(2000); }
  };
  const d = dialog("Turn off", h("div", { className: "powers" }, lost && h("p", { className: "warn" }, lost),
    h("button", { className: "btn main", type: "button", onclick: act("off", "Turning off") }, icon("power"), "Turn off"),
    h("button", { className: "btn", type: "button", onclick: act("restart", "Restarting. This takes about a minute.") }, icon("rew"), "Restart"),
    h("button", { className: "btn", type: "button", onclick: () => d.close() }, icon("x"), "Cancel")));
}

// ---- wifi

export function wifiMenu(dialog, form, done = () => {}) {
  const list = h("div", { className: "nets" }), note = h("p", { className: "small quiet busy" }, "Looking for networks");
  const again = h("button", { className: "btn", type: "button", onclick: () => look() }, "Look again");
  const d = dialog("Wifi", h("div", { style: { display: "grid", gap: "14px" } }, note, list,
    h("div", { className: "acts" }, h("button", { className: "btn", type: "button", onclick: () => details({ ssid: "", locked: true }, true) }, "Other network"), again,
      h("button", { className: "btn", type: "button", onclick: () => d.close() }, "Close"))));

  async function look() {
    note.className = "small quiet busy"; note.textContent = "Looking for networks"; again.disabled = true;
    try {
      paint(await api("box/wifi?fresh=false"));
      const nets = await api("box/wifi");
      paint(nets);
      note.className = "small quiet"; note.textContent = nets.length ? "Choose your network." : "No networks found.";
    } catch (e) { note.className = "small warn"; note.textContent = e.message; }
    again.disabled = false;
  }

  let painted = "";
  function paint(nets) {
    if (JSON.stringify(nets) === painted) return;
    const first = !painted || painted === "[]", held = list.contains(document.activeElement) && document.activeElement.dataset.ssid;
    painted = JSON.stringify(nets);
    list.replaceChildren(...nets.map(n => h("button", { className: "net", type: "button", "data-ssid": n.ssid, onclick: () => pick(n) },
      h("i", { className: n.signal && n.signal < 45 ? "weak" : "" }, icon("wifi")), h("span", null, h("b", { className: "clip", style: { display: "block" } }, n.ssid),
        h("span", { className: "small quiet" }, n.on ? "Connected" : n.uuid ? n.signal ? "Saved" : "Saved, out of reach" : !n.locked ? "No password" : n.signal < 45 ? "Weak signal" : "")),
      n.on ? icon("check") : n.locked && icon("lock"))));
    // Keep the highlight on the same network when the list changes under it.
    if ([...document.querySelectorAll("dialog[open]")].at(-1) !== d) return;
    const go = held ? [...list.children].find(b => b.dataset.ssid === held) : first && list.firstChild;
    go?.focus();
  }

  function pick(n) {
    if (n.work) return toast("This is a work or school network with a personal login. Those are not supported.");
    if (n.on || n.uuid) return known(n);
    details(n);
  }

  function known(n) {
    const k = dialog(n.ssid, h("div", { className: "powers" },
      !n.on && n.signal > 0 && h("button", { className: "btn main", type: "button", onclick: async e => {
        e.currentTarget.disabled = true; e.currentTarget.lastChild.textContent = "Connecting";
        try { await api("box/wifi", { ssid: n.ssid }); toast(`Connected to ${n.ssid}`); k.close(); done(); look(); } catch (x) { k.close(); toast(x.message); details(n); }
      } }, icon("wifi"), "Connect"),
      h("button", { className: "btn", type: "button", onclick: () => { k.close(); details(n); } }, icon("pen"), "Enter another password"),
      h("button", { className: "btn", type: "button", onclick: async () => { try { await api(`box/wifi/${n.uuid}`, undefined, "DELETE"); toast("Network forgotten"); } catch (x) { toast(x.message); } k.close(); done(); look(); } }, icon("x"), "Forget this network"),
      h("button", { className: "btn", type: "button", onclick: () => k.close() }, icon("back"), "Back")));
  }

  function details(n, other) {
    const name = h("input", { required: true, maxLength: 32, autocapitalize: "none", spellcheck: false }), pw = h("input", { type: "password", autocomplete: "off", minLength: 8, maxLength: 64, required: n.locked && !other });
    const show = h("input", { type: "checkbox", onchange: () => (pw.type = show.checked ? "text" : "password") });
    const f = dialog(other ? "Other network" : n.ssid, form("Connect", async () => {
      const ssid = other ? name.value : n.ssid;
      await api("box/wifi", { ssid, password: pw.value, hidden: !!other });
      toast(`Connected to ${ssid}`); done(); look();
    }, other && h("label", null, "Name of the network", name), n.locked ? [h("label", null, "Password", pw), h("label", { className: "check" }, show, "Show password")] : h("p", { className: "quiet" }, "This network has no password. Others nearby could see what you send over it.")));
    (other ? name : n.locked ? pw : f.querySelector(".main")).focus();
  }
  look();
}

/** The part of Settings about the box. */
export function boxSettings(dialog, form) {
  const text = h("b", null, "Looking"), more = h("div", { className: "small quiet" });
  const wifi = h("button", { className: "btn", type: "button", hidden: true, onclick: () => wifiMenu(dialog, form, look) }, icon("wifi"), "Wifi");
  async function look() {
    try {
      const n = await api("box/network");
      text.textContent = n.ssid ? `Wifi: ${n.ssid}` : n.cable ? "Connected with a cable" : "Not connected";
      more.textContent = [n.ssid && n.cable && "Also connected with a cable", n.address && `Phones and other screens: http://${n.address}:${location.port}`, (n.ssid || n.cable) && !n.online && "No internet at the moment"].filter(Boolean).join(". ");
      wifi.hidden = !n.wifi;
      if (!n.wifi && !n.cable) more.textContent = "Plug in a network cable. This computer has no wifi that works.";
    } catch (e) { text.textContent = "Network"; more.textContent = e.message; }
  }
  look();
  return h("section", { className: "panel" }, h("div", { className: "sec" }, h("h2", null, "This TV box")),
    h("div", { className: "rows" }, h("div", { className: "row" }, icon("wifi"), h("div", null, text, more), wifi),
      h("div", { className: "row" }, icon("power"), h("div", null, h("b", null, "Power")), h("button", { className: "btn", type: "button", onclick: () => powerMenu(dialog) }, "Turn off or restart"))));
}
