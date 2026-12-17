<script lang="ts">
	// One part of a page. On a wide screen its name and what it's for sit in a
	// column of their own beside it, so a page reads down its left edge.
	import type { Snippet } from 'svelte';

	// `aside`: more for the left column, under what it's for (a page's filters);
	// `id`: where a link elsewhere lands (Now's "Pair a watch")
	let {
		id,
		title,
		about,
		aside,
		children
	}: {
		id?: string;
		title: string;
		about?: string;
		aside?: Snippet;
		children: Snippet;
	} = $props();
</script>

<section class="section" {id}>
	<div class="heading">
		<h2 class="text-base font-semibold">{title}</h2>
		{#if about}<p class="mt-1 max-w-[46ch] text-sm text-muted-foreground">{about}</p>{/if}
		{@render aside?.()}
	</div>
	<div class="min-w-0">{@render children()}</div>
</section>

<style>
	.section {
		/* below a phone's sticky top bar when a link lands here */
		scroll-margin-top: 4.5rem;
		display: grid;
		gap: 1rem;
		padding-block: 2rem;
		border-top: 1px solid var(--border);
	}
	.section:first-of-type {
		padding-top: 0;
		border-top: none;
	}
	@media (min-width: 64rem) {
		.section {
			grid-template-columns: 16rem minmax(0, 1fr);
			gap: 3rem;
		}
		.heading {
			padding-top: 0.125rem;
		}
	}
</style>
