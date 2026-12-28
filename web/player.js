// The player, for files and for live channels.
import { h, icon, api, toast, hms, clock, store, channelRow, star, flag, marks } from "./lib.js";
import { recordNow } from "./record.js";
import { remote } from "./keys.js";
import { findDialog, lookDialog } from "./subs.js";
import { show as rest } from "./idle.js";
import { full, isFull, leaveFull } from "./full.js";

const root = document.getElementById("player");
const Hls = window.Hls;
let P = null;                 // the player that is open, if any
export const zap = { list: [] }; // channels last shown, for channel up and down
let unseen = 0;               // episodes that started by themselves since someone last touched anything
const ASK_AFTER = 3, GIVE_UP = 10 * 60e3;
let sleep = null;             // the sleep timer: {until} in ms, or {after: true} for the end of this film or episode. It goes along to the next one.
let shift = { id: 0, by: 0 }; // subtitles of this film that come too early or too late

const caps = (() => {
  const M = window.ManagedMediaSource || window.MediaSource;
  const can = t => { try { return !!M?.isTypeSupported(t); } catch { return false; } };
  return {
    hevc: can('video/mp4; codecs="hvc1.1.6.L120.90"') && can('video/mp4; codecs="hvc1.2.4.L120.90"'),
    av1: can('video/mp4; codecs="av01.0.08M.08"'),
    webm: !!document.createElement("video").canPlayType('video/webm; codecs="vp9,opus"'),
  };
})();

const QUALITY = [["original", "Original"], ["1080", "1080p"], ["720", "720p"], ["480", "480p, for slow connections"]];

// A tap that only brings the controls back must not press what is under the finger.
root.addEventListener("click", e => { if (P?.swallow) { P.swallow = false; e.stopPropagation(); e.preventDefault(); } }, true);

/** `next`: another one follows right away. */
export function closePlayer(next) {
  if (!P) return;
  P.close();
  P = null;
  if (!next && full.mine && document.fullscreenElement && !remote()) document.exitFullscreen().catch(() => {}); // from the couch you can't get it back
}
/** The small picture in the corner, that goes on while you look around. */
export const isMini = () => !!P?.mini;
export const grow = () => { if (P?.mini) location.hash = P.live ? `#/channel/${P.channelId}` : `#/watch/${P.item?.id}`; };

/** For a phone that is the remote: what is on, and its buttons. */
export function nowPlaying() {
  if (!P) return null;
  const v = P.video, long = P.live ? 0 : P.duration();
  return { id: `${P.kind}${P.item?.id ?? P.channelId ?? ""}`, live: P.live, title: P.titleEl.textContent, sub: P.subEl.textContent, ch: P.channelId, paused: v.paused, muted: v.muted, vol: Math.round(v.volume * 20) / 20, next: !!P.item?.next, mini: !!P.mini, long: Math.round(long), pos: long ? Math.round(P.pending || P.now()) : 0 };
}
export function playerDo(what, v) {
  if (!P) return;
  unseen = 0;
  const p = P;
  ({ toggle: () => p.toggle(), back10: () => p.live || p.jump(-10), fwd10: () => p.live || p.jump(10), next: () => p.next(), mute: () => p.mute(), up: () => p.live && p.zap(-1), down: () => p.live && p.zap(1),
    louder: () => p.volume(.05), softer: () => p.volume(-.05), mini: () => p.minimize(), seek: () => p.live || p.seekTo(Math.min(v, Math.max(0, p.duration() - 1))) })[what]?.();
  P?.showUi();
}

export async function openItem(id, start, mini) {
  if (!mini && P?.mini && P.item?.id === +id) { // the one in the corner
    P.enlarge();
    if (start != null) P.seekTo(start);
    return;
  }
  closePlayer(true);
  const p = P = new Player("item");
  if (mini) p.shrink();
  try {
    const item = await api(`items/${id}`);
    if (P !== p) return;
    p.item = item;
    p.setTitle(item.kind === "episode" ? item.show_title : item.title, item.kind === "episode" ? `S${item.season} E${item.episode}, ${item.title}` : item.year || "");
    p.audio = item.prefs?.audio ? p.track(item.prefs.audio) : null;
    const want = item.prefs?.subs ?? store.get("subs", "");
    p.sub = want ? item.subs.findIndex(s => (s.lang || s.label) === want) : -1;
    p.nextBtn.hidden = !item.next;
    await p.load(start ?? item.position ?? 0);
  } catch (e) { if (P === p) p.fail(e.message); }
}

export async function openChannel(id, mini) {
  const same = P && P.kind === "live";
  if (same && P.mini && !mini) {
    P.enlarge();
    if (P.channelId === +id) return;
  }
  if (!same) closePlayer(true);
  const p = P = same ? P : new Player("live");
  p.channelId = +id;
  p.forced = false;
  p.retries = 0;
  p.showUi();
  await p.loadChannel();
}

