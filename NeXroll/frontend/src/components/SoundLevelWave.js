import React, { useEffect, useRef } from 'react';

// Shown while Sound Correction levels or restores a preroll: a digital
// (LED-segment) sound wave scrolls right to left through a "leveling head".
// To the right it is the sound as it is now (too loud spills past the target
// lines, too quiet stays small); to the left of the head it comes out at the
// target. Leveling is one gain for the whole file, so the wave keeps its shape
// and only its size changes. Restore runs the other way round.

// The target lines sit at this fraction of the half-height.
export const TARGET_AMP = 0.5;
const BAR = 3; // bar width, CSS px
const GAP = 2; // space between bars
const SEG = 3; // LED segment height
const SEG_GAP = 1.5;
const SPEED = 52; // px per second the sound moves left
const HEAD = 0.58; // where the head sits, as a fraction of the width

// A repeatable 0..1 per bar, so a bar keeps its height as it scrolls.
function noise(n) {
  const x = Math.sin(n * 127.1 + 311.7) * 43758.5453;
  return x - Math.floor(x);
}

/**
 * A music-like envelope (beats, jitter, a gentle swell) in 0.12..1 for bar i.
 * No long quiet passages: the sound coming in must always look as loud or as
 * quiet as it is, next to what comes out.
 */
export function waveShape(i) {
  const beat = Math.abs(Math.sin(i * 0.21)) ** 0.6;
  const swell = 0.86 + 0.14 * Math.sin(i * 0.037);
  return Math.max(0.12, Math.min(1, (0.3 + 0.45 * noise(i) + 0.3 * beat) * swell));
}

/**
 * How much bigger (above 1) or smaller the sound at `lufs` draws than the
 * same sound at `target`: the real gain, held to what fits the picture.
 * Unknown levels draw as too loud, the usual case.
 */
export function waveScale(lufs, target) {
  if (typeof lufs !== 'number' || typeof target !== 'number') return 1.7;
  return Math.max(0.3, Math.min(2.1, 10 ** ((lufs - target) / 20)));
}

