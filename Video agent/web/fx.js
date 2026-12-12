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
  // Offset the waves so the tips trail the bell on each stroke.
  function mascot() {
    const threads = Array.from({length: 19}, (_, i) => {
      const x = 26 + i * 3.7, y = 94 + 30 * Math.sin(i * 1.7)**2;
      const end = x + 15 + (i % 5) * 6;
      const wave = a => `M${x} 63 C${x+a} 86 ${end-a} 76 ${end} ${y-12} S${end+18+a} ${y+8} ${end+9} ${y-3}`;
      return `<path class="t" d="${wave(8)}" stroke="${['#b484ff','#69adff','#fa8bff'][i%3]}" stroke-width="${i%4 ? .55 : 1.6}" opacity="${i%3 ? .85 : .52}" style="animation-delay:-${i*.31}s">
        <animate attributeName="d" dur="${2.1+i%5*.29}s" begin="-${i*.27}s" values="${wave(8)};${wave(-12)};${wave(8)}" repeatCount="indefinite"/></path>`;
    }).join("");
    return `<svg class="mascot" viewBox="0 0 150 140" role="img" aria-label="小水母">
      <defs>
        <radialGradient id="mgB" cx=".42" cy=".74" r=".75">
          <stop stop-color="#090425"/><stop offset=".55" stop-color="#240978"/>
          <stop offset=".8" stop-color="#3820ec"/><stop offset=".96" stop-color="#298dff"/><stop offset="1" stop-color="#abfdff"/>
        </radialGradient>
        <linearGradient id="mgR"><stop stop-color="#5935fd"/><stop offset=".52" stop-color="#ffcaff"/><stop offset="1" stop-color="#8227ff"/></linearGradient>
      </defs>
      <g fill="none">${threads}</g>
      <g class="bell">
        <ellipse cx="62" cy="66" rx="42" ry="7" fill="#ae48ff" style="filter:blur(4px)"/>
        <path d="M19 58 C13 0 95 -4 101 51 Q113 56 103 60 Q100 70 91 65 Q86 76 77 69 Q66 78 57 72 Q46 78 38 70 Q29 75 23 67 Q10 66 19 58Z" fill="url(#mgB)" stroke="url(#mgR)" stroke-width="1.5"/>
        <path d="M17 62 Q24 72 31 67 Q39 76 47 70 Q59 79 70 70 Q83 74 89 64 Q103 69 105 57" stroke="#f6a6ff" fill="none"/>
        <path d="M41 22 Q65 8 85 31 Q66 17 41 22" fill="#aaffff"/>
        <g fill="#070317" stroke="#a672ff" stroke-width=".85"><ellipse cx="29" cy="54" rx="4.7" ry="6.5"/><circle cx="62" cy="56" r="7"/></g>
        <circle cx="40" cy="30" r="1.5" fill="white"/><circle class="spark" cx="84" cy="37" r="1.6" fill="#afffff"/>
      </g></svg>`;
  }
  window.VAFX = { mount, mascot };
})();
