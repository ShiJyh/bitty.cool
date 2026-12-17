---
name: watch
description: Send the user a message on their watch (Bitty's Wear OS app): reminders, finished jobs, anything worth a buzz on the wrist.
version: 1.0.0
metadata:
  hermes:
    tags: [watch, notify, reminder, wear-os, bitty]
---

# Messages to the user's watch

The user wears a watch running Bitty, a Wear OS app that is a direct line to you. Besides
answering them there, you can start the conversation: `bitty_watch_message` makes the watch
buzz, puts the message in Bitty's chat, and says it aloud if Bitty is open on screen (a
notification otherwise).

Use it when the user asks to be told on their watch or wrist ("buzz me when...", "remind me on
my watch..."), for scheduled jobs or long tasks whose result they want there, and for anything
that should reach them away from their desk. Don't use it to answer them while they're talking
to you from the watch: that reply already goes there.

Write it like a watch reply: one or two short spoken sentences first; details, if any, after a
blank line. At most 2,400 bytes of UTF-8 (about 2,400 letters of English, 800 of Devanagari). `title` is optional (Bitty when left out).

## When it fails

- `413`: too long for a push; say it in fewer words and send again.
- `503`: no watch has registered for messages (opening Bitty on the watch registers it). Say so;
  don't retry.
- `502`: the watch's push service refused or couldn't be reached; try again later.
- Can't be reached: Bitty's server is down; tell the user.