class Player {
  constructor(kind) {
    this.kind = kind;
    this.live = kind === "live";
    this.turn = 0;            // goes up with every load, so late answers can be ignored
    this.offset = 0;
    this.quality = store.get("quality", "original");
    this.build();
    root.hidden = false;
    document.body.style.overflow = "hidden";
    this.keys = e => this.onKey(e);
    document.addEventListener("keydown", this.keys, true);
    this.pageHide = () => this.saveProgress(true);
    window.addEventListener("pagehide", this.pageHide);
    this.touched = () => { unseen = 0; };
    root.addEventListener("pointerdown", this.touched, true);
    document.addEventListener("keydown", this.touched, true);
    this.timer = setInterval(() => this.everySecond(), 1000);
    this.ticks = 0;
    this.showUi();
  }

  // ---- building
  build() {
    const b = (ic, label, fn, extra = {}) => h("button", { className: "ib", type: "button", title: label, "aria-label": label, ...extra, onclick: e => { e.stopPropagation(); fn(e); } }, ic && icon(ic));
    this.video = h("video", { playsInline: true, autoplay: true });
    this.video.volume = store.get("volume", 1);
    this.video.muted = store.get("muted", false);
    this.titleEl = h("div", { className: "wide clip" });
    this.subEl = h("div", { className: "small clip" });
    this.sleepBtn = b("moon", "Sleep timer", () => this.toggleMenu(true), { hidden: true, className: "ib sleeping" });
    this.sleepBtn.append(this.sleepText = h("span", { className: "num" }));
    this.playBtn = b("pause", "Pause", () => this.toggle());
    this.nextBtn = b("next", "Next episode", () => this.next(), { hidden: true });
    this.muteBtn = b(this.video.muted ? "mute" : "sound", "Sound on or off", () => this.mute(), { className: "ib wide-only" });
    this.fullBtn = b("full", "Full screen", () => this.full());
    const less = cls => b("mini", "Minimize, and look around", () => this.minimize(), { className: `ib ${cls}` });
    this.vol = h("input", { type: "range", className: "vol", min: 0, max: 1, step: .05, value: this.video.volume, "aria-label": "Volume",
      oninput: () => { this.video.muted = false; this.video.volume = +this.vol.value; } });
    this.timeEl = h("span", { className: "time" });
    this.seek = h("input", { type: "range", min: 0, max: 1000, step: 1, value: 0, "aria-label": "Position", hidden: this.live });
    this.seek.addEventListener("input", () => { this.dragging = true; this.showUi(); this.paintSeek(this.seek.value / 1000 * this.duration()); });
    this.seek.addEventListener("change", () => { this.dragging = false; this.seekTo(this.seek.value / 1000 * this.duration()); this.seek.blur(); });
    this.liveBtn = b(null, "Go to live", () => this.goLive(), { hidden: !this.live });
    this.liveBtn.append(this.liveTag = h("span", { className: "live on" }, "Live"));
    const ten = (ic, label, s) => { const x = b(ic, label, () => this.jump(s)); x.append(h("span", { className: "ten" }, "10")); return x; };

    this.favSlot = h("span");
    this.ui = h("div", { className: "ui" },
      h("div", { className: "bar1" }, b("back", "Back", () => this.leave()), h("div", null, this.titleEl, this.subEl), this.favSlot, less("phone-only")),
      h("div", { className: "bar2" }, this.seek,
        h("div", { className: "ctl" },
          this.playBtn,
          this.live ? [b("up", "Previous channel", () => this.zap(-1)), b("down", "Next channel", () => this.zap(1))]
            : [ten("rew", "Back 10 seconds", -10), ten("fwd", "Forward 10 seconds", 10)],
          this.nextBtn, this.muteBtn, this.vol, this.timeEl, this.liveBtn, h("span", { className: "gap" }), this.sleepBtn,
          this.live && window.isAdmin && (this.recBtn = b("rec", "Record", () => this.channel && recordNow(this.channel, () => this.paintRec()), { className: "ib recbtn" })),
          this.live && b("list", "Channels", () => this.toggleSide()),
          b("subs", this.live ? "Quality and sleep timer" : "Subtitles, sound, quality and sleep timer", () => this.toggleMenu()), less("wide-only"), this.fullBtn)));
    this.spin = h("div", { className: "spin" });
    this.over = h("div");
    this.miniName = h("span", { className: "clip" });
    this.miniPlay = b("pause", "Pause", () => this.toggle());
    this.miniUi = h("div", { className: "miniui", role: "group", "aria-label": "Playing in the corner" }, h("button", { type: "button", className: "big", title: "Make it big again", "aria-label": "Make it big again", onclick: grow }, icon("full")),
      this.miniPlay, b("x", "Stop and close", () => closePlayer()), this.miniName);
    root.replaceChildren(this.video, this.ui, this.spin, this.over, this.miniUi);

    this.ui.addEventListener("click", e => {
      if (e.target !== this.ui) return;
      if (this.menu || this.side) return this.closePanels();
      if (this.touch) this.hideUi(); else this.toggle();
    });
    this.ui.addEventListener("dblclick", e => { if (e.target === this.ui && !this.touch) this.full(); });
    root.onpointerdown = e => {
      if (this.mini) return;
      this.touch = e.pointerType === "touch";
      if (root.classList.contains("idle")) { this.showUi(); if (this.touch) this.swallow = true; }
    };
    root.onpointermove = e => { if (e.pointerType !== "touch") this.showUi(); };

    const v = this.video;
    v.addEventListener("playing", () => { this.spin.hidden = true; this.started = true; this.showUi(); });
    v.addEventListener("waiting", () => { this.spin.hidden = false; });
    v.addEventListener("seeked", () => { if (v.readyState > 2) this.spin.hidden = true; });
    v.addEventListener("canplay", () => { this.spin.hidden = true; });
    v.addEventListener("play", () => this.paintPlay());
    v.addEventListener("pause", () => { this.paintPlay(); this.showUi(); this.saveProgress(); });
    v.addEventListener("timeupdate", () => { if (!this.dragging && !this.pending) this.paintSeek(this.now()); });
    v.addEventListener("ended", () => this.ended());
    v.addEventListener("volumechange", () => {
      store.set("volume", v.volume);
      if (!this.forcedMute) store.set("muted", v.muted);
      this.muteBtn.replaceChildren(icon(v.muted ? "mute" : "sound"));
      if (!v.muted) { this.forcedMute = false; this.soundBtn?.remove(); }
    });
    v.addEventListener("error", () => { if (!this.hls && v.getAttribute("src")) this.trouble(); });
    this.onFs = () => {
      const on = isFull();
      this.fullBtn.replaceChildren(icon(on ? "small" : "full"));
      this.fullBtn.title = on ? "Leave full screen" : "Full screen";
      this.fullBtn.setAttribute("aria-label", this.fullBtn.title);
    };
    this.onFs();
    window.addEventListener("fullchange", this.onFs);
  }

