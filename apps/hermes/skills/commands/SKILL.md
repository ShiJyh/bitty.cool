---
name: commands
description: Propose making something the user keeps asking for into an instant voice command on their watch, run without a model once they approve it.
version: 1.0.0
metadata:
  hermes:
    tags: [watch, commands, voice, bitty, speed]
---

# Instant commands on the user's watch

Bitty's watch app runs some requests without you: when what the user says is exactly one of a
command's phrases, Bitty runs that command and says what it printed, in about a second instead
of a model's several. Built in: "wake <machine>" and "is <machine> up", for the machines the
deployment lists.

You can propose more with `bitty_propose_command`. A proposal runs nothing: the user is told on
the watch, sees the phrases and the exact command in Settings → Commands (or on Bitty's
console), and approves or turns it down. Once approved, the command runs where you run, as you
would run it (`sh -c` as your user, 30 s at most), and its output is what Bitty says aloud. It
runs with a plain environment, without your keys or settings: a command that needs a key reads it
from a file, and one that needs another variable sets it itself.

## When to propose

- The user asked for the same thing more than once (check past sessions), and you answered it by
  running the same fixed command, with nothing to decide in between.
- Or they ask you to "make that instant", "make that a command" or similar.

Not for anything that needs judgement, changes with what they say, takes longer than 30 s, or
is destructive or hard to undo (deleting, shutting down, paying, messaging other people).
Propose only commands you have just run and seen work.

## Proposing

- `description`: one line, shown to the user ("Says how far the print is and how long is left.").
- `command`: the shell command.
- `phrases`: 1 to 10 ways the user would say it, in the languages they speak to you. A phrase
  matches only when it's all they say (case, punctuation and spaces don't matter), so give the
  natural variants.

The command's output is spoken: make it print one short plain sentence ("The print is 45% done,
about an hour left."), no tables, JSON or markdown. If an existing script prints more, propose a
small wrapper that prints the sentence.

Then tell the user in a sentence what you proposed and that they can approve it in Settings →
Commands. Propose a command once: while it waits, or after it was turned down, don't propose it
(or a near copy) again unless they ask; the server refuses one they declined.

## When it fails

- `409`: a phrase is already a command, the user turned this command down before, or a part is
  missing or too long; the reason follows.
- `503`: the server's store of commands is damaged; tell the user, don't retry.
