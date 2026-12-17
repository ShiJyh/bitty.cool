# bitty.cool

Bitty's public site: what she is and how to install her, with her neon face on
an LED panel (the same frames her desk panel shows, exported from
`packages/face`) and her face on a watch (the watch's own frames). Pick a mood
or let it cycle; it reacts to a click. The docs under `/docs` are the
repository's `docs/*.md`, rendered at build. SvelteKit and Svelte 5, every page
prerendered; Vercel deploys it from `main`.

```sh
npm install
npm run dev      # dev server
npm run check    # type and Svelte checks
npm run lint     # prettier and eslint
npm run build    # production build
```
