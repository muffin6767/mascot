// MascotVideo — plays a mascot from pre-rendered clips (the Meta Muse approach).
// The mascot is modelled, furred and animated in Blender and rendered in Cycles.
//
//   import { MascotVideo } from './mascot-video.js';
//   const pom = await MascotVideo.create(el, { base: 'pom/' });
//   pom.setState('thinking');   // idle | listening | thinking | talking | happy | oops | sleeping | wake
//   pom.boop();
//
// How changes stay seamless: every state has a loop plus short "in" and "out" clips
// that blend through one shared neutral pose. Loops return to their base pose at known
// exit frames (clips.json). On a state change the player waits for the next exit frame,
// holds it, and starts the next clip on the very next presented frame:
//   A loop --(exit)--> A_out --> B_in --> B loop
// so poses always line up and nothing pops.

export const MASCOT_STATES = ['idle', 'listening', 'thinking', 'talking', 'happy', 'oops', 'sleeping', 'wake'];

const SAFARI = /^((?!chrome|android|crios|fxios|edg).)*safari/i.test(navigator.userAgent);
const EXT = SAFARI ? '.mp4' : '.webm';
const RVFC = 'requestVideoFrameCallback' in HTMLVideoElement.prototype;

export class MascotVideo {
  static async create(el, opts = {}) {
    const base = opts.base || 'pom/';
    const manifest = await (await fetch(base + 'clips.json', { cache: 'no-cache' })).json();
    return new MascotVideo(el, { ...opts, base, manifest });
  }

  constructor(el, opts) {
    this.el = el;
    this.base = opts.base;
    this.m = opts.manifest;
    this.fps = this.m.fps || 30;
    this.zoom = opts.zoom || 1.12;
    this.target = 'idle';
    this.t = 0;
    this.s = { lean: 0, vlean: 0, sx: 1, vsx: 0, sy: 1, vsy: 0, dy: 0, vdy: 0 };
    this.ptr = { x: 0, at: -9 };

    const wrap = this.wrap = document.createElement('div');
    wrap.style.cssText = 'position:absolute;inset:0;transform-origin:50% 80%;will-change:transform';
    wrap.setAttribute('role', 'img');
    wrap.setAttribute('aria-label', opts.label || 'Mascot');
    this.shadow = document.createElement('div');
    this.shadow.style.cssText = 'position:absolute;top:auto;left:30%;right:30%;bottom:13%;height:6%;border-radius:50%;background:radial-gradient(closest-side,rgba(58,10,32,.22),rgba(58,10,32,0))';
    el.appendChild(this.shadow);
    el.appendChild(wrap);

    // one <video> per clip; only the idle loop loads eagerly, the rest warm up after
    this.v = {};
    const names = new Set(['wake']);
    for (const st of Object.values(this.m.states)) { names.add(st.loop); if (st.in) { names.add(st.in); names.add(st.out); } }
    for (const n of names) {
      const v = document.createElement('video');
      v.muted = true; v.playsInline = true; v.preload = n === 'idle' ? 'auto' : 'none';
      v.loop = !!this.m.states[n] && this.m.states[n].loop === n;
      v.setAttribute('aria-hidden', 'true');
      v.style.cssText = 'position:absolute;inset:0;width:100%;height:100%;object-fit:contain;opacity:0';
      v.src = this.base + n + EXT + (this.m.version ? '?v=' + this.m.version : '');
      wrap.appendChild(v);
      this.v[n] = v;
    }
    this.cur = null;           // { name, kind: 'loop' | 'in' | 'out' | 'wake', state }
    this._show({ name: 'idle', kind: 'loop', state: 'idle' }, 0);
    const warm = [...names].filter((n) => n !== 'idle');
    const next = () => {
      const n = warm.shift();
      if (!n) return;
      const v = this.v[n];
      if (v.preload !== 'auto') { v.preload = 'auto'; v.load(); }
      let done = false;
      const go = () => { if (!done) { done = true; next(); } };
      v.addEventListener('canplaythrough', go, { once: true });
      setTimeout(go, 1500);
    };
    setTimeout(next, 400);

    this._move = (ev) => {
      const b = el.getBoundingClientRect();
      this.ptr = { x: Math.max(-1, Math.min(1, (ev.clientX - b.left - b.width / 2) / (b.width * 0.9))), at: this.t };
    };
    window.addEventListener('pointermove', this._move, { passive: true });
    this.last = performance.now();
    this._loop = (now) => { this._step(now); this.raf = requestAnimationFrame(this._loop); };
    this.raf = requestAnimationFrame(this._loop);
    this._vis = () => { const v = this.cur && this.v[this.cur.name]; if (v) { if (document.hidden) v.pause(); else v.play().catch(() => {}); } };
    document.addEventListener('visibilitychange', this._vis);
  }

  get state() { return this.target; }

