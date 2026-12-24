// A look of one's own for the deck (ON-039, docs/looks.md): the ship and the figures from pictures in Bridge's data folder.
//
// bridge/looks.py has checked the description. Who is there, in which state, the rings, the lights, the lines and every
// word are Bridge's own (deckscene.js, deck.js), so a look cannot hide them.

const WAYS = { up: Math.PI, down: 0, left: Math.PI / 2, right: -Math.PI / 2 }; // a picture from above has its front at the bottom
const TO_YOU = new Set(["needs_you", "done", "failed"]);
const TURNS = 4; // how fast a figure turns round: about a second

/** The look with its pictures loaded. Throws an Error with a sentence when one of them is no picture. */
export async function loadLook(look, token) {
  const files = new Set([look.picture]);
  for (const f of Object.values(look.crew)) for (const file of [f.picture, f.back, ...Object.values(f.states)]) if (file) files.add(file);
  const load = async (file) => {
    const img = new Image();
    img.src = `/look/${encodeURIComponent(look.name)}/${encodeURIComponent(file)}?token=${encodeURIComponent(token)}&v=${encodeURIComponent(look.version)}`;
    try {
      await img.decode();
    } catch (_) {
      throw new Error(`The picture '${file}' could not be shown.`);
    }
    return [file, img];
  };
  return { ...look, pictures: new Map(await Promise.all(Array.from(files, load))) };
}

export function createFigures(look) {
  const small = new Map(); // the pictures at the size they are shown in: cheaper, and better to look at
  const turned = new Map(); // who -> the angle their figure has now

  function atSize(file, px) {
    const key = `${px} ${file}`;
    let c = small.get(key);
    if (!c) {
      const img = look.pictures.get(file);
      const k = px / Math.max(img.naturalWidth, img.naturalHeight);
      c = document.createElement("canvas");
      c.width = c.height = px;
      const g = c.getContext("2d");
      g.imageSmoothingQuality = "high";
      g.drawImage(img, (px - img.naturalWidth * k) / 2, (px - img.naturalHeight * k) / 2, img.naturalWidth * k, img.naturalHeight * k);
      small.set(key, c);
    }
    return c;
  }

  return {
    /** The ship, darkened as the look wants it. `L.look` says where it lies. */
    ship(c, L) {
      c.fillStyle = "#020305";
      c.fillRect(0, 0, L.width, L.height);
      c.imageSmoothingQuality = "high";
      c.drawImage(look.pictures.get(look.picture), L.look.x, L.look.y, look.size[0] * L.look.k, look.size[1] * L.look.k);
      c.fillStyle = `rgba(3,5,8,${look.dim})`;
      c.fillRect(0, 0, L.width, L.height);
    },

    /** The angle from which a figure at `from` looks at `to`. */
    towards: (from, to) => Math.atan2(from.x - to.x, to.y - from.y),
    way: (name) => WAYS[name] ?? 0,
    looksAtYou: (state) => TO_YOU.has(state),

    /**
     * Draw the figure of `who` around (0, 0), `size` wide, turned to `angle`. `step`: seconds since the last frame, null to
     * turn at once. Says "none" when the look has no figure for them, "turning" while it is on its way round, else "".
     */
    draw(g, who, { model, harness, state }, angle, size, step, dpr) {
      const figure = look.crew[String(model || "").toLowerCase()] || look.crew[harness];
      if (!figure) return "none";
      const front = look.figures_from === "front";
      const file = figure.states[state] || (front && !TO_YOU.has(state) && figure.back) || figure.picture;
      let turn = 0;
      let off = 0;
      if (!front) {
        const now = turned.get(who) ?? angle;
        off = Math.atan2(Math.sin(angle - now), Math.cos(angle - now)); // the shorter way round
        turn = step === null || Math.abs(off) < 0.03 ? angle : now + off * Math.min(1, step * TURNS);
        turned.set(who, turn);
        off = turn === angle ? 0 : off;
      }
      const scale = g.getTransform().a;
      g.save();
      g.rotate(turn);
      g.drawImage(atSize(file, Math.max(8, Math.round(size * scale))), -size / 2, -size / 2, size, size);
      g.restore();
      return off ? "turning" : "";
    },

    /** Forget those who are gone. */
    keep(ids) {
      for (const who of turned.keys()) if (who !== "you" && !ids.has(who)) turned.delete(who);
    },
    clear: () => small.clear(),
  };
}
