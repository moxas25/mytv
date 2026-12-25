// What the screen and the phone share when a phone is the remote.
import { h, ApiError, store } from "./lib.js";

export async function call(path, key, body, signal) {
  let r;
  try {
    r = await fetch("/api/remote/" + path, { method: body ? "POST" : "GET", signal, keepalive: path === "bye",
      headers: { ...(key && { "X-Remote-Key": key }), ...(body && { "Content-Type": "application/json" }) }, body: body && JSON.stringify(body) });
  } catch (e) {
    if (e.name === "AbortError") throw e;
    throw new ApiError("Can't reach MyTV. Is this device on the same wifi?", 0);
  }
  const d = await r.json().catch(() => null);
  if (!r.ok) throw new ApiError(typeof d?.detail === "string" ? d.detail : "That did not work. Try again.", r.status);
  return d;
}

/** The screen that this device is the remote of: {key, name}. */
export const paired = { get: () => store.get("pad", null), set: v => store.set("pad", v) };

export async function join(code) {
  const old = paired.get(), r = await call("join", null, { code });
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