  setTitle(a, b) { this.titleEl.replaceChildren(...[flag(this.titleFlag), a].filter(Boolean)); this.subEl.textContent = b; this.miniName.textContent = a; document.title = `${a} | MyTV`; }

  // ---- loading
  detach() {
    this.hls?.destroy();
    this.hls = null;
    this.video.querySelectorAll("track").forEach(t => t.remove());
    this.video.removeAttribute("src");
    this.video.load();
  }

  async load(start, force = this.forced) {
    const turn = ++this.turn;
    this.forced = !!force;
    this.started = false;
    this.pending = start || .001;
    this.at = start;
    this.spin.hidden = false;
    this.over.replaceChildren();
    this.detach();
    this.paintSeek(start);
    const old = this.session;
    this.session = null;
    let r;
    try {
      r = await api(`items/${this.item.id}/play`, { start, audio: this.audio, quality: this.quality, force: this.forced, caps, old });
    } catch (e) { if (turn === this.turn && P === this) this.fail(e.message, () => this.load(start)); return; }
    if (turn !== this.turn || P !== this) { if (r.session) api(`stream/${r.session}/stop`, {}).catch(() => {}); return; }
    this.session = r.session;
    this.mode = r.mode;
    this.offset = r.offset;
    this.audio = r.audio;
    this.attach(r, Math.max(0, start - r.offset));
    this.pending = 0;
    this.addSubs();
  }

  async loadChannel() {
    const turn = ++this.turn, id = this.channelId;
    this.started = false;
    this.spin.hidden = false;
    this.over.replaceChildren();
    this.detach();
    const old = this.session;
    this.session = null;
    const known = zap.list.find(c => c.id === id);
    this.titleFlag = known?.flag;
    this.setTitle(known?.name || "", known?.now?.title || "");
    api(`live/channels/${id}`).then(c => {
      if (turn !== this.turn || P !== this) return;
      this.channel = c;
      this.favSlot.replaceChildren(star(c.fav, on => api(`live/channels/${id}/fav`, { on }), c.name));
      this.paintProgramme();
      marks.load().then(() => this.paintRec());
    }).catch(() => {});
    let r;
    try {
      r = await api(`live/channels/${id}/play`, { quality: this.quality, force: !!this.forced, caps, old });
    } catch (e) { if (turn === this.turn && P === this) this.fail(e.message, () => this.loadChannel()); return; }
    if (turn !== this.turn || P !== this) { if (r.session) api(`stream/${r.session}/stop`, {}).catch(() => {}); return; }
    this.session = r.session;
    if (r.shared) toast("Someone else is watching this channel too, so you get the same picture quality.");
    this.attach(r, -1);
  }

