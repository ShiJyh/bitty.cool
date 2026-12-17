<script lang="ts">
	// A page's name in her pixel face, what it's for, and the row of unlit
	// LEDs under it: the one rule on a page.
	import type { Snippet } from 'svelte';

	let { title, lead, children }: { title: string; lead?: string; children?: Snippet } = $props();
</script>

<svelte:head>
	<title>{title} · Bitty</title>
</svelte:head>

<header class="mb-10">
	<div class="flex flex-wrap items-end justify-between gap-4">
		<div class="min-w-0 space-y-3">
			<h1
				class="bitty-display text-[2.5rem] leading-none text-[var(--bitty-violet-100)] sm:text-[3rem]"
			>
				{title}
			</h1>
			{#if lead}<p class="max-w-[62ch] text-muted-foreground">{lead}</p>{/if}
		</div>
		{@render children?.()}
	</div>
	<div class="led-rule mt-8"></div>
</header>
