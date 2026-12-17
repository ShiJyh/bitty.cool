<script lang="ts">
	import { repoFile } from '$lib/site';

	let { data } = $props();
</script>

<!-- docs/*.md from this repository, rendered at build (src/lib/server/docs.ts) -->
<article class="doc">
	<!-- eslint-disable-next-line svelte/no-at-html-tags -- the repository's own docs, rendered at build -->
	{@html data.html}
</article>

<p class="source">
	This page is <a href={repoFile(`docs/${data.slug}.md`)} rel="external noopener"
		>docs/{data.slug}.md</a
	> in Bitty’s repository. Something wrong or unclear? Fix it there.
</p>

<style>
	.doc {
		max-width: 46rem;
		line-height: 1.65;
	}

	.doc :global(h1) {
		margin: 0 0 1.5rem;
		font-size: clamp(2rem, 1.5rem + 2vw, 2.8rem);
	}

	.doc :global(h2) {
		margin: 3rem 0 0.75rem;
		font-size: 1.7rem;
		scroll-margin-top: 1.5rem;
	}

	.doc :global(h3) {
		margin: 2rem 0 0.5rem;
		font-size: 1.2rem;
		scroll-margin-top: 1.5rem;
	}

	.doc :global(.anchor) {
		color: inherit;
		text-decoration: none;
	}

	.doc :global(.anchor:hover) {
		text-decoration: underline;
		text-decoration-color: var(--color-accent);
	}

	.doc :global(p),
	.doc :global(ul),
	.doc :global(ol) {
		margin: 0.85rem 0;
	}

	.doc :global(li) {
		margin: 0.35rem 0;
	}

	.doc :global(li::marker) {
		color: var(--color-accent);
	}

	.doc :global(strong) {
		font-weight: 650;
	}

	.doc :global(code) {
		font-size: 0.88em;
		padding: 0.1em 0.3em;
		border-radius: 0.25rem;
		background: color-mix(in oklab, var(--bitty-violet-800) 35%, var(--bitty-ink));
		overflow-wrap: anywhere;
	}

	.doc :global(pre) {
		margin: 1rem 0;
		padding: 0.9rem 1rem;
		border-radius: var(--radius);
		background: color-mix(in oklab, var(--bitty-violet-800) 30%, var(--bitty-ink));
		overflow-x: auto;
		font-size: 0.85rem;
		line-height: 1.6;
	}

	.doc :global(pre code) {
		padding: 0;
		background: none;
		font-size: inherit;
		overflow-wrap: normal;
	}

	.doc :global(.table) {
		margin: 1rem 0;
		overflow-x: auto;
	}

	.doc :global(table) {
		width: 100%;
		border-collapse: collapse;
		font-size: 0.95rem;
		line-height: 1.5;
	}

	.doc :global(th),
	.doc :global(td) {
		text-align: left;
		vertical-align: top;
		padding: 0.6rem 0.9rem 0.6rem 0;
		border-bottom: 1px solid var(--border);
	}

	.doc :global(th) {
		font-weight: 600;
		color: var(--color-faint);
	}

	.doc :global(td:first-child) {
		min-width: 9rem;
	}

	.doc :global(blockquote) {
		margin: 1rem 0;
		padding: 0.25rem 1rem;
		border-left: 2px solid var(--color-accent);
		color: var(--color-faint);
	}

	.doc :global(img) {
		max-width: 100%;
		height: auto;
	}

	.source {
		max-width: 46rem;
		margin: 4rem 0 0;
		padding-top: 1.25rem;
		border-top: 1px solid var(--border);
		font-size: 0.9rem;
		color: var(--color-faint);
	}
</style>