  attach(r, at) {
    const v = this.video;
    this.attached = Date.now();
    if (r.mode === "direct") {
      v.src = r.url;
      if (at > 0) v.addEventListener("loadedmetadata", () => { v.currentTime = at; }, { once: true });
    } else if (Hls?.isSupported()) {
      const hls = this.hls = new Hls({
        startPosition: at, maxBufferLength: 30, maxMaxBufferLength: 60, backBufferLength: 90,
        liveSyncDurationCount: 2, liveDurationInfinity: true, enableWorker: true,
        fragLoadPolicy: { default: { maxTimeToFirstByteMs: 15000, maxLoadTimeMs: 60000, timeoutRetry: { maxNumRetry: 2, retryDelayMs: 0, maxRetryDelayMs: 0 }, errorRetry: { maxNumRetry: 3, retryDelayMs: 500, maxRetryDelayMs: 4000 } } },
      });
      hls.on(Hls.Events.ERROR, (_e, d) => {
        if (this.hls !== hls || !(d.fatal || d.details === "bufferAddCodecError")) return;
        console.info("Playback problem:", d.type, d.details, d.response?.code || "", d.error?.message || "");
        if (d.details === "bufferAddCodecError") return this.trouble();
        if (this.mended && Date.now() - this.mended < 1500) return; // more of the same, from before the repair
        if (d.type === Hls.ErrorTypes.MEDIA_ERROR && !this.mended && !this.live) { this.mended = Date.now(); hls.recoverMediaError(); }
        else this.trouble(d.type === Hls.ErrorTypes.MEDIA_ERROR);
      });
      hls.loadSource(r.url);
      hls.attachMedia(v);
    } else {  // older Safari plays HLS by itself
      v.src = r.url;
      if (at >= 0) v.addEventListener("loadedmetadata", () => { v.currentTime = at; }, { once: true });
    }
    v.play().catch(e => {
      if (e.name !== "NotAllowedError") return;
      // The browser wants a tap before it plays sound: start silent and ask for that tap.
      this.forcedMute = true;
      v.muted = true;
      v.play().catch(() => {});
      this.soundBtn = h("button", { className: "btn main sound", type: "button", onclick: () => { v.muted = false; v.play(); } }, icon("sound"), "Turn on sound");
      root.append(this.soundBtn);
    });
  }

  /** Playback broke: try again, and convert the video if the browser could not decode it. */
  trouble(decoding = true) {
    this.retries = (this.retries || 0) + 1;
    this.lastTrouble = Date.now();
    this.mended = 0;
    if (this.retries > 3) return this.fail(this.live ? "This channel stopped sending video." : "This video keeps stopping.", () => { this.retries = 0; this.live ? this.loadChannel() : this.load(this.at); });
    if (decoding && (!this.live || this.retries > 1)) this.forced = true;
    this.live ? this.loadChannel() : this.load(this.at || 0);
  }

  fail(text, again) {
    this.spin.hidden = true;
    this.showUi();
    this.over.replaceChildren(h("div", { className: "oops", role: "alert" }, h("p", null, text),
      h("div", { className: "acts" }, again && h("button", { className: "btn main", type: "button", onclick: again }, "Try again"),
        this.live && h("button", { className: "btn", type: "button", onclick: () => this.toggleSide() }, "Other channels"),
        h("button", { className: "btn", type: "button", onclick: () => this.leave() }, "Go back"))));
  }

  addSubs() {
    this.video.querySelectorAll("track").forEach(t => t.remove());
    if (this.live || !(this.sub >= 0)) return;
    const s = this.item.subs[this.sub];
    const t = h("track", { kind: "subtitles", label: s.label, src: `/api/items/${this.item.id}/subs/${this.sub}.vtt?offset=${this.offset - this.shiftNow()}` });
    t.addEventListener("error", () => toast("These subtitles can't be read."));
    // Lift the text a little, so the controls don't cover it.
    t.addEventListener("load", () => { for (const c of t.track.cues || []) if (c.line === "auto") c.line = -3; });
    this.video.append(t);
    t.track.mode = "showing";
  }

  shiftNow() { return shift.id === this.item.id ? shift.by : 0; }

  // ---- position
  duration() { return this.item?.duration || this.video.duration || 0; }
  now() { return this.offset + this.video.currentTime; }

  seekTo(t) {
    t = Math.max(0, Math.min(t, this.duration() - 2));
    this.at = t;
    const v = this.video, local = t - this.offset;
    if (this.mode === "direct") { v.currentTime = t; return; }
    const ready = this.hls ? this.hls.levels?.[0]?.details?.totalduration || 0 : v.seekable.length ? v.seekable.end(0) : 0;
    if (local >= 0 && local > v.currentTime - 300 && local < ready - 1) { v.currentTime = local; return; }
    this.load(t);
  }

  jump(s) {
    if (this.live) { this.video.currentTime += s; return; }
    // Several quick presses become one seek.
    this.pending = Math.max(0, Math.min((this.pending || this.now()) + s, this.duration() - 2)) || .001;
    this.paintSeek(this.pending);
    this.showUi();
    clearTimeout(this.jumpTimer);
    this.jumpTimer = setTimeout(() => { const t = this.pending; this.pending = 0; this.seekTo(t); }, 400);
  }

  goLive() {
    const s = this.hls?.liveSyncPosition ?? (this.video.seekable.length ? this.video.seekable.end(0) - 4 : null);
    if (s != null) this.video.currentTime = s;
    this.video.play();
  }

  paintSeek(t) {
    const d = this.duration();
    if (!this.live && !this.pending) this.at = t;
    if (this.live || !d) return;
    this.seek.value = t / d * 1000;
    this.seek.style.setProperty("--p", t / d * 100 + "%");
    this.seek.setAttribute("aria-valuetext", `${hms(t)} of ${hms(d)}`);
    this.timeEl.textContent = `${hms(t)} / ${hms(d)}`;
  }

  paintPlay() {
    const p = this.video.paused;
    for (const x of [this.playBtn, this.miniPlay]) {
      x.replaceChildren(icon(p ? "play" : "pause"));
      x.title = p ? "Play" : "Pause";
      x.setAttribute("aria-label", x.title);
    }
  }

