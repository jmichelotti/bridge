# A look of your own for the Deck

The Deck shows everybody who is at work in Bridge as a crew on a ship. You can give it another ship and other figures. A look is a folder with pictures and one text file:

```
%LOCALAPPDATA%\Bridge\looks\My ship\
    look.json
    ship.jpg
    claude.png
    you.png
```

Open the Deck, and **Look** in its top line lists every folder there. The list is read again each time the Deck opens. Looks stay on this PC. They are not part of the repository, so bought or borrowed art is safe there.

## The smallest one

```json
{
  "picture": "ship.jpg",
  "size": [1764, 1293],
  "crew_size": 128,
  "crew": { "claude": "claude.png", "you": "you.png" },
  "areas": [
    { "seats": [ { "at": [638, 476] }, { "at": [338, 476] } ] },
    { "seats": [ { "at": [1186, 216] }, { "at": [1546, 216] } ] }
  ]
}
```

All positions are in the pixels of the ship's picture, counted from its top left corner. Paint shows them in its status bar while you move the mouse.

## Everything it can say

| Entry | What it is | If left out |
|---|---|---|
| `picture` | the ship | must be there |
| `size` | its width and height | must be there |
| `areas` | one area for each folder you work in, with its `seats` | must be there, with at least one seat |
| `name` | what the list calls the look | the folder's name |
| `dim` | how much the ship is darkened, 0 to 0.95. About 0.4 keeps names easy to read | 0 |
| `crew_size` | how wide a figure is | a tenth of the picture |
| `crew` | the figures (below) | Bridge's own robots |
| `figures_from` | `"above"` or `"front"` (below) | `"above"` |
| `table` | the round table: `at`, and two `seats`, the chat's first and its reviewer's second | reviewers sit beside their chat |
| `you` | where you stand: `at`, `faces` and `plate` | at the bottom, in the middle |

An area can also have a `name` (where the folder's name goes) and a `box` (left, top, right, bottom: the outline that lights up when somebody there needs you).

A seat has `at`, the middle of the figure. It can also have `works`, the way the figure looks while it works (`"up"`, `"down"`, `"left"` or `"right"`), and `plate`, the middle of its name plate. Without them it looks up, and the plate is below it. Leave about 300 pixels
between the plates of neighbours in a picture of this size, or their names are cut short.

## Figures

`crew` has one entry for each harness: `claude`, `codex`, `opencode`, `vibe`, `agy`. `you` is yours. A model can have a figure of its own, under the name its plate shows: `"GLM-5.3": "glm.png"`. Whoever has none is a robot.

- **From above** (the usual kind): one square picture with a see-through background, **its front at the bottom**. Bridge turns it: towards its console while it works, towards you when it needs you or is done.
- **From the front:** set `"figures_from": "front"`. These are not turned. Give two pictures, and the back is shown while they work: `"claude": { "picture": "claude-face.png", "back": "claude-back.png" }`.
- **For a state:** `"claude": { "picture": "claude.png", "states": { "needs_you": "claude-alarm.png" } }`. The states are `working`, `needs_you`, `done`, `waiting`, `failed`, `stopped` and `new`.

Pictures can be `.png`, `.jpg` or `.webp`, up to 20 MB each, and must lie in the look's own folder.

## What stays Bridge's own

A look can change how the Deck looks, never what it tells you. Bridge always draws the names, models and states, the ring in the harness's colour, the light in the state's colour, the orange line to you, what is being passed, the counts and the list. If there are more folders
than areas, or more agents than seats, the line at the bottom takes the rest. A folder where somebody needs you gets an area first, and whoever needs you a seat in it.

If something is wrong with a look, the Deck shows Bridge's own and says why, for example: *This look cannot be shown. The picture 'ship.png' is missing.*
