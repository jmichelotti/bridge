import asyncio, json, os, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from probe2 import tree_pids, close_windows, PY
SP = Path(__file__).parent
root = Path(tempfile.mkdtemp(prefix="bridge-probe-")); data = root/"data"; work = root/"work"; data.mkdir(); work.mkdir()
env = dict(os.environ, WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS="--remote-debugging-port=0")
proc = subprocess.Popen([str(PY), "-m", "bridge.app", "--fake", "--data-dir", str(data)], env=env)
pf = data/"webview"/"EBWebView"/"DevToolsActivePort"
while not (pf.exists() and pf.read_text().strip()): time.sleep(0.05)
port = pf.read_text().split()[0]
s = time.perf_counter()
out = subprocess.run(["node", str(SP/"pw"/"pw.mjs"), port, str(work), str(SP/"shot3.png")], capture_output=True, text=True, cwd=str(SP/"pw"))
wall = time.perf_counter() - s
print(out.stdout, out.stderr[-1500:], "node wall s:", round(wall, 2))
pids = [proc.pid] + [p for p, _ in tree_pids(proc.pid)]
close_windows(pids)
try: print("rc", proc.wait(timeout=15))
except subprocess.TimeoutExpired: proc.kill(); print("killed")