  paintRec() {
    if (!this.recBtn) return; // only an administrator records
    const on = !!marks.busy(this.channelId);
    this.recBtn.classList.toggle("on", on);
    this.recBtn.title = on ? "Being recorded" : "Record";
    this.recBtn.setAttribute("aria-label", this.recBtn.title);
  }

  paintProgramme() {
    const c = this.channel, t = Date.now() / 1000;
    if (!c) return;
    const p = c.programmes.find(x => x.start <= t && x.stop > t), n = c.programmes.find(x => x.start > t);
    this.titleFlag = c.flag;
    this.setTitle(c.name, p ? `${clock(p.start)} to ${clock(p.stop)}  ${p.title}${n ? `, then ${n.title}` : ""}` : c.grp);
  }

  everySecond() {
    const v = this.video;
    this.ticks++;
    if (this.retries && !this.video.paused && Date.now() - this.lastTrouble > 60000) this.retries = 0;
    if (this.ticks % 20 === 0 && this.session) api(`stream/${this.session}/alive`, {}).catch(() => {});
    // Some browsers fail to decode without saying so.
    if (this.session && !this.started && v.readyState < 3 && Date.now() - this.attached > 15000) { this.attached = Date.now(); this.trouble(); }
    this.minding();
    if (this.live) {
      if (this.ticks % 30 === 0) { this.paintProgramme(); marks.load().then(() => P === this && this.paintRec()); }
      const edge = this.hls?.liveSyncPosition;
      this.liveTag.classList.toggle("on", !this.video.paused && (edge == null || edge - this.video.currentTime < 12));
    } else {
      if (this.ticks % 10 === 0 && !this.video.paused) this.saveProgress();
      this.offerNext();
      this.offerSkip();
    }
  }

  // ---- things that show up by themselves: the next episode, skip the intro, still watching
  /** Puts a box with buttons in the corner. With a remote its first button is selected right away. */
  pop(el) {
    root.append(el);
    if (remote() && !this.menu && !this.side && !this.mini) el.querySelector("button")?.focus({ preventScroll: true });
    return el;
  }
  drop(name) { this[name]?.remove(); this[name] = null; }

  /** The sleep timer: a word a minute before, and then everything stops. */
  minding() {
    const left = sleep?.until ? sleep.until - Date.now() : null;
    this.sleepBtn.hidden = !sleep;
    this.sleepText.textContent = left != null ? `${Math.max(1, Math.ceil(left / 60e3))} min` : "";
    if (left != null && left <= 0) return this.goSleep();
    if (left != null && left < 60e3 && !this.nap && this.mini) toast("The sleep timer stops this in a minute");
    if (left != null && left < 60e3 && !this.nap) this.nap = this.pop(h("div", { className: "skipbox" }, h("button", { className: "btn main", type: "button", onclick: () => { sleep = { until: Date.now() + 30 * 60e3 }; this.drop("nap"); toast("30 more minutes"); this.minding(); } }, icon("moon"), "Stops in a minute. 30 more?")));
    if (left == null || left >= 60e3) this.drop("nap");
  }
  goSleep() {
    sleep = null;
    this.saveProgress();
    this.video.pause();
    this.leave();
    rest(true);
  }

  offerNext() {
    const d = this.duration(), left = d - this.now(), n = this.item?.next;
    const show = this.started && !this.pending && n && !this.stay && !sleep?.after && left > 0 && left < Math.min(40, d * .15);
    if (!show) return this.drop("upnext");
    if (!this.upnext) {
      this.count = h("span", { className: "num" });
      const pic = n.thumb && h("img", { src: `/api/items/${n.id}/image/thumb`, alt: "", onerror: e => e.target.remove() });
      this.drop("skip");
      this.upnext = this.pop(h("div", { className: "upnext", role: "group", "aria-label": "Next episode" }, h("div", { className: "pic" }, pic),
        h("div", { className: "say" }, h("div", { className: "small" }, this.count), h("div", { className: "t clip" }, `S${n.season} E${n.episode}, ${n.title}`),
          h("div", { className: "acts" }, h("button", { className: "btn main", type: "button", onclick: () => this.next() }, icon("play"), "Play now"),
            h("button", { className: "btn", type: "button", onclick: () => { this.stay = true; this.drop("upnext"); this.showUi(); } }, "Stop after this one")))));
    }
    this.count.textContent = this.asks() || this.video.paused ? "Next episode" : `Next episode in ${Math.max(1, Math.round(left / (this.video.playbackRate || 1)))} s`;
  }

  offerSkip() {
    const it = this.item;
    if (!it || it.kind !== "episode" || !this.started || this.pending) return;
    const t = this.now();
    if (!it.intro) { // still being looked for
      if (t < 660 && this.ticks % 6 === 0 && !this.asking4intro) {
        this.asking4intro = true;
        api(`items/${it.id}/intro`).then(r => { it.intro = r.intro; }).catch(() => {}).finally(() => { this.asking4intro = false; });
      }
      return;
    }
    const { start, end } = it.intro, on = end != null && t >= start - .5 && t < end - 3 && !this.skipped;
    if (!on) return this.drop("skip");
    const go = () => { this.skipped = true; this.drop("skip"); this.seekTo(end); this.at = end; };
    if (store.get("autoskip", false)) { go(); return toast("Intro skipped"); }
    this.skip ||= this.pop(h("div", { className: "skipbox" }, h("button", { className: "btn main", type: "button", onclick: go }, icon("next"), "Skip intro")));
  }