function prefersReducedMotion() {
  return typeof window !== 'undefined' && typeof window.matchMedia === 'function'
    && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

/**
 * inScale: the size of the sound entering on the right (waveScale of its
 * level now); outScale: the size leaving on the left (1 = at the target).
 * paused slows the wave nearly to a stop (waiting for a movie's prerolls).
 */
export default function SoundLevelWave({ inScale = 1.7, outScale = 1, paused = false, leftLabel, rightLabel, compact = false }) {
  const canvasRef = useRef(null);
  const live = useRef({});
  const redraw = useRef(null);
  live.current = { inScale, outScale, paused };

  useEffect(() => {
    const canvas = canvasRef.current;
    let ctx = null;
    try {
      ctx = canvas && canvas.getContext ? canvas.getContext('2d') : null;
    } catch (e) {
      ctx = null;
    }
    if (!ctx) return undefined;

    const reduced = prefersReducedMotion();
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    let width = 0;
    let height = 0;
    let colors = null;
    let frame = 0;
    let offset = 0;
    let speed = 1;
    let drawnIn = live.current.inScale;
    let drawnOut = live.current.outScale;

    // Theme colors, read through a probe so var() and color-mix() resolve.
    const readColors = () => {
      const probe = document.createElement('span');
      probe.style.display = 'none';
      (canvas.parentNode || document.body).appendChild(probe);
      const read = name => {
        probe.style.color = `var(${name})`;
        return getComputedStyle(probe).color;
      };
      colors = {
        raw: read('--nx-sec-connect'),
        hot: read('--warning-color'),
        even: read('--success-color'),
        guide: read('--text-secondary'),
      };
      probe.remove();
    };

    const resize = () => {
      const rect = canvas.getBoundingClientRect();
      width = Math.max(1, Math.round(rect.width));
      height = Math.max(1, Math.round(rect.height));
      canvas.width = width * dpr;
      canvas.height = height * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };

    const draw = (dt, now) => {
      const state = live.current;
      if (!colors || frame % 90 === 0) readColors();
      frame += 1;
      speed += ((state.paused ? 0.06 : 1) - speed) * Math.min(1, dt * 2.5);
      offset += SPEED * speed * dt;
      // A new preroll's level eases in rather than jumping (a still frame takes it at once).
      const ease = dt > 0 ? Math.min(1, dt * 3) : 1;
      drawnIn += (state.inScale - drawnIn) * ease;
      drawnOut += (state.outScale - drawnOut) * ease;

      ctx.clearRect(0, 0, width, height);
      const mid = height / 2;
      const half = height / 2 - 3;
      const targetY = half * TARGET_AMP;
      const headX = Math.round(width * HEAD);
      const pitch = BAR + GAP;
      const step = SEG + SEG_GAP;

      // Target lines: dashed across the incoming side, solid where the sound is leveled.
      ctx.lineWidth = 1;
      ctx.strokeStyle = colors.guide;
      ctx.globalAlpha = 0.45;
      ctx.setLineDash([4, 4]);
      ctx.beginPath();
      [mid - targetY, mid + targetY].forEach(y => { ctx.moveTo(headX, y + 0.5); ctx.lineTo(width, y + 0.5); });
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.strokeStyle = colors.even;
      ctx.globalAlpha = 0.55;
      ctx.beginPath();
      [mid - targetY, mid + targetY].forEach(y => { ctx.moveTo(0, y + 0.5); ctx.lineTo(headX, y + 0.5); });
      ctx.stroke();

      const first = Math.floor(offset / pitch);
      const shift = offset - first * pitch;
      for (let x = -shift, i = first; x < width; x += pitch, i += 1) {
        // 1 right of the head (as it is), 0 left of it (leveled), blended over a few px.
        const t = Math.max(0, Math.min(1, (x - headX) / 12 + 0.5));
        const scale = drawnOut + (drawnIn - drawnOut) * t;
        const amp = Math.min(1, waveShape(i) * TARGET_AMP * scale) * half;
        const segments = Math.max(1, Math.floor(amp / step));
        const edge = Math.min(1, (x + BAR) / 36, (width - x) / 36);
        if (edge <= 0) continue;
        for (let s = 0; s < segments; s += 1) {
          const y = s * step + SEG_GAP / 2;
          const over = y + SEG > targetY + 1;
          ctx.fillStyle = t < 0.5 ? colors.even : over ? colors.hot : colors.raw;
          ctx.globalAlpha = edge * (t < 0.5 ? 0.9 : 0.75);
          ctx.fillRect(x, mid - y - SEG, BAR, SEG);
          ctx.fillRect(x, mid + y, BAR, SEG);
        }
      }

      // The head: a soft glow and a bright line.
      const pulse = reduced ? 1 : 0.75 + 0.25 * Math.sin(now / 260);
      ctx.fillStyle = colors.even;
      ctx.globalAlpha = 0.12 * pulse;
      ctx.fillRect(headX - 9, 0, 18, height);
      ctx.globalAlpha = 0.22 * pulse;
      ctx.fillRect(headX - 4, 0, 8, height);
      ctx.globalAlpha = 0.95;
      ctx.fillRect(headX - 1, 0, 2, height);
      ctx.globalAlpha = 1;
    };

    resize();
    let observer = null;
    if (typeof ResizeObserver !== 'undefined') {
      observer = new ResizeObserver(() => {
        resize();
        if (reduced) draw(0, 0);
      });
      observer.observe(canvas);
    }

    let raf = 0;
    if (reduced) {
      draw(0, 0);
      redraw.current = () => draw(0, 0);
    } else {
      let last = performance.now();
      const tick = now => {
        const dt = Math.min(0.05, Math.max(0, (now - last) / 1000));
        last = now;
        draw(dt, now);
        raf = requestAnimationFrame(tick);
      };
      raf = requestAnimationFrame(tick);
    }
    return () => {
      cancelAnimationFrame(raf);
      if (observer) observer.disconnect();
      redraw.current = null;
    };
  }, []);

  // With reduced motion there is no loop: draw the still frame again when the levels change.
  useEffect(() => {
    if (redraw.current) redraw.current();
  }, [inScale, outScale, paused]);

  return (
    <div className={`nx-sound-wave${compact ? ' is-compact' : ''}${paused ? ' is-paused' : ''}`} aria-hidden="true">
      <canvas ref={canvasRef} className="nx-sound-wave-canvas" />
      {leftLabel && <span className="nx-sound-wave-label is-left">{leftLabel}</span>}
      {rightLabel && <span className="nx-sound-wave-label is-right">{rightLabel}</span>}
    </div>
  );
}
