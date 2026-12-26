// The system that Bridge runs on. The one place in the page that knows how paths look there, and what the programs
// are called (ON-044). The service says which system it is: in time the page may be on another machine.

export const onLinux = globalThis.document?.documentElement?.dataset?.system === "linux";

export const EXAMPLE_FOLDER = onLinux ? "/home/you/dev/my-repo" : "E:\\dev\\my-repo";
export const EXAMPLE_COMMAND = onLinux ? "xed +{line} {path}" : '"C:\\Tools\\ed.exe" {path}:{line}';

export const openerLabels = {
  vscode: "VS Code (code -g)",
  notepad: onLinux ? "Text editor" : "Notepad",
  explorer: onLinux ? "File manager" : "File Explorer",
  system: "System default",
};

// One key for one folder, however it was written. On Linux App and app are two.
export function folderKey(path) {
  if (!path) return "";
  let s = String(path).trim();
  if (onLinux) {
    s = s.replace(/\/{2,}/g, "/");
    return s.length > 1 ? s.replace(/\/$/, "") : s;
  }
  s = s.replace(/\//g, "\\");
  while (s.length > 3 && s.endsWith("\\")) {
    s = s.slice(0, -1);
  }
  return s.toLowerCase();
}

export function isFileUrl(raw) {
  if (typeof raw !== "string" || !/^file:\/\//i.test(raw)) return false;
  try {
    const u = new URL(raw);
    if (u.protocol !== "file:") return false;
    if (u.hostname && u.hostname.toLowerCase() !== "localhost") return false;
    const decoded = decodeURIComponent(u.pathname || "");
    if (!decoded || decoded.startsWith("//") || decoded.startsWith("/\\") || decoded.startsWith("\\\\")) {
      return false;
    }
    const onADrive = /^\/?[A-Za-z]:[/\\]/.test(decoded);
    return onLinux ? decoded.length > 1 && !onADrive : onADrive;
  } catch (_) {
    return false;
  }
}

// Agents link a file as C:/dir/a.py:12 or /C:/dir/a.py, on Linux as /home/me/a.py:12. There it has to begin with one of
// the system's own folders, because /compact is no file.
const LOCAL_PATH = onLinux
  ? /^()(\/(?:home|mnt|media|opt|srv|tmp|usr|var|etc|root|run)\/[^<>"]*?)(?::(\d+)(?::\d+)?)?$/
  : /^\/?([A-Za-z]:)([\\/][^<>"|?*]*?)(?::(\d+)(?::\d+)?)?$/;

// The file:/// form of a link's target, or the target unchanged.
export function fileUrl(raw) {
  const m = raw.replace(/^<(.*)>$/, "$1").match(LOCAL_PATH);
  if (!m) return raw;
  let path = onLinux ? m[2] : m[2].replace(/\\/g, "/");
  try {
    path = decodeURIComponent(path);
  } catch (_) {}
  const encoded = path.split("/").map(encodeURIComponent).join("/");
  return `file://${m[1] && "/"}${m[1]}${encoded}${m[3] ? `#L${m[3]}` : ""}`;
}

// index.html has the words for Windows.
export function fitWords(doc = document) {
  if (!onLinux) return;
  const put = (id, name, text) => {
    const el = doc.getElementById(id);
    if (el) el[name] = text;
  };
  put("add-folder-input", "placeholder", EXAMPLE_FOLDER);
  put("ns-folder", "placeholder", EXAMPLE_FOLDER);
  put("set-opener-default-custom", "placeholder", `e.g. ${EXAMPLE_COMMAND}`);
  put("set-ext-help", "textContent", "Case-insensitive (e.g. .txt → Text editor, .py → VS Code). Custom commands support {path} and {line}.");
  for (const option of doc.querySelectorAll("#set-opener-default option")) {
    if (openerLabels[option.value]) option.textContent = openerLabels[option.value];
  }
}
