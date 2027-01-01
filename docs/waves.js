// A perspective field of points. Distances are measured from the glass mark
// rather than the viewport center, so the same scene works on narrow screens.
(() => {
  const canvas = document.querySelector('#waves');
  const ctx = canvas.getContext('2d');
  if (!ctx) return;
  const scene = canvas.parentElement;
  const mark = scene.querySelector('.ruby');
  const control = document.querySelector('#motion');
  const preference = matchMedia('(prefers-reduced-motion: reduce)');
  const dust = Array.from({ length: 310 }, () => ({
    x: Math.random(), y: Math.random(), depth: Math.random(), drift: Math.random() * 6.28
  }));
  let width, height, origin, field;
  let time = 0, frame, last, visible = true, paused = preference.matches;
  let mouse = 0, target = 0;

  function resize() {
    const scale = Math.min(window.devicePixelRatio || 1, 2);
    width = scene.clientWidth;
    height = scene.clientHeight;
    origin = mark.offsetLeft;
    canvas.width = Math.round(width * scale);
    canvas.height = Math.round(height * scale);
    ctx.setTransform(scale, 0, 0, scale, 0, 0);
    // Precompute the stationary perspective projection and the falloff.
    field = [];
    const compact = width < 690;
    const rows = compact ? 40 : 58;
    for (let row = 0; row < rows; row++) {
      const z = row / rows;
      const spacing = (compact ? 4 : 5.5) * (0.74 + 1.12 * z);
      const fade = Math.sin(Math.PI * z) ** 1.12;
      for (let col = Math.floor(-origin / spacing); col <= (width - origin) / spacing; col++) {
        const x = origin + col * spacing;
        const dx = (x - origin) / height;
        const d = Math.sqrt(dx * dx + (z - .54) ** 2 * 1.6);
        const outer = Math.min(1, Math.abs(dx) * 1.05);
        const strength = compact ? .8 : Math.min(1, .24 + (x / width) ** 2 * 1.7);
        const crest = Math.exp(-((dx - .56) ** 2) * 7) * .22 + Math.exp(-((dx + .72) ** 2) * 14) * .095;
        const y = .67 + z * .34 - crest * (1.48 - 1.15 * z);
        field.push({ x, y, d, dx, z, outer, alpha: fade * strength, size: (compact ? .72 : .92) + z * .81 });
      }
    }
    draw();
  }

  function draw() {
    ctx.clearRect(0, 0, width, height);
    ctx.fillStyle = '#ff233b';
    const t = time;
    mouse += (target - mouse) * .045;
    for (const p of field) {
      const ripple = Math.cos(26 * p.d - t * 1.7);
      const swell = Math.sin(p.dx * 5 + p.z * 4.2 + t * .51 + mouse * .3);
      const slope = Math.cos(p.dx * 8.3 - p.z * 5 + t * .41);
      const lift = (swell * .079 + slope * .035) * p.outer + .014 * ripple;
      const y = height * (p.y + lift + .024 * Math.sin(p.z * 9 + p.dx * 3 + t * .38));
      const glint = (.5 + .5 * Math.sin(p.z * 14 - p.dx * 3 + t * .67)) ** 4;
      ctx.globalAlpha = p.alpha * (.34 + .15 * ripple + .49 * glint);
      ctx.fillRect(p.x, y, p.size, p.size);
    }
    // Light ripples directly beneath the tip.
    const radius = Math.min(width * .36, height * .39);
    const base = height * (width < 690 ? .865 : .847);
    for (let i = 0; i < 4; i++) {
      const life = (i / 4 + t * .1) % 1;
      ctx.beginPath();
      ctx.ellipse(origin, base, radius * (.18 + life), radius * (.018 + life * .145), 0, 0, Math.PI * 2);
      ctx.globalAlpha = .41 * (1 - life) ** 2;
      ctx.strokeStyle = '#ff3248';
      ctx.lineWidth = .8;
      ctx.stroke();
    }
    for (const p of dust) {
      const x = origin + (p.x - .5) * height * 1.65 + Math.sin(t * .42 + p.drift) * 10 + mouse * p.depth * 13;
      const v = (p.y + 1 - (t * (.01 + .024 * p.depth)) % 1) % 1;
      const y = height * v;
      const size = .45 + p.depth ** 4 * 1.8;
      const light = (.6 + .39 * Math.sin(p.drift + t * 1.2)) * Math.sin(v * Math.PI);
      ctx.globalAlpha = light * (.3 + .68 * p.depth);
      ctx.fillRect(x, y, size, size);
      if (size > 1.6) {
        ctx.globalAlpha = light * .09;
        ctx.fillRect(x - size, y - size, size * 3, size * 3);
      }
    }
    ctx.globalAlpha = 1;
  }

  function tick(now) {
    if (now - last >= 1000 / 32) {
      time += Math.min(now - last, 75) / 1000;
      last = now;
      draw();
    }
    frame = requestAnimationFrame(tick);
  }

  function sync() {
    cancelAnimationFrame(frame);
    const active = visible && !paused && !document.hidden;
    scene.closest('.hero').classList.toggle('still', !active);
    scene.closest('.hero').classList.toggle('motion-enabled', active);
    if (active) {
      last = performance.now();
      frame = requestAnimationFrame(tick);
    }
    const pt = document.documentElement.lang === 'pt-BR';
    control.title = paused ? (pt ? 'Animar' : 'Play animation') : (pt ? 'Pausar animação' : 'Pause animation');
    control.setAttribute('aria-label', control.title);
    control.querySelector('use').setAttribute('href', paused ? '#play' : '#pause');
  }

  control.hidden = false;
  control.addEventListener('click', () => { paused = !paused; sync(); });
  preference.addEventListener('change', e => { paused = e.matches; sync(); });
  document.addEventListener('visibilitychange', sync);
  document.addEventListener('languagechange', sync);
  scene.parentElement.addEventListener('pointermove', e => { target = (e.clientX - origin) / width; });
  scene.parentElement.addEventListener('pointerleave', () => { target = 0; });
  new ResizeObserver(resize).observe(scene);
  new IntersectionObserver(([entry]) => { visible = entry.isIntersecting; sync(); }).observe(scene);
  resize();
  sync();
})();
