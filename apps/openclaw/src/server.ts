// Bitty's server, as the plugin reaches it: its connector routes, with the
// connector's token. No OpenClaw imports, so it's tested on its own.

import { readFileSync } from "node:fs";
import { isIP } from "node:net";

export class ServerError extends Error {}

export type Settings = {
  serverUrl?: string;
  connectorTokenFile?: string;
};

export class Server {
  readonly url: string;
  readonly #token: string;

  constructor(url: string, token: string) {
    // what the server answers includes commands this plugin runs: only over
    // HTTPS, or to a server on this same machine
    let found: URL;
    try {
      found = new URL(url);
    } catch {
      throw new ServerError(`${url} isn't an address`);
    }
    if (found.protocol !== "https:" && !(found.protocol === "http:" && loopback(found.hostname))) {
      throw new ServerError(
        `${url} isn't HTTPS: give Bitty's https:// address, or http:// only for a server on this machine`,
      );
    }
    this.url = url.replace(/\/+$/, "") + "/v1/connector/";
    this.#token = token;
  }

  /** From the plugin's settings, else BITTY_SERVER_URL and the token in
   * BITTY_CONNECTOR_TOKEN_FILE in the gateway's environment. */
  static from(settings: Settings, env: NodeJS.ProcessEnv = process.env): Server {
    const url = (settings.serverUrl ?? env.BITTY_SERVER_URL ?? "").trim();
    const tokenFile = (settings.connectorTokenFile ?? env.BITTY_CONNECTOR_TOKEN_FILE ?? "").trim();
    if (!url || !tokenFile) {
      throw new ServerError(
        "set the bitty plugin's serverUrl and connectorTokenFile " +
          "(`bitty-server connector-token` prints the token)",
      );
    }
    let token: string;
    try {
      token = readFileSync(tokenFile, "utf8").trim();
    } catch (e) {
      throw new ServerError(`can't read the connector's token file (${(e as NodeJS.ErrnoException).code})`);
    }
    if (!token) throw new ServerError("the connector's token file is empty");
    return new Server(url, token);
  }

  async call(method: string, path: string, body?: unknown, timeoutMs = 30_000): Promise<unknown> {
    const headers: Record<string, string> = { Authorization: `Bearer ${this.#token}` };
    if (body !== undefined) headers["Content-Type"] = "application/json";
    let answer: Response;
    try {
      answer = await fetch(this.url + path, {
        method,
        headers,
        body: body === undefined ? undefined : JSON.stringify(body),
        // the connector's routes never redirect: one that does is refused, so
        // the token never goes, and no command comes, from anywhere else
        redirect: "manual",
        signal: AbortSignal.timeout(timeoutMs),
      });
    } catch (e) {
      throw new ServerError(`Bitty's server can't be reached (${(e as Error).name})`);
    }
    const text = await answer.text().catch(() => "");
    if (answer.status >= 300) {
      throw new ServerError(`${answer.status}: ${text.slice(0, 300) || answer.statusText}`);
    }
    if (!text) return null;
    try {
      return JSON.parse(text);
    } catch {
      // a page that isn't JSON: a proxy's or a login's in the way
      throw new ServerError("Bitty's server answered with something that isn't JSON");
    }
  }
}

function loopback(host: string): boolean {
  const bare = host.replace(/^\[|\]$/g, "");
  if (bare === "localhost") return true;
  if (isIP(bare) === 4) return bare.startsWith("127.");
  return bare === "::1";
}
