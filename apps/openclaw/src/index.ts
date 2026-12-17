// bitty: OpenClaw's side of Bitty (bitty.cool), as apps/hermes is Hermes's.
//
// Loaded by the OpenClaw gateway, it connects to Bitty's server (apps/server)
// with the connector's token and gives OpenClaw:
//
// - tools to message the user's watch, propose instant commands, name a voice
//   on the user's word, read a day of what the watch heard and keep a note on
//   it, and work with OpenChamber (the user's coding agents) while the server
//   has it;
// - the skills that say how (skills/, built from apps/hermes/skills);
// - a runner for the instant commands the user approved (runner.ts);
// - for the watch's own conversations, how to answer on a wrist (watchStyle).
//
// What only the user may do (approve a tool, a workflow, a command; give a
// secret) the server refuses this plugin, whatever a tool is asked.
//
// The entry is the plain object OpenClaw's definePluginEntry returns (checked
// against OpenClaw 2026.12.14): importing the SDK would make OpenClaw itself,
// hundreds of megabytes, a dependency of the build and its tests.

import * as runner from "./runner.js";
import { Server, ServerError } from "./server.js";
import { CHAMBER_TOOLS, type Tool, WATCH_TOOLS } from "./tools.js";

export const ID = "bitty";
// how a run started from the watch should answer, unless the user says otherwise
export const WATCH_STYLE =
  "The user is talking to you from their watch (Bitty): answer in one or two short spoken sentences " +
  "first; details, if any, after a blank line.";
// what's connected is asked this often, for the OpenChamber tools
const CONNECTED_SECONDS = 30;

type Settings = {
  serverUrl?: string;
  connectorTokenFile?: string;
  commandEnv?: string[];
  watchStyle?: string;
};

type Logger = { info: (line: string) => void; warn: (line: string) => void; error: (line: string) => void };

// the part of OpenClaw's plugin API this plugin uses
type Api = {
  pluginConfig?: Record<string, unknown>;
  logger: Logger;
  registerTool: (tool: unknown, options?: { name?: string; names?: string[] }) => void;
  registerService: (service: {
    id: string;
    start: (ctx: { logger: Logger }) => void | Promise<void>;
    stop?: () => void | Promise<void>;
  }) => void;
  on: (hook: string, handler: (event: unknown, ctx: { sessionKey?: string }) => unknown) => void;
};

const SETTINGS = {
  type: "object",
  additionalProperties: false,
  properties: {
    serverUrl: { type: "string", description: "Bitty's https:// address, or http:// for a server on this machine." },
    connectorTokenFile: { type: "string", description: "A file holding the token `bitty-server connector-token` prints." },
    commandEnv: {
      type: "array",
      items: { type: "string" },
      description: "More environment variables the user's instant commands get.",
    },
    watchStyle: { type: "string", description: "How to answer in the watch's conversations; empty for nothing." },
  },
} as const;

/** The plugin's settings, checked: what OpenClaw keeps under
 * plugins.entries.bitty.config. */
export function settingsOf(given: unknown): { ok: true; data: Settings } | { ok: false; error: string } {
  if (given === undefined || given === null) return { ok: true, data: {} };
  if (typeof given !== "object" || Array.isArray(given)) return { ok: false, error: "expected an object" };
  const found = given as Record<string, unknown>;
  for (const [name, value] of Object.entries(found)) {
    if (!(name in SETTINGS.properties)) return { ok: false, error: `${name} isn't a setting` };
    const list = name === "commandEnv";
    if (list ? !(Array.isArray(value) && value.every((v) => typeof v === "string")) : typeof value !== "string") {
      return { ok: false, error: `${name} is ${list ? "a list of names" : "text"}` };
    }
  }
  return { ok: true, data: found as Settings };
}

/** Whether a session is one of the watch's conversations: Bitty's server
 * names them bitty-watch-…, which OpenClaw keeps as agent:<agent>:bitty-watch-…. */
export function watchSession(key: string | undefined): boolean {
  return typeof key === "string" && /(^|:)bitty-watch-[A-Za-z0-9_.:-]+$/.test(key);
}

/** A tool as OpenClaw takes it: the answer as JSON, a failure thrown. */
export function agentTool(tool: Tool, server: () => Server) {
  return {
    name: tool.name,
    label: tool.label,
    description: tool.description,
    parameters: tool.parameters,
    async execute(_id: string, params: unknown) {
      let result: unknown;
      try {
        result = await tool.run(server(), (params ?? {}) as Record<string, unknown>);
      } catch (e) {
        if (e instanceof ServerError) throw new Error(e.message);
        throw e;
      }
      return { content: [{ type: "text", text: JSON.stringify(result) }], details: result };
    },
  };
}

export default {
  id: ID,
  name: "Bitty",
  description:
    "OpenClaw's side of Bitty: message the user's watch, propose instant voice commands, name the voices " +
    "the watch heard, read its days and keep notes on them, and work with OpenChamber through Bitty's server.",
  configSchema: {
    jsonSchema: SETTINGS,
    safeParse(value: unknown) {
      const found = settingsOf(value);
      return found.ok
        ? { success: true, data: value }
        : { success: false, error: { issues: [{ path: [], message: found.error }] } };
    },
  },
  register(api: Api) {
    const checked = settingsOf(api.pluginConfig);
    const settings = checked.ok ? checked.data : {};
    let server: Server | null = null;
    try {
      server = Server.from(settings);
    } catch (e) {
      api.logger.warn(`bitty isn't connected: ${(e as Error).message}`);
    }
    const connected = () => {
      if (server === null) throw new Error("Bitty isn't connected: set the bitty plugin's serverUrl and connectorTokenFile");
      return server;
    };
    // the server's last answer on OpenChamber, kept while it can't be reached
    let openchamber = false;

    for (const tool of WATCH_TOOLS) api.registerTool(agentTool(tool, connected), { name: tool.name });
    // OpenClaw is offered these only while Bitty's server has OpenChamber
    api.registerTool(() => (openchamber ? CHAMBER_TOOLS.map((tool) => agentTool(tool, connected)) : null), {
      names: CHAMBER_TOOLS.map((tool) => tool.name),
    });

    const style = settings.watchStyle ?? WATCH_STYLE;
    if (style) {
      api.on("before_prompt_build", (_event, ctx) =>
        watchSession(ctx?.sessionKey) ? { appendSystemContext: style } : undefined,
      );
    }

    let stopping: AbortController | null = null;
    api.registerService({
      id: "bitty-commands",
      start({ logger }) {
        if (server === null) return;
        const reaching = server;
        stopping = new AbortController();
        const signal = stopping.signal;
        const ask = async () => {
          try {
            const found = (await reaching.call("GET", "connected", undefined, 5_000)) as { openchamber?: unknown };
            openchamber = Boolean(found?.openchamber);
          } catch (e) {
            if (!(e instanceof ServerError)) throw e;
          }
        };
        void ask();
        const asking = setInterval(() => void ask(), CONNECTED_SECONDS * 1000);
        signal.addEventListener("abort", () => clearInterval(asking));
        // instant commands run only in the gateway, as the service does
        const env = () => runner.environment(process.env, settings.commandEnv ?? []);
        void runner.serve(reaching, logger, env, signal);
        logger.info(`bitty connected to ${reaching.url}`);
      },
      stop() {
        stopping?.abort();
      },
    });
  },
};
