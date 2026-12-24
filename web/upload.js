// Sends files to the computer that runs MyTV. Used in the app and on the page behind the QR code.
import { h, icon } from "./lib.js";

const wait = ms => new Promise(r => setTimeout(r, ms));
const size = b => b >= 1e9 ? `${(b / 1e9).toFixed(1)} GB` : b >= 1e6 ? `${Math.round(b / 1e6)} MB` : `${Math.max(1, Math.round(b / 1e3))} KB`;

/** A button to choose files plus a list that shows how far they are. */
export function uploader({ key = "", label = "Choose photos and videos", onsent } = {}) {
  const queue = [];
  let busy = false;
  const pick = h("input", { type: "file", multiple: true, accept: "image/*,video/*,audio/*,.mkv", hidden: true, onchange: () => { add([...pick.files]); pick.value = ""; } });
  const list = h("div", { className: "rows sends", "aria-live": "polite" });
  const note = h("p", { className: "small quiet", hidden: true }, "Keep this page open and your screen on until everything is sent.");
  const box = h("div", { className: "uploader" }, h("button", { className: "btn main big", type: "button", onclick: () => pick.click() }, icon("send"), label), pick, note, list);

  async function call(path, opts = {}) {
    const r = await fetch("/api/share/" + path, { ...opts, headers: { ...(key ? { "X-Share-Key": key } : {}), ...opts.headers } });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw Object.assign(new Error(typeof d.detail === "string" ? d.detail : "This file could not be sent."), { final: r.status < 500 });
    return d;
  }

  function add(files) {
    for (const file of files) {
      const text = h("div", { className: "small quiet num" }, "Waiting"), fill = h("i", { className: "fill" });
      const stop = h("button", { className: "btn square", type: "button", title: "Stop", "aria-label": `Stop sending ${file.name}`, onclick: () => { job.stopped = true; job.row.remove(); if (job.id) call(`send/${job.id}`, { method: "DELETE" }).catch(() => {}); } }, icon("x"));
      const again = h("button", { className: "btn", type: "button", hidden: true, onclick: () => { again.hidden = true; job.failed = false; queue.push(job); run(); } }, "Try again");
      const job = { file, text, fill, stop, again, row: h("div", { className: "row send" }, h("div", null, h("b", { className: "clip", style: { display: "block" } }, file.name), text), again, stop, fill) };
      queue.push(job);
      list.append(job.row);
    }
    run();
  }

  async function run() {
    if (busy) return;
    busy = true;
    note.hidden = false;
    let sent = 0;
    while (queue.length) {
      const job = queue.shift();
      if (job.stopped) continue;
      try {
        await send(job);
        if (job.stopped) continue;
        job.text.textContent = "On the TV";
        job.row.classList.add("ok");
        job.fill.style.width = "100%";
        job.stop.replaceWith(h("span", { className: "done" }, icon("check")));
        sent++;
        onsent?.();
      } catch (e) {
        if (job.stopped) continue;
        job.text.textContent = e.message;
        job.text.classList.add("warn");
        job.fill.style.width = "0";
        job.id = null;
        job.again.hidden = false;
      }
    }
    note.hidden = true;
    busy = false;
  }

  /** Runs `fn` again for up to two minutes when the wifi drops. */
  async function steady(job, fn) {
    for (let n = 0; ; n++) {
      try { return await fn(); } catch (e) {
        if (e.final || job.stopped || n >= 25) throw e.final || job.stopped ? e : new Error("The connection to the computer was lost.");
        job.text.textContent = "Connection lost, trying again";
        await wait(Math.min(1000 * (n + 1), 5000));
        if (job.id) { const s = await call(`send/${job.id}`).catch(x => { if (x.final) throw x; return null; }); if (s) job.at = s; if (s?.done) return s; }
      }
    }
  }

  async function send(job) {
    const { file } = job;
    job.text.classList.remove("warn");
    job.at = await steady(job, () => call("send", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: file.name || "photo.jpg", size: file.size }) }));
    job.id = job.at.id;
    const began = performance.now();
    while (!job.at.done && !job.stopped) {
      const from = job.at.got, piece = await file.slice(from, from + job.at.piece).arrayBuffer().catch(() => { throw new Error("Your phone could not open this file. Choose it again."); });
      if (from + piece.byteLength >= file.size) job.text.textContent = "Getting it ready";
      job.at = await steady(job, () => call(`send/${job.id}?offset=${job.at.got}`, { method: "PUT", body: job.at.got === from ? piece : file.slice(job.at.got, job.at.got + job.at.piece) }));
      const got = job.at.got, speed = got / (performance.now() - began) * 1000, left = (file.size - got) / speed;
      job.fill.style.width = got / file.size * 100 + "%";
      if (!job.at.done) job.text.textContent = `${size(got)} of ${size(file.size)}${left > 20 ? `, about ${left > 90 ? `${Math.round(left / 60)} min` : `${Math.round(left / 10) * 10} s`} left` : ""}`;
    }
    if (job.at.error) throw new Error(job.at.error);
  }

  box.addEventListener("dragover", e => e.preventDefault());
  box.addEventListener("drop", e => { e.preventDefault(); add([...e.dataTransfer.files]); });
  window.addEventListener("beforeunload", e => { if (busy) e.preventDefault(); });
  return box;
}