  /** Nobody touched anything for a few episodes: ask before going on. */
  asks() { return store.get("still", true) && unseen >= ASK_AFTER; }
  stillThere() {
    this.drop("upnext");
    this.spin.hidden = true;
    const n = this.item.next;
    this.asking = this.pop(h("div", { className: "still", role: "alertdialog", "aria-label": "Are you still watching?" }, h("h2", null, "Are you still watching?"),
      h("p", null, `Next is S${n.season} E${n.episode} of ${this.item.show_title}.`),
      h("div", { className: "acts" }, h("button", { className: "btn main", type: "button", onclick: () => this.next() }, icon("play"), "Keep watching"), h("button", { className: "btn", type: "button", onclick: () => this.leave() }, "Stop"))));
    if (!remote()) this.asking.querySelector("button").focus({ preventScroll: true });
    this.giveUp = setTimeout(() => this.leave(), GIVE_UP);
  }

  saveProgress(leaving) {
    if (leaving && this.session) navigator.sendBeacon?.(`/api/stream/${this.session}/stop`);
    if (this.live || !this.item || !this.started || !(this.at > 5)) return;
    fetch(`/api/items/${this.item.id}/progress`, { method: "POST", keepalive: true, headers: { "Content-Type": "application/json" }, body: JSON.stringify({ position: this.at }) }).catch(() => {});
  }

  ended() {
    if (this.live) return;
    this.at = this.duration();
    this.saveProgress();
    if (sleep?.after) return this.goSleep();
    if (!this.item.next || this.stay) return this.leave();
    if (this.asks()) return this.stillThere();
    unseen++;
    this.next();
  }

  // ---- actions
  toggle() { this.video.paused ? this.video.play().catch(() => {}) : this.video.pause(); }
  mute() { this.video.muted = !this.video.muted; }
  next() {
    if (!this.item?.next) return;
    if (this.mini) return openItem(this.item.next.id, undefined, true);
    location.replace(`#/watch/${this.item.next.id}`);
  }
  leave() {
    if (this.mini) return closePlayer();
    this.back();
  }
  back() { history.length > 1 && window.cameFromApp?.() ? history.back() : location.replace(this.live ? "#/live" : `#/item/${this.item?.parent_id || this.item?.id || ""}`); }
  async zap(step) {
    let list = zap.list;
    if (!list.some(c => c.id === this.channelId)) {
      list = zap.list = await api(`live/channels?limit=200&group=${encodeURIComponent(this.channel?.grp || "")}`).catch(() => []);
    }
    if (list.length < 2) return;
    const i = list.findIndex(c => c.id === this.channelId);
    const to = list[(i + step + list.length) % list.length].id;
    if (this.mini) return openChannel(to, true);
    location.replace(`#/channel/${to}`);
  }
  full() {
    const page = document.documentElement;
    if (isFull()) leaveFull().then(ok => ok || toast("Press F11 to leave full screen"));
    else if (page.requestFullscreen) page.requestFullscreen().then(() => { full.mine = true; return screen.orientation?.lock?.("landscape").catch(() => {}); }).catch(() => {});
    else this.video.webkitEnterFullscreen?.();
  }

  // ---- panels
  closePanels() { this.menu?.remove(); this.side?.remove(); this.menu = this.side = null; this.showUi(); }

  /** Remembers a language: for the whole show, or for all films on this screen. */
  keep(what, value) {
    if (this.item.kind !== "episode") { if (what === "subs") store.set("subs", value); return; }
    this.item.prefs = { ...this.item.prefs, [what]: value };
    api(`items/${this.item.id}/prefs`, { [what]: value }).catch(() => {});
  }
  /** The sound track that fits a remembered choice best: the same name, or else the same language. */
  track(want) {
    const [lang, ...rest] = want.split("|"), list = this.item.audio, name = rest.join("|");
    return (list.find(a => a.lang === lang && a.title === name) || (lang && list.find(a => a.lang === lang)))?.index ?? null;
  }

