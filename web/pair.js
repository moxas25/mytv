// What the screen and the phone share when a phone is the remote.
import { h, icon, choice, ApiError, store } from "./lib.js";

export async function call(path, key, body, signal, more) {
  let r;
  try {
    r = await fetch("/api/remote/" + path, { method: body ? "POST" : "GET", signal, keepalive: path === "bye",
      headers: { ...more, ...(key && { "X-Remote-Key": key }), ...(body && { "Content-Type": "application/json" }) }, body: body && JSON.stringify(body) });
  } catch (e) {
    if (e.name === "AbortError") throw e;
    throw new ApiError("Can't reach MyTV. Is this device on the same wifi?", 0);
  }
  const d = await r.json().catch(() => null);
  if (!r.ok) throw new ApiError(typeof d?.detail === "string" ? d.detail : "That did not work. Try again.", r.status);
  return d;
}

/** A question that may take a while to answer. A phone or computer that slept can wait for ever on a dead line, so there is a limit. */
export async function poll(path, key, signal, ms, more) {
  const c = new AbortController(), stop = () => c.abort();
  let late = false;
  const t = setTimeout(() => { late = true; stop(); }, ms);
  signal.addEventListener("abort", stop);
  try { return await call(path, key, null, c.signal, more); } catch (e) {
    if (late) throw new ApiError("Can't reach MyTV. Is this device on the same wifi?", 0);
    throw e;
  } finally { clearTimeout(t); signal.removeEventListener("abort", stop); }
}

/** The screen that this device is the remote of: {key, name}. */
export const paired = { get: () => store.get("pad", null), set: v => store.set("pad", v) };

/** What this phone was used for last, "watch" or "remote", so that it opens there again. */
export const use = { get: () => store.get("use", null), set: v => store.set("use", v) };

export const join = code => become("join", { code });
async function become(how, what) {
  const old = paired.get(), r = await call(how, null, what);
  if (old) call("leave", old.key, {}).catch(() => {});
  paired.set(r);
}

export function pinForm(done) {
  const err = h("p", { className: "err", role: "alert" });
  const pin = h("input", { className: "pin num", inputMode: "numeric", autocomplete: "one-time-code", placeholder: "000 000", "aria-label": "PIN on the screen", maxLength: 7, required: true });
  const go = h("button", { className: "btn main big" }, "Connect");
  const send = async e => {
    e?.preventDefault();
    if (go.disabled) return;
    go.disabled = true; err.textContent = "";
    try { await join(pin.value); done(); } catch (x) { err.textContent = x.message; pin.select(); }
    go.disabled = false;
  };
  pin.addEventListener("input", e => {
    const d = pin.value.replace(/\D/g, "").slice(0, 6);
    if (e.inputType?.startsWith("delete")) return;
    pin.value = d.length > 3 ? `${d.slice(0, 3)} ${d.slice(3)}` : d;
    if (d.length === 6) send();
  });
  return h("form", { className: "pinform", onsubmit: send }, pin, go, err);
}

/** Everything to become the remote: choose a screen by its address when you are signed in, or type the PIN it shows. `own`: the key of this screen, which is not in the list. */
export function waysIn(done, own) {
  const list = h("div", { className: "myscreens" }), say = h("p", { className: "small quiet", role: "status" }), or = h("b", { className: "or" });
  const form = pinForm(done), other = h("button", { type: "button", className: "link", hidden: true, onclick: () => { chosen = null; guest = false; paint(); } }, "Choose another screen");
  let all = null, chosen = null, had = "", out = false, guest = false;
  async function look() {
    if (chosen || out) return;
    const now = await call("near", own).catch(e => { if (e.status === 401) { out = true; paint(); } else form.hidden = false; return null; });
    if (!now || chosen || JSON.stringify(now) === had) return;
    had = JSON.stringify(now); all = now; form.hidden = false;
    paint();
  }
  function paint() {
    const at = document.activeElement?.dataset?.id;
    other.hidden = !chosen; say.textContent = "";
    if (chosen) {
      list.replaceChildren(h("p", null, h("b", null, chosen.name), chosen.ip && h("span", { className: "num" }, ` (${chosen.ip})`), " shows a code now. Type it here."));
      or.textContent = "";
      form.querySelector("input").focus();
      return;
    }
    if (out) {
      form.hidden = !guest;
      list.replaceChildren(...(guest ? [h("p", null, "Choose the remote icon on the TV or computer. Type the PIN you see there."), form]
        : [h("p", { className: "quiet" }, "How do you want to connect?"), choice("keys", "Guest", "Type the PIN from the TV", () => { guest = true; paint(); form.querySelector("input").focus(); }), choice("lock", "Sign in", "Choose your TV or computer from a list", "./?to=remote")]));
      other.hidden = !guest; other.textContent = "Another way to connect";
      return;
    }
    list.replaceChildren(...(all?.length ? [h("b", null, "Choose your screen"), h("div", { className: "rows" }, all.map(row))] : all ? [h("p", { className: "small quiet" }, "No screen found yet. Open MyTV on your TV or computer and sign in there. It then appears here.")] : []));
    or.textContent = all?.length ? "Or type the PIN of a screen" : "";
    if (at) list.querySelector(`[data-id="${at}"]`)?.focus();
  }
  const row = s => h("button", { type: "button", className: "row", "data-id": s.id, onclick: async e => {
    const b = e.currentTarget;
    b.disabled = true; say.textContent = "";
    try {
      if (s.mine) { await become("take", { id: s.id }); return done(); }
      await call("ask", null, { id: s.id });
      chosen = s; paint();
    } catch (x) { say.textContent = x.message; b.disabled = false; }
  } }, icon("remote"), h("div", null, h("b", null, s.name), h("div", { className: "small quiet clip num" }, [s.ip, s.title].filter(Boolean).join(", "))), h("span", { className: "goto" }, s.mine ? "Connect" : s.busy ? "In use" : "Show code"));
  form.hidden = true; // until it is clear whether someone is signed in
  look();
  let seen = false;
  const again = setInterval(() => { if (list.isConnected) { seen = true; look(); } else if (seen) clearInterval(again); }, 3000);
  return h("div", { className: "waysin" }, list, say, or, form, other);
}
