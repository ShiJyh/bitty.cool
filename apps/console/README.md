# Bitty's console

The pages of Bitty's console, under `/console/` on Bitty's server: **Now** (what
waits on the user, what's connected, how Bitty hears and speaks, listening, the
last day), the voices the watch heard (the unnamed first, each sample with the
words said in it), the days, listening all day (and the night: when it runs,
the languages, how the last one went), Bitty's commands, and Settings: the
paired watches and pairing another, and the watches' settings (the worker's
and the watch's own). Her LED face leads every page. A single-page app (SvelteKit, Svelte 5, Tailwind 4 and
shadcn-svelte's components) over the console API of Bitty's server
(`apps/server`), which serves what this builds and checks the login.

```sh
npm ci
npm run build    # build/, which Bitty's server serves under /console/
npm run check    # types
npm run lint     # prettier and eslint
```

Bitty's server's deployment builds it (it needs Node, nothing else).
