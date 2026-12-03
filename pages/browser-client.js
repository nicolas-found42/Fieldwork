// One worker runs the same Desk state machine as the laptop server.
const worker = new Worker(new URL("./desk-worker.js", import.meta.url), { type: "module" });
const pending = new Map();
let nextID = 0;
let failure;
worker.onmessage = ({ data }) => {
  const task = pending.get(data.id);
  if (!task) return;
  pending.delete(data.id);
  if (data.error) task.reject(new Error(data.error));
  else task.resolve(data.state);
};
worker.onerror = (event) => {
  failure = new Error(event.message || "The browser workspace could not start. Reload to try again.");
  for (const task of pending.values()) task.reject(failure);
  pending.clear();
};
export function exchange(args) {
  if (failure) return Promise.reject(failure);
  const id = ++nextID;
  return new Promise((resolve, reject) => {
    pending.set(id, { resolve, reject });
    worker.postMessage({ id, args });
  });
}
export async function exportArtifact(id, format) {
  const { filename, mime, base64 } = await exchange({ action: "export", id, format });
  const data = Uint8Array.from(atob(base64), character => character.charCodeAt(0));
  return { filename, mime, bytes: new Blob([data], { type: mime }) };
}
if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register(new URL("./offline.js", import.meta.url))
    .then(() => navigator.serviceWorker.ready)
    .then(() => { document.querySelector(".local").textContent = "Browser demo · available offline"; })
    .catch(() => { document.querySelector(".local").textContent = "Browser demo · online access"; });
}
