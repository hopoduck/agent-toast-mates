// Renders the submitted model on a fake clock: software WebGL is slow, and
// driving time ourselves means no frame is ever dropped or stretched. Each
// frame goes to render.mjs as one transparent strip of cells.
//
// - default: one cell per mood, a looping animation for the preview comment
// - `?still`: one larger idle frame, the gallery card image
import { MateScene } from "./mateScene";
import type { MateMood } from "./types";

declare global {
  interface Window {
    saveFrame(index: number, dataUrl: string): Promise<void>;
    renderResult?: { ok: boolean; frames?: number; message?: string };
  }
}

const STILL = new URLSearchParams(location.search).has("still");
/** Same cell size and mood order as the 2D preview in scripts/gallery.py */
const W = STILL ? 400 : 200;
const H = STILL ? 600 : 300;
const MOODS = STILL ? (["idle"] as const) : (["idle", "working", "done", "ask", "error", "pet", "poke"] as const);
const FPS = 15;
const CYCLE_SECONDS = 4;
/** Frames thrown away first, then frames saved */
const [WARMUP, FRAMES] = STILL ? [FPS, 1] : [FPS * CYCLE_SECONDS, FPS * CYCLE_SECONDS];
/** Seconds into the loop at which the poke cell is clicked */
const POKES = [0.4, 2.4];

// No real animation frames: tick() is called by hand below
window.requestAnimationFrame = () => 0;

async function main() {
  const data = await (await fetch("model.vrm")).arrayBuffer();
  const cells = [];
  for (const mood of MOODS) {
    const canvas = document.createElement("canvas");
    canvas.width = W;
    canvas.height = H;
    const scene = new MateScene(canvas, W, H);
    await scene.load(data.slice(0));
    // poke is not a mood of its own: it is the click reaction over idle
    if (mood !== "poke") scene.setMood(mood as MateMood);
    cells.push({ mood, canvas, scene });
  }

  const strip = document.createElement("canvas");
  strip.width = W * MOODS.length;
  strip.height = H;
  const g = strip.getContext("2d")!;

  // The animation warms up for a whole loop, so the saved loop starts in the state it ends in
  for (let i = 0; i < WARMUP + FRAMES; i++) {
    const t = (i % (FPS * CYCLE_SECONDS)) / FPS;
    const now = 1000 + (i * 1000) / FPS;
    for (const cell of cells) {
      if (cell.mood === "poke" && POKES.some((p) => Math.abs(t - p) < 0.5 / FPS)) cell.scene.poke();
      // tick is private in the app; it is the whole per-frame update
      (cell.scene as unknown as { tick(now: number): void }).tick(now);
    }
    if (i < WARMUP) continue;
    g.clearRect(0, 0, strip.width, strip.height);
    cells.forEach((cell, k) => g.drawImage(cell.canvas, k * W, 0));
    await window.saveFrame(i - WARMUP, strip.toDataURL("image/png"));
  }
  window.renderResult = { ok: true, frames: FRAMES };
}

main().catch((e) => {
  window.renderResult = { ok: false, message: String(e?.message ?? e) };
});
