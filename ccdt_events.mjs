// Run only in our own "ccdt sessions --all --json" process. The packaged
// client handles sign-in and TLS. Its normal JSON formatter discards activity,
// sequence numbers and timestamps, and "logs" only prints the last page.
import { randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";
import { registerHooks } from "node:module";
import { pathToFileURL } from "node:url";
import { setTimeout as delay } from "node:timers/promises";

const cli = pathToFileURL(process.argv[1]).href;
if (!cli.endsWith("/ccdt.mjs") || process.argv.slice(2).join(" ") !== "sessions --all --json") {
  throw new Error("Expected the ccdt read-only sessions command");
}
registerHooks({
  load(url, context, next) {
    const result = next(url, context);
    if (url !== cli) return result;
    const source = result.source.toString();
    const marker = 'if (command === "sessions" && values.json) {';
    if (source.split(marker).length !== 2) throw new Error("Unsupported ccdt sessions command");
    // Replace only the output step in memory, after the CLI has connected
    // without an execution tunnel. Never edit the user's installed files.
    const reader = `return (await import(${JSON.stringify(import.meta.url)})).watch(service);`;
    return { ...result, source: source.replace(marker, () => marker + reader) };
  },
});

// Do not pass credentials, thinking, tool arguments or command output to Python.
const fields = new Map([
  ["message.user", ["messageId", "text", "continued"]],
  ["message.delivery", ["messageId", "status"]],
  ["text.delta", ["messageId", "text"]],
  ["run.status", ["status", "surface", "activity", "waiting"]],
  ["run.error", []],
  ["tool.requested", ["name"]],
  ["tool.result", ["status"]],
  ["native.session", ["model", "effort"]],
]);

function clean(events) {
  const items = [];
  for (const { sequence, createdAt, runId, payload } of events) {
    const keys = fields.get(payload.type);
    if (!keys) continue;
    const safe = { type: payload.type };
    for (const key of keys) safe[key] = payload[key];
    items.push({ sequence, createdAt, runId, payload: safe });
  }
  return items;
}

function page(service, sessionId, options) {
  const requestId = randomUUID();
  return new Promise((resolve, reject) => {
    let data = "";
    const fail = () => finish(null);
    const timer = setTimeout(fail, 45000);
    function finish(snapshot) {
      clearTimeout(timer);
      service.off("message", receive);
      service.off("end", fail);
      if (snapshot?.type !== "session.snapshot" || snapshot.session.id !== sessionId) {
        reject(new Error("Incomplete ccdt history"));
      } else resolve(snapshot);
    }
    function receive(message) {
      if (message.requestId !== requestId) return;
      if (message.type !== "session.history.part") return finish(message);
      data += message.data;
      service.send({ type: "session.history.next", requestId });
      if (message.last) {
        try { finish(JSON.parse(data).find(part => part.type === "session.snapshot")); }
        catch { fail(); }
      }
    }
    service.on("message", receive);
    service.once("end", fail);
    service.send({ type: options.beforeSequence ? "session.history" : "session.subscribe",
      sessionId, requestId, ...options });
  });
}

async function readSession(service, id, cursor) {
  let after = cursor?.sequence || 0;
  let block = await page(service, id, after ? { afterSequence: after, afterCreatedAt: cursor.at } : {});
  if (block.reset || block.mode === "replace") after = 0;
  const { session, lastSequence } = block;
  const lastCreatedAt = block.events.at(-1)?.createdAt ?? (after ? cursor.at : null);
  const chunks = [];
  let end = lastSequence;
  while (end > after) {
    const rows = block.events.filter(event => event.sequence > after);
    const first = end - rows.length + 1;
    if (!rows.length || rows.some((event, index) => event.sessionId !== id || event.sequence !== first + index)) {
      throw new Error("Gap in ccdt history");
    }
    chunks.push(clean(rows));
    end = first - 1;
    if (end > after) block = await page(service, id, { beforeSequence: first, afterSequence: after });
  }
  if (end !== after) throw new Error("Invalid ccdt cursor");
  const { title, updatedAt, projectPath, activeRun, model, effort } = session;
  const active = activeRun && { status: activeRun.status, activity: activeRun.activity,
    surface: activeRun.surface, waiting: activeRun.waiting };
  return { session: { id, title, updatedAt, projectPath, activeRun: active, model, effort },
    events: chunks.reverse().flat(), after, lastSequence, lastCreatedAt };
}

export async function watch(service) {
  const cursors = JSON.parse(readFileSync(0, "utf8") || "{}");
  const checked = new Map();
  const dirty = new Set();
  service.on("message", message => {
    if (message.type === "session.updated") dirty.add(message.session.id);
    if (message.type === "session.event") dirty.add(message.event.sessionId);
  });
  try {
    while (!service.ended) {
      const sessions = [...service.sessions.values()].sort((a, b) => b.updatedAt.localeCompare(a.updatedAt));
      for (const session of sessions) {
        const id = session.id;
        const elapsed = Date.now() - (checked.get(id) || 0);
        if (!dirty.delete(id) && elapsed < (session.activeRun ? 10000 : 120000)) continue;
        const batch = await readSession(service, id, cursors[id]);
        process.stdout.write(JSON.stringify(batch) + "\n");
        cursors[id] = { sequence: batch.lastSequence, at: batch.lastCreatedAt };
        checked.set(id, Date.now());
      }
      if (!service.ended) await delay(2000);
    }
  } finally {
    await service.close();
  }
  return 0;
}
