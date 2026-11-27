# Camera reference cards (video-shotcraft)

Tested camera moves as plain CSS settings, written in Chinese. Use them as **starting values** for perspective
distance, tilt angles, perspective origin and blur when building a 2.5D shot; then match the measured targets in
`effects.md`. Keep `ATTRIBUTION.md` with these files.

Starting points found in the cards (see each card for timing and easing):
- `perspective` 1000-1600 px on the parent; deeper z needs a larger perspective (about 2:1 to the deepest z).
- Tilted planes: `rotateX` 18° (a plane tipped back) up to -80° (lying flat, then raised); `rotateY` up to 55-60° for
  side sweeps. `perspective-origin` sets where the eye is (e.g. `30% 58%`).
- `depth-layer-moves.md`, `steep-tilt-glide.md`, `overhead-camera-moves.md`: planes and camera travel over them.
- `crash-zoom-punch.md`: fast push-ins.

Rule from `aesthetic-rules.md`: depth blur is for atmosphere only. If text in a 3D layer looks soft, the cause is
rasterising (render the layer at 2-4x its shown size and scale down), not the camera or blur; never use blur to hide it.
