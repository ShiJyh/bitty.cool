// The plugin against a stand-in Bitty server: no OpenClaw needed.

import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, before, test } from "node:test";
import plugin, { WATCH_STYLE, settingsOf, watchSession } from "../dist/index.js";
import * as runner from "../dist/runner.js";
import { Server, ServerError } from "../dist/server.js";
import { DAY_BYTES, HEARD } from "../dist/tools.js";
import { packaged } from "../scripts/skills.mjs";

const TOKEN = "the-connector-s-token-of-forty-three-chars";
const seen = [];
let base;
let stand;
let answers;

before(async () => {
  stand = createServer((request, response) => {
    let body = "";
    request.on("data", (chunk) => (body += chunk));
    request.on("end", () => {
      seen.push({ method: request.method, url: request.url, auth: request.headers.authorization, body });
      const answer = answers(request.method, request.url);
      response.writeHead(answer.status ?? 200, answer.headers ?? { "Content-Type": "application/json" });
      response.end(typeof answer.body === "string" ? answer.body : JSON.stringify(answer.body ?? {}));
    });
  });
  await new Promise((resolve) => stand.listen(0, "127.0.0.1", resolve));
  base = `http://127.0.0.1:${stand.address().port}`;
});

after(() => stand.close());

function tokenFile() {
  const file = join(mkdtempSync(join(tmpdir(), "bitty-")), "connector_token");
  writeFileSync(file, TOKEN + "\n");
  return file;
}

/** The plugin registered as OpenClaw would: what it registered. */
function registered(config) {
  const found = { tools: [], factories: [], services: [], hooks: [], warned: [] };
  const logger = { info() {}, warn: (line) => found.warned.push(line), error() {} };
  plugin.register({
    pluginConfig: config,
    logger,
    registerTool: (tool, options) => (typeof tool === "function" ? found.factories.push({ tool, options }) : found.tools.push(tool)),
    registerService: (service) => found.services.push(service),
    on: (hook, handler) => found.hooks.push({ hook, handler }),
  });
  found.tool = (name) => found.tools.find((t) => t.name === name);
  return found;
}

test("a message reaches the server with the connector's token", async () => {
  answers = () => ({ body: { sent: true } });
  const plugin = registered({ serverUrl: base, connectorTokenFile: tokenFile() });
  const result = await plugin.tool("bitty_watch_message").execute("call_1", { text: "Tea's ready." });
  assert.deepEqual(result.details, { sent: true });
  const asked = seen.at(-1);
  assert.equal(asked.url, "/v1/connector/notify");
  assert.equal(asked.auth, `Bearer ${TOKEN}`);
  assert.deepEqual(JSON.parse(asked.body), { text: "Tea's ready.", title: "Bitty" });
});

test("the same tools as Hermes's plugin, by name", () => {
  const manifest = JSON.parse(readFileSync(new URL("../openclaw.plugin.json", import.meta.url)));
  const hermes = readFileSync(new URL("../../hermes/plugin.yaml", import.meta.url), "utf8");
  const provided = hermes.slice(hermes.indexOf("provides_tools:"));
  const theirs = [...provided.matchAll(/^  - (\w+)$/gm)].map((m) => m[1]);
  const plugin = registered({ serverUrl: base, connectorTokenFile: tokenFile() });
  const ours = [...plugin.tools.map((t) => t.name), ...plugin.factories.flatMap((f) => f.options.names)];
  assert.deepEqual(ours.sort(), [...theirs].sort());
  assert.deepEqual(manifest.contracts.tools.sort(), [...theirs].sort());
});

test("a big day is read a page at a time, with its caution", async () => {
  const said = Array.from({ length: 400 }, (_, n) => ({ start: n, speaker: "voice-1", text: "x".repeat(200) }));
  answers = () => ({ body: { day: "2026-12-16", said, note: null } });
  const plugin = registered({ serverUrl: base, connectorTokenFile: tokenFile() });
  const first = (await plugin.tool("bitty_day").execute("c", { day: "2026-12-16" })).details;
  assert.equal(first.caution, HEARD);
  assert.ok(Buffer.byteLength(JSON.stringify(first.said)) <= DAY_BYTES + 300);
  const rest = (await plugin.tool("bitty_day").execute("c", { day: "2026-12-16", from: first.next })).details;
  assert.equal(rest.from, first.next);
  assert.equal(first.lines, 400);
});

test("what the model gives stays one segment of the path", async () => {
  answers = () => ({ body: { day: "x", said: [] } });
  const plugin = registered({ serverUrl: base, connectorTokenFile: tokenFile() });
  await plugin.tool("bitty_day").execute("c", { day: "../../console/watches" });
  assert.equal(seen.at(-1).url, "/v1/connector/days/..%2F..%2Fconsole%2Fwatches");
});

test("the server's refusals come back as failures the model reads", async () => {
  answers = () => ({ status: 403, body: "only the user approves" });
  const plugin = registered({ serverUrl: base, connectorTokenFile: tokenFile() });
  await assert.rejects(plugin.tool("bitty_watch_message").execute("c", { text: "hi" }), /403: only the user approves/);
});

test("the OpenChamber tools are offered only while the server has it", async () => {
  let has = false;
  answers = (_m, url) => (url.endsWith("/connected") ? { body: { openchamber: has } } : { body: {} });
  const plugin = registered({ serverUrl: base, connectorTokenFile: tokenFile() });
  const factory = plugin.factories[0].tool;
  assert.equal(factory({}), null);
  const service = plugin.services[0];
  has = true;
  await service.start({ logger: { info() {}, warn() {}, error() {} } });
  for (let i = 0; i < 50 && factory({}) === null; i++) await new Promise((r) => setTimeout(r, 10));
  assert.deepEqual(
    factory({}).map((t) => t.name),
    plugin.factories[0].options.names,
  );
  await service.stop();
});

