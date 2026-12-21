import asyncio, json, subprocess
from pathlib import Path
from drv import Win
SP = Path(__file__).parent
async def main():
    w = await Win().launch(entry=SP / "offscreen_launch.py")
    port = int((w.data / "webview" / "EBWebView" / "DevToolsActivePort").read_text().split()[0])
    ns = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True).stdout
    listen = [l.split()[1] for l in ns.splitlines() if f":{port} " in l and "LISTENING" in l]
    stub = await w.ev("""(async()=>{const a=window.pywebview&&window.pywebview.api; if(!a) return 'no api';
      const orig=a.pick_folder; a.pick_folder=async()=> 'C:\\\\stubbed'; const r=await window.pywebview.api.pick_folder();
      return [typeof orig, r, Object.getOwnPropertyDescriptor(a,'pick_folder')?.writable]})()""")
    print(json.dumps({"listen": listen, "stub": stub}))
    print("rc", await w.close())
asyncio.run(main())
