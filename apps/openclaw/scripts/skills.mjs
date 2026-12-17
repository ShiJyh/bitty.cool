// Bitty's skills, written once in apps/hermes/skills and packaged here for
// OpenClaw: copied into skills/ at build, each named bitty-<name>. Hermes
// keeps a plugin's skills under the plugin's own name (bitty:day); OpenClaw's
// are one list for all, where "day" or "commands" alone would clash.
//
// node scripts/skills.mjs writes skills/; the tests fail when it's stale.

import { mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = join(dirname(fileURLToPath(import.meta.url)), "..");
const source = join(here, "..", "hermes", "skills");
const target = join(here, "skills");

/** The skills as OpenClaw gets them: folder name -> SKILL.md. */
export function packaged(from = source) {
  const found = new Map();
  for (const name of readdirSync(from).sort()) {
    const text = readFileSync(join(from, name, "SKILL.md"), "utf8");
    const named = text.replace(/^(---\n(?:.*\n)*?)name: (.+)\n/, `$1name: bitty-$2\n`);
    if (named === text) throw new Error(`${name}/SKILL.md has no name in its frontmatter`);
    found.set(`bitty-${name}`, named);
  }
  return found;
}

function main() {
  rmSync(target, { recursive: true, force: true });
  for (const [name, text] of packaged()) {
    mkdirSync(join(target, name), { recursive: true });
    writeFileSync(join(target, name, "SKILL.md"), text);
  }
}

if (process.argv[1] === fileURLToPath(import.meta.url)) main();