test("a server elsewhere must be HTTPS; this machine's may be plain", () => {
  assert.throws(() => new Server("http://192.0.2.10:8650", TOKEN), ServerError);
  assert.ok(new Server("http://127.0.0.1:8650", TOKEN));
  assert.ok(new Server("http://localhost:8650", TOKEN));
  assert.ok(new Server("https://bitty.example.org", TOKEN));
});

test("without its address the plugin says how to connect, and its tools say so too", async () => {
  const plugin = registered({});
  assert.match(plugin.warned[0], /serverUrl and connectorTokenFile/);
  await assert.rejects(plugin.tool("bitty_days").execute("c", {}), /isn't connected/);
});

test("a redirect is refused, never followed", async () => {
  answers = () => ({ status: 302, headers: { Location: "https://elsewhere.example.org/" }, body: "" });
  const server = new Server(base, TOKEN);
  await assert.rejects(server.call("GET", "days"), /302/);
});

test("a page that isn't JSON is a server error", async () => {
  answers = () => ({ headers: { "Content-Type": "text/html" }, body: "<html>sign in</html>" });
  await assert.rejects(new Server(base, TOKEN).call("GET", "days"), /isn't JSON/);
});

test("settings are checked", () => {
  assert.equal(settingsOf({ serverUrl: base, commandEnv: ["PRINTER_URL"] }).ok, true);
  assert.equal(settingsOf({ serverUrl: 8650 }).ok, false);
  assert.equal(settingsOf({ token: "x" }).ok, false);
  assert.equal(plugin.configSchema.safeParse({ watchStyle: "" }).success, true);
});

test("only the watch's conversations are told how to answer on a wrist", async () => {
  const plugin = registered({ serverUrl: base, connectorTokenFile: tokenFile() });
  const [{ hook, handler }] = plugin.hooks;
  assert.equal(hook, "before_prompt_build");
  assert.deepEqual(handler({}, { sessionKey: "agent:main:bitty-watch-ab12" }), { appendSystemContext: WATCH_STYLE });
  assert.equal(handler({}, { sessionKey: "agent:main:main" }), undefined);
  assert.equal(watchSession("agent:main:telegram:bitty-watch-x/y"), false);
  assert.equal(registered({ serverUrl: base, connectorTokenFile: tokenFile(), watchStyle: "" }).hooks.length, 0);
});

test("a command gets none of the gateway's keys", () => {
  const given = { PATH: "/usr/bin", HOME: "/home/u", OPENAI_API_KEY: "sk-x", LC_TIME: "C", BITTY_COMMAND_ENV: "PRINTER_URL", PRINTER_URL: "http://192.0.2.5" };
  assert.deepEqual(runner.environment(given, ["EXTRA"]), {
    PATH: "/usr/bin",
    HOME: "/home/u",
    LC_TIME: "C",
    PRINTER_URL: "http://192.0.2.5",
  });
});

test("a command says what it printed, at most 4 KB of it", async () => {
  const done = await runner.run("printf hello; printf oops >&2; exit 3", 5, { PATH: process.env.PATH });
  assert.deepEqual(done, { exit: 3, out: "hello", err: "oops" });
  const long = await runner.run("head -c 10000 /dev/zero | tr '\\0' x", 5, { PATH: process.env.PATH });
  assert.equal(long.out.length, runner.MAX_OUTPUT);
});

test("a command too slow is stopped with all it started", async () => {
  const dir = mkdtempSync(join(tmpdir(), "bitty-"));
  const started = Date.now();
  const done = await runner.run(`(sleep 5; touch ${dir}/late) & sleep 5`, 1, { PATH: process.env.PATH });
  assert.deepEqual(done, { exit: null, out: "", err: "", timed_out: true });
  assert.ok(Date.now() - started < 4000);
  await new Promise((r) => setTimeout(r, 5000));
  assert.deepEqual(readdirSync(dir), []);
});

test("the runner hands back what the command did", async () => {
  const jobs = [{ id: "job/1", command: "printf done", seconds: 99 }];
  answers = (method, url) =>
    url.startsWith("/v1/connector/commands/next") ? { body: jobs.shift() ?? null } : { body: { kept: true } };
  const log = { info() {}, warn() {} };
  await runner.once(new Server(base, TOKEN), log, () => ({ PATH: process.env.PATH }));
  const done = seen.at(-1);
  assert.equal(done.url, "/v1/connector/commands/job%2F1/done");
  assert.deepEqual(JSON.parse(done.body), { exit: 0, out: "done", err: "" });
  assert.equal(runner.secondsOf({ seconds: 99 }), runner.MAX_SECONDS);
  assert.equal(runner.secondsOf({ seconds: "nonsense" }), runner.MAX_SECONDS);
});

test("the skills are Hermes's own, named for OpenClaw, and the built copy is current", () => {
  const skills = packaged();
  assert.deepEqual([...skills.keys()], ["bitty-commands", "bitty-day", "bitty-watch"]);
  for (const [name, text] of skills) {
    const hermes = readFileSync(new URL(`../../hermes/skills/${name.slice(6)}/SKILL.md`, import.meta.url), "utf8");
    assert.equal(text, hermes.replace(`name: ${name.slice(6)}\n`, `name: ${name}\n`));
    assert.equal(readFileSync(new URL(`../skills/${name}/SKILL.md`, import.meta.url), "utf8"), text);
  }
});
