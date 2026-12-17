# bitty-agent: Claude Code and Codex on the watch

A hook for [Claude Code](https://code.claude.com/docs/en/hooks) and
[Codex](https://developers.openai.com/codex/hooks). When one of them waits on
you while you're away from the computer, the watch asks instead: a tool to
allow or deny, Claude Code's questions (AskUserQuestion), and a word when a
turn ends. While you're at the computer it does nothing, and the terminal
asks as it always does.

One file, `bitty-agent`: Python 3.9 or newer and its standard library, so it
runs wherever Claude Code or Codex does without installing anything. Setting
it up is in [docs/connections.md](../../docs/connections.md#claude-code-and-codex).

## How it works

1. Claude Code or Codex runs the hook with the event on stdin.
2. Away? The screen is locked or nobody touched the computer for
   `idle_seconds` (120): logind's `LockedHint` and `IdleHint` on Linux (the
   desktop sets them), `HIDIdleTime` on macOS, and without a desktop (a
   server over SSH) the last keystroke in the terminal the agent runs in. Not
   away: it exits at once with no output, and the terminal asks.
3. It posts what waits to Bitty's server (`POST /v1/agent/ask`) with this
   computer's token, and long-polls for the answer (`GET
   /v1/agent/ask/{ref}?wait=10`). Between polls it looks whether you
   answered in the terminal (Claude Code keeps its own prompt up beside the
   hook and doesn't end it: the call's result in its transcript says so) or
   came back to the computer (Codex shows its prompt only once the hook
   returns), and then withdraws the card.
4. It prints the harness's answer:
   - Allow: `{"hookSpecificOutput": {"hookEventName": "PermissionRequest",
     "decision": {"behavior": "allow"}}}`, for this one call: never a rule or
     a session's grant.
   - Deny: `"behavior": "deny"` with a message saying it was the watch.
   - Claude Code's questions (AskUserQuestion asks a permission too):
     `"behavior": "allow"` with `updatedInput` the questions as asked plus
     `answers` (`{"<question>": "<label>"}`, several labels joined with ", ",
     as its own dialog does).
   - On the computer, a card gone from the watch, an error: nothing, and the
     terminal asks.
5. A turn that ended (`Stop`) is told and not waited on.

A tool's input is clipped before it leaves the computer (each string to 2,000
characters, lists to 50 items); a command the watch can't show whole can only
be denied there. Nothing is logged; a failure says why on stderr.

## Settings

`~/.config/bitty/agent.json` (or `$XDG_CONFIG_HOME/bitty/agent.json`, or
`BITTY_AGENT_CONFIG`), written by `bitty-agent setup`, readable by you alone
(the script refuses it otherwise):

| Key | |
| --- | --- |
| `url` | Bitty's address: `https://`, or `http://` only to `127.0.0.1`. |
| `token` | This computer's token, made on the console (Settings → Computers). |
| `away` | `auto` (the default), `always` (every prompt goes to the watch too) or `never`. |
| `idle_seconds` | How long untouched counts as away: 120. |
| `wait_seconds` | How long a prompt waits for the watch before the terminal asks: 3300. |

## Working on it

```sh
python3 -m unittest discover -s tests
```

The tests run the script against a fake Bitty server. `hooks/hooks.json` and
`.claude-plugin/plugin.json` make this folder a Claude Code plugin; the
repository's `.claude-plugin/marketplace.json` lists it.
