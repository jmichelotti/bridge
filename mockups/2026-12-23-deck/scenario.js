// One moment in Bridge, shared by every mockup so they can be compared. Names are made up.
window.SCENARIO = {
  clock: "14:32",
  you: { id: "you", name: "You" },
  folders: [
    { id: "harbor", name: "harbor" },
    { id: "filmlab", name: "film-lab" },
    { id: "tiles", name: "tile-app" },
  ],
  // kind: chat = a chat you opened; helper = another model a chat called; reviewer = the other side of a round table.
  // state: working | needs_you | done (finished, waiting for your next message) | idle
  agents: [
    { id: "c1", kind: "chat", folder: "harbor", harness: "claude", model: "Opus 5.6", title: "Backup design", state: "working", doing: "Reading the review", minutes: 3 },
    { id: "r1", kind: "reviewer", of: "c1", folder: "harbor", harness: "codex", model: "GPT 6.3 Astra", title: "Round table: backup design", state: "working", doing: "Review, round 2 of 3", minutes: 4 },
    { id: "c2", kind: "chat", folder: "harbor", harness: "claude", model: "Sonnet 5.6", title: "Fix the tests", state: "done", doing: "Finished. Waiting for your next message", minutes: 6 },
    { id: "c3", kind: "chat", folder: "filmlab", harness: "claude", model: "Opus 5.6", title: "Pick a PDF library", state: "working", doing: "Waiting for GLM's report", minutes: 2 },
    { id: "h1", kind: "helper", of: "c3", folder: "filmlab", harness: "vibe", model: "GLM 5.3", title: "Compare three libraries", state: "working", doing: "Reading docs/api.md", minutes: 2 },
    { id: "c4", kind: "chat", folder: "tiles", harness: "opencode", model: "DeepSeek V4.1 Flash", title: "Release notes", state: "needs_you", doing: "Wants to run: git push origin main", minutes: 1 },
  ],
  loopSeconds: 30,
  events: [
    { t: 1, kind: "handover", from: "c3", to: "h1", text: "Compare the three PDF libraries. Start with docs/api.md. Report in 200 words." },
    { t: 1.2, kind: "state", agent: "h1", state: "working", doing: "Reading docs/api.md" },
    { t: 1.2, kind: "state", agent: "c3", state: "working", doing: "Waiting for GLM's report" },
    { t: 6, kind: "turn", from: "c1", to: "r1", text: "Round 2: five of your six objections accepted, one answered." },
    { t: 7, kind: "state", agent: "c1", state: "working", doing: "Waiting for the review" },
    { t: 7, kind: "state", agent: "r1", state: "working", doing: "Reviewing, round 2 of 3" },
    { t: 11, kind: "state", agent: "h1", state: "working", doing: "Running a size comparison" },
    { t: 15, kind: "report", from: "h1", to: "c3", text: "Library B fits best: smallest, maintained, reads forms. Three sources." },
    { t: 15.4, kind: "state", agent: "h1", state: "done", doing: "Report sent" },
    { t: 16, kind: "state", agent: "c3", state: "working", doing: "Checking GLM's report" },
    { t: 21, kind: "turn", from: "r1", to: "c1", text: "One objection left, about restoring an old backup." },
    { t: 21.4, kind: "state", agent: "r1", state: "done", doing: "Turn sent" },
    { t: 22, kind: "state", agent: "c1", state: "working", doing: "Reading the review" },
    { t: 25, kind: "ask", from: "c4", to: "you", text: "Allow this? git push origin main" },
  ],
};
