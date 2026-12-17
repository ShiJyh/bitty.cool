// The user's approved instant commands, run where OpenClaw runs, as
// apps/hermes/runner.py runs them for Hermes.
//
// Bitty's server keeps the commands; when the watch says one, the server
// hands it to this plugin, which asks for the next with a long poll, runs it
// with `sh -c` as the gateway's own user, stops it (and all it started) after
// the seconds the server gives (MAX_SECONDS at most), and sends back what came
// of it. A command gets only a plain environment (ENVIRONMENT, and the names
// the user lists), never the gateway's own: that holds its providers' keys.
// No OpenClaw imports, so it's tested on its own.

import { spawn } from "node:child_process";
import type { Readable } from "node:stream";
import { setTimeout as sleep } from "node:timers/promises";
import { Server, ServerError } from "./server.js";

export const MAX_OUTPUT = 4096; // bytes kept of what a command prints; the rest is read and dropped
export const MAX_SECONDS = 30;
export const POLL_SECONDS = 25;
export const RETRY_SECONDS = 15;
// a poll that comes back sooner than this, empty, waits the rest: a server
// that answers at once mustn't be asked in a tight loop
export const MIN_POLL_SECONDS = 1;
// what of the gateway's environment a command gets: where programs are, who
// and where it runs, its locale, and the session's sockets (systemctl --user, ssh)
export const ENVIRONMENT = [
  "PATH",
  "HOME",
  "USER",
  "LOGNAME",
  "SHELL",
  "LANG",
  "LANGUAGE",
  "TZ",
  "TMPDIR",
  "XDG_RUNTIME_DIR",
  "DBUS_SESSION_BUS_ADDRESS",
  "SSH_AUTH_SOCK",
];

export type Outcome = { exit: number | null; out: string; err: string; timed_out?: true };

type Log = { info: (line: string) => void; warn: (line: string) => void };

/** A command's environment, from `given` (the gateway's own by default):
 * ENVIRONMENT, the locale's LC_*, and the names in `more` or the
 * comma-separated BITTY_COMMAND_ENV. */
export function environment(given: NodeJS.ProcessEnv = process.env, more: string[] = []): Record<string, string> {
  const listed = (given.BITTY_COMMAND_ENV ?? "").split(",").map((n) => n.trim());
  const wanted = new Set([...ENVIRONMENT, ...listed, ...more].filter(Boolean));
  const found: Record<string, string> = {};
  for (const [name, value] of Object.entries(given)) {
    if (value !== undefined && (wanted.has(name) || name.startsWith("LC_"))) found[name] = value;
  }
  return found;
}

/** What came of running `command`: its exit, the first MAX_OUTPUT bytes it
 * printed on each stream, or timed_out. */
export function run(command: string, seconds: number, env = environment()): Promise<Outcome> {
  return new Promise((resolve) => {
    let child;
    try {
      // its own process group, so a timeout stops all it started
      child = spawn("sh", ["-c", command], { detached: true, stdio: ["ignore", "pipe", "pipe"], env });
    } catch (e) {
      resolve({ exit: 127, out: "", err: `couldn't start it: ${(e as Error).message}` });
      return;
    }
    const out = kept(child.stdout);
    const err = kept(child.stderr);
    let timedOut = false;
    const timer = setTimeout(() => {
      timedOut = true;
      try {
        process.kill(-child.pid!, "SIGKILL");
      } catch {
        // gone already
      }
    }, seconds * 1000);
    child.on("error", (e) => {
      clearTimeout(timer);
      resolve({ exit: 127, out: "", err: `couldn't start it: ${e.message}` });
    });
    child.on("close", (code) => {
      clearTimeout(timer);
      if (timedOut) resolve({ exit: null, out: "", err: "", timed_out: true });
      else resolve({ exit: code, out: out.text(), err: err.text() });
    });
  });
}

/** All of `stream` read, its first MAX_OUTPUT bytes kept. */
function kept(stream: Readable) {
  const chunks: Buffer[] = [];
  let size = 0;
  stream.on("data", (chunk: Buffer) => {
    if (size < MAX_OUTPUT) chunks.push(chunk.subarray(0, MAX_OUTPUT - size));
    size += chunk.length;
  });
  return { text: () => Buffer.concat(chunks).toString("utf8") };
}

/** How long a job may run: the server's word, never past MAX_SECONDS. */
export function secondsOf(job: { seconds?: unknown }): number {
  const given = Number(job.seconds ?? MAX_SECONDS);
  return Number.isFinite(given) ? Math.min(Math.max(given, 1), MAX_SECONDS) : MAX_SECONDS;
}

/** Asks for the next command, and runs it if one comes. */
export async function once(server: Server, log: Log, env: () => Record<string, string>, signal?: AbortSignal) {
  let job: unknown;
  try {
    job = await server.call("GET", `commands/next?wait=${POLL_SECONDS}`, undefined, (POLL_SECONDS + 15) * 1000);
  } catch (e) {
    if (!(e instanceof ServerError)) throw e;
    log.warn(`can't ask Bitty's server for commands: ${e.message}`);
    await sleep(RETRY_SECONDS * 1000, undefined, { signal });
    return;
  }
  if (!job) return;
  const found = job as { id?: unknown; command?: unknown; seconds?: unknown };
  if (typeof found.command !== "string" || typeof found.id !== "string") {
    log.warn("bitty: the server handed over something that isn't a command; skipped");
    return;
  }
  log.info("running an approved command");
  const outcome = await run(found.command, secondsOf(found), env());
  try {
    await server.call("POST", `commands/${encodeURIComponent(found.id)}/done`, outcome);
  } catch (e) {
    if (!(e instanceof ServerError)) throw e;
    log.warn(`couldn't give back what a command did: ${e.message}`);
  }
}

/** Runs the commands the server hands over until `signal` stops it. Nothing
 * one round meets stops it: once stopped, nothing would run until the gateway
 * restarts. */
export async function serve(server: Server, log: Log, env: () => Record<string, string>, signal: AbortSignal) {
  while (!signal.aborted) {
    const asked = Date.now();
    try {
      await once(server, log, env, signal);
    } catch (e) {
      if (signal.aborted) return;
      log.warn(`bitty: a command round failed (${(e as Error).message}); asking again`);
      await sleep(RETRY_SECONDS * 1000, undefined, { signal }).catch(() => undefined);
      continue;
    }
    const left = MIN_POLL_SECONDS * 1000 - (Date.now() - asked);
    if (left > 0) await sleep(left, undefined, { signal }).catch(() => undefined);
  }
}
