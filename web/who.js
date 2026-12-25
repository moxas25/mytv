// "Who is watching?": choosing a person when the screen starts.
import { h, icon, api, toast, clock, ui } from "./lib.js";

const TINTS = ["#5b4bb0", "#237a86", "#a8446c", "#3f7f49", "#a3642a", "#3a66b8"];
export const face = (u, cls = "") => h("span", { className: `face-of ${cls}`, style: { "--c": TINTS[u.id % TINTS.length] }, "aria-hidden": "true" }, u.avatar || [...u.name][0].toUpperCase());

/** Slow lights in the accent color. Drawn small and stretched, so a mini PC hardly notices. */
function lights(canvas) {
  const g = canvas.getContext("2d"), calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const tint = getComputedStyle(document.documentElement).getPropertyValue("--lamp").trim();
  const all = Array.from({ length: 46 }, () => ({ x: Math.random(), y: .35 + Math.random() * .65, r: 1 + Math.random() ** 3 * 9, v: .0025 + Math.random() * .008, p: Math.random() * 6.3 }));
  let last = 0;
  const draw = t => {
    if (!canvas.isConnected) return;
    if (t - last > 40) {
      last = t;
      const w = canvas.width = Math.min(960, innerWidth), hh = canvas.height = w * innerHeight / innerWidth;
      g.fillStyle = tint;
      for (const l of all) {
        const s = t / 1000, y = ((l.y - s * l.v) % 1 + 1) % 1;
        g.globalAlpha = (.1 + .22 * (1 + Math.sin(s * .7 + l.p)) / 2) * Math.min(1, y * 2.4) * Math.min(1, (1 - y) * 6);
        g.beginPath(); g.arc((l.x + Math.sin(s * .13 + l.p) * .02) * w, y * hh, l.r * w / 960, 0, 7); g.fill();
      }
    }
    if (!calm) requestAnimationFrame(draw);
  };
  requestAnimationFrame(draw);
}

/** Resolves when someone has been chosen and is signed in. */
export async function whoPage({ root, tv, power, last }) {
  const people = await api("who"), time = h("div", { className: "whotime num" }, clock(Date.now() / 1000)), row = h("div", { className: "people" });
  const tick = setInterval(() => { if (!time.isConnected) return clearInterval(tick); time.textContent = clock(Date.now() / 1000); }, 5000);
  return new Promise(done => {
    const enter = async (u, extra = {}) => { await api("who", { id: u.id, ...extra }); clearInterval(tick); done(); };
    const choose = u => {
      if (u.open) return enter(u).catch(e => toast(e.message));
      const pw = h("input", { type: "password", required: true, autocomplete: "current-password" }), keep = h("input", { type: "checkbox", checked: !u.is_admin });
      ui.dialog(`Hi ${u.name}`, ui.form("Start watching", () => enter(u, { password: pw.value, remember: tv && keep.checked }), h("label", null, "Password", pw), tv && h("label", { className: "check" }, keep, "Don't ask again on this screen")));
      pw.focus();
    };
    const add = () => {
      const name = h("input", { required: true, maxLength: 40, autocomplete: "off" }), pw = h("input", { type: "password", required: true, minLength: 6, autocomplete: "new-password" });
      const admins = people.filter(p => p.is_admin), by = h("select", null, admins.map(a => h("option", { value: a.id }, a.name))), apw = h("input", { type: "password", required: true, autocomplete: "off" });
      ui.dialog("Add a person", ui.form("Add person", async () => { await api("who/add", { name: name.value, password: pw.value, admin_id: +by.value, admin_password: apw.value }); whoPage({ root, tv, power, last }).then(done, e => toast(e.message)); },
        h("label", null, "Name", name), h("label", null, "Password for this person", pw, h("span", { className: "small" }, "At least 6 characters")),
        admins.length > 1 && h("label", null, "Administrator who allows this", by), h("label", null, admins.length > 1 ? "Password of that administrator" : `Password of ${admins[0].name}`, apw)));
      name.focus();
    };
    row.replaceChildren(h("button", { type: "button", className: "person add", onclick: add }, h("span", { className: "face-of" }, icon("plus")), h("span", { className: "clip" }, "Add a person"), h("small")),
      ...people.map(u => h("button", { type: "button", className: "person", "data-id": u.id, onclick: () => choose(u) }, face(u), h("span", { className: "clip" }, u.name), h("small", null, u.open ? "" : "With password"))));
    const canvas = h("canvas", { className: "lights", "aria-hidden": "true" });
    root.replaceChildren(h("div", { className: "who" }, canvas, time, h("h1", null, "Who's watching?"), h("p", { className: "quiet" }, "Everyone has their own favourites and place in films."), row,
      tv && h("button", { type: "button", className: "round whopower", title: "Turn off", "aria-label": "Turn off", onclick: power }, icon("power"))));
    lights(canvas);
    (row.querySelector(`[data-id="${last}"]`) || row.querySelector("[data-id]")).focus();
  });
}

/** The pictures someone can choose from, for Settings. */
export function pickFace(me, avatars, changed) {
  const d = ui.dialog("Choose your picture", h("div", { className: "facegrid" }, ["", ...avatars].map(a => h("button", { type: "button", "aria-pressed": String((me.avatar || "") === a), "aria-label": a || "First letter of your name", onclick: async () => {
    try { await api("me/look", { avatar: a }); me.avatar = a || null; d.close(); changed(); } catch (e) { toast(e.message); }
  } }, face({ ...me, avatar: a })))));
  (d.querySelector("[aria-pressed=true]") || d.querySelector("button")).focus();
}
