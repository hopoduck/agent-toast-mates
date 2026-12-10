# 3D preview renderer

Draws a VRM model the way the Agent Toast mate window does, for the preview
comment on a submission issue. `scripts/gallery.py preview` runs it when the
submitted zip holds a `.vrm`.

- `src/mateScene.ts`, `src/matePoses.ts`, `src/supersample.ts` are copied
  unchanged from the app (`src/components/mate/` in hopoduck/agent-toast),
  apart from the `./types` import. Copy them again when the app's look changes.
- `src/main.ts` renders one cell per mood, frame by frame on a fake clock, and
  hands each frame to `render.mjs` as a transparent strip of cells.
- `render.mjs` opens the bundle in headless Chrome with software WebGL
  (SwiftShader), the same on a GPU-less CI runner as on a desktop.

```sh
pnpm install
pnpm build
node render.mjs <model.vrm> <frames dir>   # RENDER_CHANNEL=msedge to use Edge
```
