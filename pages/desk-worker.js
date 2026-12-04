import { loadPyodide } from "./runtime/pyodide.mjs";

const base = new URL(".", import.meta.url);
// This persisted browser workspace name predates the public URL change.
const workspace = "/fieldwork-gtm-agent-demo";
const lockName = "fieldwork-gtm-agent-demo:storage";
let ticking = false;
async function boot() {
  const python = await loadPyodide({ indexURL: new URL("runtime/", base).href });
  await python.loadPackage("sqlite3");
  const res = await fetch(new URL("desk.zip", base));
  if (!res.ok) throw Error("Could not download the sample workspace. Reload to retry.");
  python.unpackArchive(await res.arrayBuffer(), "zip", { extractDir: "/engine" });
  const fs = python.FS;
  fs.mkdir(workspace);
  fs.mount(fs.filesystems.IDBFS, {}, workspace);
  const sync = (populate) => new Promise((resolve, reject) =>
    fs.syncfs(populate, (error) => error ? reject(error) : resolve()));
  python.runPython(`
import base64, json, sys
sys.path.insert(0, "/engine")
from desk import Desk

def dispatch(command):
    if command is None:
        return desk.state()
    if command == "tick":
        return desk.tick()
    if command["action"] == "export":
        name, mime, data = desk.export(command["id"], command["format"])
        return {"filename": name, "mime": mime, "base64": base64.b64encode(data).decode()}
    return desk.action(command["action"], command)
`);
  async function locked(callback) {
    return navigator.locks.request(lockName, async () => {
      await sync(true);
      const result = callback();
      await sync(false);
      return result;
    });
  }
  await locked(() => python.runPython(`desk = Desk("${workspace}", writer_mode="recorded")`));
  return async (command) => locked(() => {
    python.globals.set("command_json", JSON.stringify(command));
    return JSON.parse(python.runPython("json.dumps(dispatch(json.loads(command_json)))"));
  });
}
const engine = boot();
let backgroundError;
engine.then(() => {
  // Wake due work and poll simulated connectors even when the queue is idle.
  setInterval(() => runJobs().catch(error => { backgroundError = error; }), 15000);
}, () => {});
async function runJobs() {
  if (ticking) return;
  ticking = true;
  try {
    const call = await engine;
    while (await call("tick")) await new Promise(resolve => setTimeout(resolve, 45));
  } finally {
    ticking = false;
  }
}
self.onmessage = async ({ data: { id, args } }) => {
  try {
    const call = await engine;
    const state = await call(args ?? null);
    if (state.jobs) {
      state.storage = {kind:"browser-demo", encrypted:false, label:"Browser demo",
        description:"Fictional records are stored in this browser profile."};
      if (backgroundError) {
        const error = backgroundError;
        backgroundError = null;
        throw error;
      }
    }
    self.postMessage({ id, state });
    if (state.jobs?.some(job => !["ready","approved","rejected","blocked","snoozed"].includes(job.stage)))
      runJobs().catch(error => { backgroundError = error; });
  } catch (error) {
    const message = String(error.message || error);
    const pythonError = message.match(/(?:ValueError|NeedsJudgment): (.+)/);
    self.postMessage({ id, error: pythonError?.[1] || message });
  }
};
