// V6.2 home motion (Spec 11.4, Leo 2026-12-12): a particle jellyfish drawn on a canvas, and our own small jellyfish mascot.
// VAFX.mount(canvas) starts the animation and returns stop(); it pauses while the canvas is off screen and draws one still
// frame under prefers-reduced-motion. VAFX.mascot() returns the mascot's SVG markup (animated with CSS in style.css).
(function () {
  const PAL = [[124, 92, 255], [175, 90, 255], [70, 255, 140], [255, 120, 70], [255, 70, 170], [90, 160, 255]];
  let sprites = null;
  function makeSprites() {
    return PAL.map(([r, g, b]) => {
      const c = document.createElement('canvas'); c.width = c.height = 64;
      const x = c.getContext('2d'); const gr = x.createRadialGradient(32, 32, 0, 32, 32, 32);
      gr.addColorStop(0, `rgba(${r},${g},${b},1)`); gr.addColorStop(0.25, `rgba(${r},${g},${b},.55)`); gr.addColorStop(1, `rgba(${r},${g},${b},0)`);
      x.fillStyle = gr; x.fillRect(0, 0, 64, 64); return c;
    });
  }
  function particles() {
    const rnd = (a, b) => a + Math.random() * (b - a), P = [];
    for (let i = 0; i < 2400; i++) {               // the bell: points on a dome, colours in soft patches
      const u = Math.acos(1 - Math.random() * 0.95), v = rnd(0, Math.PI * 2);
      const g = Math.sin(v * 3) + Math.sin(u * 5 + v) * 0.8 + rnd(-0.9, 0.9);
      P.push({ k: 0, u, v, c: g > 1.1 ? 2 : (g < -1.2 ? 5 : (Math.random() < 0.55 ? 0 : 1)), j: rnd(-0.02, 0.02) });
    }
    for (let k = 0; k < 9; k++) {                    // tentacles: ribbons trailing behind the rim
      const v0 = k / 9 * Math.PI * 2, ph = rnd(0, 6);
      for (let i = 0; i < 300; i++) { const s = Math.random() ** 0.8; P.push({ k: 1, s, v: v0 + rnd(-0.12, 0.12), ph, w: rnd(-1, 1), c: s < 0.3 ? 1 : (s < 0.65 ? 4 : 3) }); }
    }
    for (let i = 0; i < 900; i++) P.push({ k: 2, s: Math.random(), v: rnd(0, Math.PI * 2), ph: rnd(0, 6), w: rnd(-1, 1), c: Math.random() < 0.6 ? 5 : 0 });
    return P;
  }
  function mount(cv) {
    if (!cv || !cv.getContext) return () => {};
    sprites = sprites || makeSprites();
    const cx = cv.getContext('2d'), P = particles();
    const still = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;
    let W = 0, H = 0, raf = 0, on = true, dead = false;
    const size = () => { const D = Math.min(window.devicePixelRatio || 1, 2); W = cv.clientWidth; H = cv.clientHeight; cv.width = W * D; cv.height = H * D; cx.setTransform(D, 0, 0, D, 0, 0); };
    const ro = new ResizeObserver(() => { size(); if (still) draw(performance.now()); }); ro.observe(cv); size();
    const io = new IntersectionObserver(([e]) => { on = e.isIntersecting; if (on && !still && !raf && !dead) raf = requestAnimationFrame(loop); }); io.observe(cv);
    function draw(ms) {
      const t = ms / 1000;
      cx.globalCompositeOperation = 'source-over'; cx.fillStyle = '#000'; cx.fillRect(0, 0, W, H);
      cx.globalCompositeOperation = 'lighter';
      const R = Math.min(W, H) * 0.24, ox = W * 0.36 + Math.sin(t * 0.13) * W * 0.03, oy = H * 0.34 + Math.sin(t * 0.21) * H * 0.03;
      const pulse = 1 + 0.07 * Math.sin(t * 1.6), tilt = 1.15 + Math.sin(t * 0.3) * 0.1, yaw = t * 0.25;
      const ct = Math.cos(tilt), st = Math.sin(tilt);
      for (const p of P) {
        let x, y, z;
        if (p.k === 0) { const r = R * (1 + (p.u > 1.1 ? pulse - 1 : (pulse - 1) * 0.4)); const rr = r * Math.sin(p.u) * (1 + p.j), a = p.v + yaw; x = rr * Math.cos(a); z = rr * Math.sin(a); y = -r * Math.cos(p.u) * 0.85; }
        else if (p.k === 1) { const rr = R * 0.95 * pulse, a = p.v + yaw, s = p.s; x = rr * Math.cos(a) * (1 - s * 0.55) + Math.sin(s * 7 - t * 2.2 + p.ph) * R * 0.28 * s; z = rr * Math.sin(a) * (1 - s * 0.55) + Math.cos(s * 5 - t * 1.7 + p.ph) * R * 0.2 * s; y = R * 3.2 * s + p.w * R * 0.05; }
        else { const a = p.v + yaw, s = p.s, rr = R * (1.05 - s * 0.2) * pulse; x = rr * Math.cos(a) + Math.sin(s * 12 - t * 3 + p.ph) * R * 0.06; z = rr * Math.sin(a); y = R * 0.05 + s * R * 1.1 + p.w * R * 0.02; }
        const X = x * ct - y * st, Y = x * st + y * ct, f = 900 / (900 + z), sx = ox + X * f, sy = oy + Y * f;
        if (sx < -40 || sx > W + 40 || sy < -40 || sy > H + 40) continue;
        const depth = Math.abs(z) / R, sz = (2.2 + depth * depth * 9) * f;
        cx.globalAlpha = Math.max(0.05, 0.85 - depth * 0.55) * (p.k === 2 ? 0.6 : 1);
        cx.drawImage(sprites[p.c], sx - sz, sy - sz, sz * 2, sz * 2);
      }
      cx.globalAlpha = 1;
    }
    function loop(ms) { raf = 0; if (dead) return; draw(ms); if (on && !still) raf = requestAnimationFrame(loop); }
    if (still) draw(4000); else raf = requestAnimationFrame(loop);
    return function stop() { dead = true; if (raf) cancelAnimationFrame(raf); ro.disconnect(); io.disconnect(); };
  }
  // our own mascot (not a copy of any product's character): lilac dome, smiling eyes, pale blue tentacles
  function mascot() {
    return `<svg class="mascot" viewBox="0 0 150 140" role="img" aria-label="小水母">
      <defs><radialGradient id="mgB" cx="38%" cy="30%" r="75%"><stop offset="0" stop-color="#E9DDFF"/><stop offset=".45" stop-color="#A98BFF"/><stop offset="1" stop-color="#4B2BD6"/></radialGradient>
      <linearGradient id="mgT" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#9FE8FF"/><stop offset="1" stop-color="#9FE8FF" stop-opacity="0"/></linearGradient>
      <filter id="mgG" x="-40%" y="-40%" width="180%" height="180%"><feGaussianBlur stdDeviation="4"/></filter></defs>
      <g fill="none" stroke="url(#mgT)" stroke-width="4" stroke-linecap="round">
        <path class="t" d="M48 78 C40 92 52 100 44 114 C40 122 46 128 42 134"/><path class="t" d="M62 82 C58 98 70 104 64 118 C61 126 66 130 64 136"/>
        <path class="t" d="M78 83 C82 98 72 106 78 120 C81 127 76 132 78 137"/><path class="t" d="M93 81 C100 95 90 103 97 116 C100 123 95 128 98 134"/>
        <path class="t" d="M106 76 C116 88 106 98 114 110 C118 116 113 122 116 128"/></g>
      <g class="bell"><ellipse cx="78" cy="56" rx="44" ry="34" fill="#7C5CFF" opacity=".55" filter="url(#mgG)"/>
        <path d="M34 72 C30 36 54 18 78 18 C102 18 126 36 122 72 C116 76 110 72 104 77 C98 72 92 79 86 75 C80 80 74 74 68 79 C62 74 56 79 50 74 C44 78 39 73 34 72 Z" fill="url(#mgB)"/>
        <ellipse cx="62" cy="34" rx="13" ry="7" fill="#fff" opacity=".55" transform="rotate(-20 62 34)"/>
        <path d="M60 54 q5 -6 10 0" stroke="#2A1560" stroke-width="3" fill="none" stroke-linecap="round"/><path d="M86 54 q5 -6 10 0" stroke="#2A1560" stroke-width="3" fill="none" stroke-linecap="round"/>
        <ellipse cx="56" cy="62" rx="5" ry="3" fill="#FF9AD5" opacity=".7"/><ellipse cx="100" cy="62" rx="5" ry="3" fill="#FF9AD5" opacity=".7"/>
        <path d="M74 62 q4 4 8 0" stroke="#2A1560" stroke-width="2.5" fill="none" stroke-linecap="round"/>
        <path class="spark" d="M112 26 l2 6 6 2 -6 2 -2 6 -2 -6 -6 -2 6 -2z" fill="#fff"/></g></svg>`;
  }
  window.VAFX = { mount, mascot };
})();
