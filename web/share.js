// The Share page: a QR code for phones, everything that was shared, and a viewer for photos and music.
import { h, icon, api, toast, length } from "./lib.js";
import { uploader } from "./upload.js";
import { moveDialog, moveNote } from "./move.js";
import qrcode from "./vendor/qrcode.js";

let seen = [];   // the photos and music on the page, for previous and next in the viewer
let viewer = null;

export function qr(text) {
  const q = qrcode(0, "M");
  q.addData(text);
  q.make();
  const n = q.getModuleCount();
  let d = "";
  for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) if (q.isDark(y, x)) d += `M${x} ${y}h1v1h-1z`;
  const t = document.createElement("template");
  t.innerHTML = `<svg class="qr" viewBox="-3 -3 ${n + 6} ${n + 6}" role="img" aria-label="QR code with the address"><path fill="#fff" d="M-3-3h${n + 6}v${n + 6}h-${n + 6}z"/><path fill="#000000" shape-rendering="crispEdges" d="${d}"/></svg>`;
  return t.content.firstChild;
}

/** Builds the page. `ask` shows a question with a button; `poll` repeats something while the page is open. */
export async function sharePage({ ask, poll, tv, me }) {
  const [link, first] = await Promise.all([me.is_admin ? api("share/link", {}) : { urls: [] }, api("share")]);
  const grid = h("div", { className: "wall shared" }), coming = h("div", { className: "rows coming" }), empty = h("p", { className: "quiet" }, me.is_admin ? "Nothing shared yet. What you send shows up here for everyone who uses this MyTV." : "Nothing shared yet. What an administrator shares shows up here.");
  let last = "";

  function paint(d) {
    coming.replaceChildren(...d.coming.map(c => h("div", { className: "row send" }, h("div", null, h("b", { className: "busy" }, "Coming in: "), c.name), h("i", { className: "fill", style: { width: c.got / c.size * 100 + "%" } }))));
    const now = JSON.stringify([d.items, d.moving]);
    if (now === last) return;
    last = now;
    seen = d.items.filter(i => i.kind !== "video");
    empty.hidden = d.items.length > 0;
    grid.replaceChildren(...d.items.map(i => h("div", { className: "tile" },
      h("a", { className: "card", href: i.kind === "video" ? `#/watch/${i.item_id}` : `#/shared/${i.id}`, title: i.name },
        h("div", { className: "art square" }, i.thumb ? h("img", { src: i.kind === "video" ? `/api/items/${i.item_id}/image/thumb` : `/api/share/${i.id}/thumb`, alt: "", loading: "lazy" }) : h("span", { className: "glyph" }, icon(i.kind === "audio" ? "sound" : i.kind === "video" ? "film" : "photo")),
          i.kind === "video" && h("span", { className: "seen num" }, icon("play"), length(i.duration)),
          i.position > 0 && h("i", { className: "bar", style: { width: i.position / i.duration * 100 + "%" } })),
        h("div", { className: "name clip" }, i.name), h("div", { className: "small quiet clip" }, i.who ? `From ${i.who}` : "From the folder")),
      moveNote(d.moving?.[i.item_id]),
      h("div", { className: "tools" }, me.is_admin && i.kind === "video" && h("button", { className: "tool wide", type: "button", title: "Move to Films or Shows", "aria-label": `Move ${i.name} to Films or Shows`, onclick: () => moveDialog(i.item_id, refresh) }, icon("move"), "Move"),
        i.mine && h("button", { className: "tool", type: "button", title: "Delete", "aria-label": `Delete ${i.name}`, onclick: () => ask(`Delete ${i.name}?`, "It is deleted from the computer that runs MyTV. The original on your phone stays.", "Delete", async () => { await api(`share/${i.id}`, undefined, "DELETE"); refresh(); }) }, icon("x"))))));
  }
  const refresh = async () => paint(await api("share").catch(() => ({ items: seen, coming: [] })));
  paint(first);

  const [url, ...others] = link.urls;
  const plain = u => u.replace(/^https?:\/\//, "");
  const phone = h("div", { className: "qrbox" }, url && qr(url), h("div", null,
    h("h2", null, "Send from a phone"),
    !url ? h("p", { className: "warn" }, "Open MyTV with the address of the server instead of localhost, for example http://192.168.1.20:8787. Then a code for phones shows up here.")
      : link.only_here ? h("p", { className: "warn" }, "Phones can't get in now, because MyTV was started for this computer only. Start it without --host.")
      : h("ol", null, h("li", null, "Connect the phone to the same wifi."), h("li", null, "Point its camera at the code and open the page."), h("li", null, "Choose photos, videos or music.")),
    url && h("p", { className: "small quiet" }, "No account needed. The code works for two hours."),
    others.length > 0 && !link.only_here && h("details", { className: "small quiet" }, h("summary", null, "The page does not open"), h("p", null, "Your computer has more than one address. Try one of these codes:"), h("div", { className: "alts" }, others.slice(0, 3).map(o => h("figure", null, qr(o), h("figcaption", null, plain(o).split("/")[0])))),
      h("p", null, "Still nothing? In the Windows firewall, allow Python on private networks."))));

  const out = h("div", null, h("div", { className: "head" }, h("h1", null, "Share")),
    me.is_admin && h("section", { className: tv ? "" : "sharetop" }, !tv && h("div", { className: "here" }, h("h2", null, "Send from this device"), uploader({ onsent: refresh })), phone),
    h("section", null, h("div", { className: "sec" }, h("h2", null, "Shared")), coming, empty, grid),
    me.is_admin && h("p", { className: "small quiet" }, `The files are in ${link.folder}. You can also put files in that folder yourself.`));
  out.addEventListener("shown", () => poll(refresh, 2000));
  return out;
}

// ---- photos and music, full screen

export function closeViewer() {
  if (!viewer) return;
  document.removeEventListener("keydown", viewer.keys, true);
  viewer.remove();
  viewer = null;
  document.body.style.overflow = "";
}

export async function openShared(id) {
  closeViewer();
  if (!seen.length) seen = (await api("share").catch(() => ({ items: [] }))).items.filter(i => i.kind !== "video");
  const at = seen.findIndex(i => i.id === +id), it = seen[at];
  if (!it) { toast("This file is not shared any more."); location.replace("#/share"); return; }
  const go = d => { const n = seen[(at + d + seen.length) % seen.length]; if (n && n !== it) location.replace(`#/shared/${n.id}`); };
  const leave = () => window.cameFromApp() ? history.back() : location.replace("#/share");
  const b = (ic, label, fn, cls = "") => h("button", { className: "ib " + cls, type: "button", title: label, "aria-label": label, onclick: fn }, icon(ic));
  const src = `/api/share/${it.id}/file`;
  viewer = h("div", { className: "viewer", role: "dialog", "aria-label": it.name },
    it.kind === "photo" ? h("img", { src, alt: it.name, onerror: () => toast("This photo can't be shown.") })
      : h("div", { className: "tune" }, icon("sound"), h("h2", null, it.name), h("audio", { src, controls: true, autoplay: true, onended: () => go(1) })),
    h("div", { className: "vbar" }, b("back", "Back", leave), h("div", { className: "wide clip" }, it.name)),
    seen.length > 1 && [b("prev", "Previous", () => go(-1), "side-l"), b("nextone", "Next", () => go(1), "side-r")]);
  viewer.keys = e => {
    const act = { ArrowLeft: () => go(-1), ArrowRight: () => go(1), Escape: leave, Backspace: leave }[e.key];
    if (!act || e.ctrlKey || e.altKey || e.metaKey) return;
    e.preventDefault(); e.stopPropagation(); act();
  };
  document.addEventListener("keydown", viewer.keys, true);
  let x0 = null;
  viewer.addEventListener("touchstart", e => { x0 = e.touches.length === 1 ? e.touches[0].clientX : null; }, { passive: true });
  viewer.addEventListener("touchend", e => { const d = x0 == null ? 0 : e.changedTouches[0].clientX - x0; if (Math.abs(d) > 60) go(d < 0 ? 1 : -1); });
  document.body.style.overflow = "hidden";
  document.body.append(viewer);
  document.title = `${it.name} | MyTV`;
}
