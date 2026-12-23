# Mockups for the live view (ON-039)

Throwaway pictures for choosing a direction, not code to build on. All of them show the same moment (`scenario.js`) and play the same 30 seconds in a loop.

- `claude-deck-2d.html`, `claude-deck-3d.html` (add `?q=full` for shadows and glow), `claude-works-2d.html`: the design session's ideas.
- `watch-floor-2d.html`, `watch-floor-3d.html`: GPT 6.3 Astra's, taken unchanged from its round-table turn.
- `combined-deck-2d.html` and `combined-deck-3d.html` (also with `?q=full`): both ideas together, made after the first review round. The design session's deck, with a robot crew after Astra's and its
  state words. A robot works with its back to you, so a face means that somebody has something for you.
  **The operator chose this one.**
- `look-deck-2d.html`: the same deck drawn from a description file, `look/look.json`, and pictures. It shows that the look can be swapped. The pictures it was tried with are the operator's own and not in this repository.

They need a small local web server, and the 3D ones a copy of three.js r188 in `lib/` (`three.module.js`, `three.core.js`, `postprocessing/`, `shaders/`), which is not in this
repository. `?t=12` holds the design session's ones at that second.