  setState(id) {
    if (!MASCOT_STATES.includes(id)) return;
    this.s.vsy -= 1.0; this.s.vsx += 0.8;       // a touch of anticipation the moment it's asked
    if (id === 'wake') { this._wake(); return; }
    this.target = id;
    if (this.cur && this.cur.kind === 'loop' && this.cur.state !== id) this._armExit();
  }

  boop() { this.s.vsy -= 3.2; this.s.vsx += 2.4; this.s.vdy -= 150; }

  destroy() {
    cancelAnimationFrame(this.raf);
    window.removeEventListener('pointermove', this._move);
    document.removeEventListener('visibilitychange', this._vis);
    this.wrap.remove(); this.shadow.remove();
  }

  // ---- sequencing -------------------------------------------------------------
  _nextAfter(cur) {
    const T = this.target, S = this.m.states;
    if (cur.kind === 'loop') return cur.state === 'idle' ? { name: S[T].in, kind: 'in', state: T } : { name: S[cur.state].out, kind: 'out', state: 'idle' };
    if (cur.kind === 'in') return T === cur.state ? { name: S[T].loop, kind: 'loop', state: T } : { name: S[cur.state].out, kind: 'out', state: 'idle' };
    // after an out clip or the wake clip the mascot is at the neutral pose
    return T === 'idle' ? { name: 'idle', kind: 'loop', state: 'idle' } : { name: S[T].in, kind: 'in', state: T };
  }

  _armExit() {
    if (this._armed === this.cur) return;
    const token = this._armed = this.cur;
    const v = this.v[token.name], st = this.m.states[token.state];
    const n = Math.round(st.duration * this.fps);
    const exits = st.exits.map((e) => Math.round(e * this.fps) % n);
    let lastF = null;
    const check = (mediaTime) => {
      if (this.cur !== token) return false;
      if (this.target === token.state) { this._armed = null; return false; }
      const f = Math.round(mediaTime * this.fps) % n;
      if (lastF !== null && lastF !== f) {
        for (const e of exits) {
          const crossed = lastF < f ? (e > lastF && e <= f) : (e > lastF || e <= f);
          if (crossed) { this._go(this._nextAfter(token)); return false; }
        }
      }
      lastF = f;
      return true;
    };
    if (RVFC) {
      const cb = (now, meta) => { if (check(meta.mediaTime)) v.requestVideoFrameCallback(cb); };
      v.requestVideoFrameCallback(cb);
    } else {
      const poll = () => { if (check(v.currentTime)) requestAnimationFrame(poll); };
      requestAnimationFrame(poll);
    }
  }

  _go(next) {
    const prev = this.cur && this.v[this.cur.name];
    if (prev) prev.pause();                       // hold the matching frame until the next clip is ready
    // a loop entered from a transition starts one frame in: the transition already showed frame 0
    this._show(next, next.kind === 'loop' ? 1 : 0, prev);
  }

  _show(next, startFrame, prev) {
    const v = this.v[next.name];
    this.cur = next;
    this._armed = null;
    if (v.preload !== 'auto') { v.preload = 'auto'; v.load(); }
    const start = () => {
      if (this.cur !== next) return;
      try { v.currentTime = startFrame / this.fps; } catch (_) { /* not seekable yet */ }
      v.play().catch(() => {});
      const reveal = () => { v.style.opacity = '1'; if (prev && prev !== v) prev.style.opacity = '0'; };
      if (RVFC) v.requestVideoFrameCallback(reveal); else v.addEventListener('playing', reveal, { once: true });
      if (next.kind === 'loop') { if (this.target !== next.state) this._armExit(); }
      else v.onended = () => { if (this.cur === next) this._go(this._nextAfter(next)); };
    };
    if (v.readyState >= 2) start(); else v.addEventListener('loadeddata', start, { once: true });
  }

  _wake() {
    // the entrance: the mascot pops out of a tiny curled seed (it starts small, so it cuts in)
    this.target = 'idle';
    const prev = this.cur && this.v[this.cur.name];
    if (prev) prev.pause();
    this._show({ name: 'wake', kind: 'wake', state: 'idle' }, 0, prev);
  }

  _step(now) {
    const dt = Math.min(0.033, (now - this.last) / 1000);
    this.last = now; this.t += dt;
    const s = this.s, sp = (k, tg, K, C) => { const v = 'v' + k; s[v] += (K * (tg - s[k]) - C * s[v]) * dt; s[k] += s[v] * dt; };
    const leanTo = this.target === 'sleeping' ? 0 : (this.t - this.ptr.at < 1.6 ? this.ptr.x : 0) * 3;
    sp('lean', leanTo, 60, 11); sp('sx', 1, 260, 10); sp('sy', 1, 260, 10); sp('dy', 0, 200, 14);
    this.wrap.style.transform = `translateY(${s.dy.toFixed(1)}px) rotate(${s.lean.toFixed(2)}deg) scale(${(s.sx * this.zoom).toFixed(3)},${(s.sy * this.zoom).toFixed(3)})`;
    this.shadow.style.opacity = String(Math.max(0.3, 1 + s.dy / 120));
  }
}