  toggleMenu(toSleep) {
    if (this.menu) return this.closePanels();
    this.closePanels();
    const row = (on, label, fn) => h("button", { type: "button", "aria-pressed": String(on), onclick: () => { this.closePanels(); fn(); } }, icon("check"), label);
    const link = (ic, label, fn) => h("button", { type: "button", className: "act", onclick: () => { this.closePanels(); fn(); } }, icon(ic), label);
    const parts = [];
    if (!this.live && this.item) {
      parts.push(h("h3", null, "Subtitles"), row(this.sub < 0, "Off", () => { this.sub = -1; this.keep("subs", ""); this.addSubs(); }),
        this.item.subs.map((s, i) => row(this.sub === i, s.label, () => { this.sub = i; this.keep("subs", s.lang || s.label); this.addSubs(); })),
        window.isAdmin && link("search", "Find subtitles", () => findDialog(this.item, window.isAdmin, (subs, at) => { if (P !== this) return; this.item.subs = subs; this.sub = at; this.keep("subs", subs[at]?.lang || ""); this.addSubs(); }).catch(e => toast(e.message))),
        link("edit", this.sub >= 0 ? "Size, color and timing" : "Size and color", () => lookDialog(this.sub >= 0 && { get: () => this.shiftNow(), set: by => { shift = { id: this.item.id, by }; this.addSubs(); } })));
      if (this.item.audio.length > 1) parts.push(h("h3", null, "Sound"), this.item.audio.map((a, i) => row(this.audio === a.index,
        [a.language || `Track ${i + 1}`, a.title, a.channels].filter(Boolean).join(", "), () => { this.audio = a.index; this.keep("audio", `${a.lang}|${a.title}`); this.load(this.now()); })));
    }
    const height = this.item?.video?.height || 9999;
    parts.push(h("h3", null, "Quality"), QUALITY.filter(([k]) => k === "original" || +k < height).map(([k, l]) => row(this.quality === k, l, () => {
      this.quality = k; store.set("quality", k); this.live ? this.loadChannel() : this.load(this.now());
    })));
    const min = sleep?.min, nap = (label, next, on) => row(on, label, () => { sleep = next; this.minding(); toast(!next ? "Sleep timer off" : next.after ? `Stops after this ${this.item.kind === "episode" ? "episode" : "film"}` : `Stops at ${clock(next.until / 1000)}`); });
    const first = h("h3", null, "Sleep timer");
    parts.push(first, nap("Off", null, !sleep), [30, 60, 90].map(m => nap(`${m} minutes`, { until: Date.now() + m * 60e3, min: m }, min === m)), !this.live && this.item ? nap(`After this ${this.item.kind === "episode" ? "episode" : "film"}`, { after: true }, !!sleep?.after) : "");
    root.append(this.menu = h("div", { className: "menu" }, parts));
    if (toSleep) first.scrollIntoView({ block: "start" });
    (toSleep ? first.nextElementSibling : this.menu.querySelector("button"))?.focus({ preventScroll: true });
  }

  async toggleSide() {
    if (this.side) return this.closePanels();
    this.closePanels();
    const box = h("div", { className: "listing" });
    const pick = h("select", { "aria-label": "Channel group", onchange: () => fill() });
    const close = h("button", { className: "btn square", type: "button", "aria-label": "Close", onclick: () => this.closePanels() }, icon("x"));
    const side = this.side = h("div", { className: "side" }, h("div", { className: "sec" }, pick, close), box);
    root.append(side);
    const [folders, groups, favs] = await Promise.all([api("live/folders").catch(() => []), api("live/groups").catch(() => []), api("live/channels?fav=true&limit=200").catch(() => [])]);
    pick.append(...[...(favs.length ? [h("option", { value: "*" }, "Favourites")] : []), folders.length > 1 && h("optgroup", { label: "Folders" }, folders.map(f => h("option", { value: `folder:${f.id}` }, f.name))), h("optgroup", { label: "Categories" }, groups.map(g => h("option", { value: g.name }, g.name)))].filter(Boolean));
    pick.value = favs.some(c => c.id === this.channelId) || !this.channel ? (favs.length ? "*" : groups[0]?.name) : this.channel.grp;
    const fill = async () => {
      const list = pick.value === "*" ? favs : await api(`live/channels?limit=200&${pick.value.startsWith("folder:") ? `folder=${pick.value.slice(7)}` : `group=${encodeURIComponent(pick.value)}`}`).catch(() => []);
      box.replaceChildren(...list.map(c => channelRow(c, { here: c.id === this.channelId, open: x => { zap.list = list; this.closePanels(); location.replace(`#/channel/${x.id}`); } })));
      box.querySelector(".here")?.scrollIntoView({ block: "center" });
      if (remote() && document.activeElement !== pick) (box.querySelector(".here .cover") || box.querySelector(".cover") || pick).focus({ preventScroll: true });
    };
    fill();
  }

  // ---- showing and hiding, keys
  /** Into the corner, and back to the page this film was opened from. */
  minimize() {
    if (this.mini) return;
    full.mine = false; // you go on in full screen
    this.shrink();
    this.back();
  }
  shrink() {
    this.mini = true;
    this.closePanels();
    document.activeElement?.blur?.();
    root.classList.add("mini");
    root.classList.remove("idle");
    document.documentElement.classList.add("has-mini");
    document.body.style.overflow = "";
  }
  enlarge() {
    this.mini = false;
    document.activeElement?.blur?.();
    root.classList.remove("mini");
    document.documentElement.classList.remove("has-mini");
    document.body.style.overflow = "hidden";
    document.title = `${this.titleEl.textContent} | MyTV`;
    this.showUi();
  }

  showUi() {
    root.classList.remove("idle");
    clearTimeout(this.hideTimer);
    this.hideTimer = setTimeout(() => this.hideUi(), 3500);
  }
  hideUi() { if (!this.mini && !this.video.paused && !this.menu && !this.side && !this.dragging && this.started) root.classList.add("idle"); }

