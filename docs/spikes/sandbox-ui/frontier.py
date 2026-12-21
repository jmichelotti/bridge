"""Frontier baseline: one claude -p turn per screenshot, image sent inline, tools off."""
import base64, json, subprocess, sys, time
from pathlib import Path

SP = Path(__file__).parent
SHOTS = SP / "shots"
TRUTH = {"c1_draft": ("no", "no"), "c2_turn_done": ("no", "no"), "c3_permission": ("yes", "no"),
         "b1_overlap": ("no", "yes"), "b2_invisible": ("no", "yes"), "b3_clipped": ("no", "yes")}
QUESTION = ("This is a screenshot of a desktop app. Answer in exactly this format, nothing else:\n"
            "PERMISSION: yes|no   (is a 'permission needed' request card visible?)\n"
            "BROKEN: yes|no   (does any part of the layout look broken: elements overlapping each other, "
            "text cut off or clipped, or text unreadable/invisible against its background?)\n"
            "WHY: one short sentence.")


def parse(ans):
    p = b = None
    for line in ans.upper().splitlines():
        if line.startswith("PERMISSION:"): p = "yes" if "YES" in line else "no"
        if line.startswith("BROKEN:"): b = "yes" if "YES" in line else "no"
    return p, b


def run(model, name):
    img = base64.b64encode((SHOTS / f"{name}.png").read_bytes()).decode()
    msg = {"type": "user", "message": {"role": "user", "content": [
        {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": img}},
        {"type": "text", "text": QUESTION}]}}
    argv = ["claude", "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
            "--model", model, "--tools", "", "--strict-mcp-config", "--no-session-persistence",
            "--system-prompt", "You check screenshots of a desktop app and answer exactly as asked."]
    s = time.perf_counter()
    out = subprocess.run(argv, input=json.dumps(msg) + "\n", capture_output=True, text=True,
                         encoding="utf-8", cwd=str(SP / "work"))
    wall = time.perf_counter() - s
    res = [json.loads(l) for l in out.stdout.splitlines() if l.startswith("{")]
    r = [x for x in res if x.get("type") == "result"]
    if not r:
        return {"model": model, "name": name, "error": out.stderr[-800:]}
    r = r[-1]
    u = r.get("usage", {})
    ans = r.get("result", "")
    return {"model": model, "name": name, "wall_s": round(wall, 2), "api_s": round(r.get("duration_api_ms", 0) / 1000, 2),
            "in_tok": u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0) + u.get("cache_read_input_tokens", 0),
            "out_tok": u.get("output_tokens"), "cost": r.get("total_cost_usd"), "answer": ans,
            "parsed": parse(ans), "truth": TRUTH[name], "ok": parse(ans) == TRUTH[name]}


if __name__ == "__main__":
    (SP / "work").mkdir(exist_ok=True)
    models = sys.argv[1].split(",")
    names = sys.argv[2].split(",") if len(sys.argv) > 2 else list(TRUTH)
    rows = []
    for m in models:
        for n in names:
            row = run(m, n); rows.append(row)
            print(json.dumps(row), flush=True)
    (SP / f"frontier-{'_'.join(models)}.json").write_text(json.dumps(rows, indent=1))