  onKey(e) {
    if (this.mini) { if (e.key === "MediaPlayPause") { e.preventDefault(); this.toggle(); } return; } // the keys are for the page now
    if (e.ctrlKey || e.metaKey || e.altKey || document.querySelector("dialog[open]")) return;
    const onButton = document.activeElement?.closest?.("#player button, #player a, #player select");
    const hidden = root.classList.contains("idle");
    const box = this.asking || this.nap || this.upnext || this.skip;
    if (box && !this.menu && !this.side && box.contains(document.activeElement)) {
      const all = [...box.querySelectorAll("button")], at = all.indexOf(document.activeElement), no = () => { e.preventDefault(); e.stopPropagation(); };
      if (e.key === "ArrowLeft" || e.key === "ArrowRight") { if (all.length > 1) { no(); return all[Math.max(0, Math.min(all.length - 1, at + (e.key === "ArrowRight" ? 1 : -1)))].focus(); } document.activeElement.blur(); }
      else if (e.key === "Enter" || e.key === " ") return e.stopPropagation(); // the button does its work
      else if (e.key === "Escape" || e.key === "Backspace") { no(); if (box === this.nap) return box.remove(); if (box !== this.skip) return all.at(-1).click(); this.skipped = true; return this.drop("skip"); }
      else if (this.asking) return no();
      else document.activeElement.blur();
    } else if (this.asking && !["Escape", "Backspace"].includes(e.key)) { this.asking.querySelector("button").focus(); e.preventDefault(); return e.stopPropagation(); }
    if (remote() && !this.menu && !this.side) {
      // With a remote: down goes to the buttons, left and right walk along them, up goes back to the picture. On a channel OK, left and right go there too.
      // The phone has its own buttons for the channels, so there every arrow goes to the buttons. Up and down of a real remote change the channel.
      const buttons = [...root.querySelectorAll(".bar2 .ctl .ib")].filter(x => x.offsetParent && !x.disabled), at = hidden ? -1 : buttons.indexOf(document.activeElement);
      const go = x => { e.preventDefault(); e.stopPropagation(); x ? x.focus() : document.activeElement.blur(); this.showUi(); };
      if (at >= 0) {
        if (e.key === "ArrowLeft") return go(buttons[Math.max(0, at - 1)]);
        if (e.key === "ArrowRight") return go(buttons[Math.min(buttons.length - 1, at + 1)]);
        if (["ArrowUp", "ArrowDown", "Escape", "Backspace"].includes(e.key)) return go(null);
      } else if (this.live ? ["Enter", "ArrowLeft", "ArrowRight"].includes(e.key) || (!e.isTrusted && ["ArrowUp", "ArrowDown"].includes(e.key)) : e.key === "ArrowDown") return go(buttons[0]);
      else if (hidden) document.activeElement?.blur?.();
    }
    const act = {
      " ": () => this.toggle(), k: () => this.toggle(), Enter: () => this.toggle(), MediaPlayPause: () => this.toggle(),
      ArrowLeft: () => this.jump(-10), ArrowRight: () => this.jump(10), j: () => this.jump(-10), l: () => this.jump(10),
      ArrowUp: () => this.live ? this.zap(-1) : this.volume(.1), ArrowDown: () => this.live ? this.zap(1) : this.volume(-.1),
      ChannelUp: () => this.zap(-1), ChannelDown: () => this.zap(1), PageUp: () => this.live && this.zap(-1), PageDown: () => this.live && this.zap(1),
      f: () => this.full(), i: () => this.minimize(), m: () => this.mute(), n: () => this.next(),
      Escape: () => this.menu || this.side ? this.closePanels() : full.mine && document.fullscreenElement ? document.exitFullscreen() : this.leave(),
      Backspace: () => this.menu || this.side ? this.closePanels() : this.leave(),
    }[e.key];
    if (!act) { if (e.key === "Tab") this.showUi(); return; }
    if ((e.key === " " || e.key === "Enter") && onButton && !hidden) return this.showUi();
    if ((this.menu || this.side) && !["Escape", "Backspace"].includes(e.key)) return; // arrow keys move through the panel
    e.preventDefault(); e.stopPropagation();
    this.showUi();
    act();
  }
  volume(d) { const v = this.video; v.muted = false; v.volume = Math.max(0, Math.min(1, v.volume + d)); this.vol.value = v.volume; }

  close() {
    this.saveProgress();
    this.turn++;
    clearInterval(this.timer); clearTimeout(this.hideTimer); clearTimeout(this.jumpTimer);
    document.removeEventListener("keydown", this.keys, true);
    document.removeEventListener("keydown", this.touched, true);
    root.removeEventListener("pointerdown", this.touched, true);
    clearTimeout(this.giveUp);
    window.removeEventListener("fullchange", this.onFs);
    window.removeEventListener("pagehide", this.pageHide);
    this.detach();
    if (this.session) api(`stream/${this.session}/stop`, {}).catch(() => {});
    document.documentElement.classList.remove("has-mini");
    root.hidden = true;
    root.classList.remove("idle", "mini");
    root.replaceChildren();
    document.body.style.overflow = "";
  }
}
