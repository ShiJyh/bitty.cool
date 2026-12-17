<script lang="ts">
	// One lamp on a Board: lit when on or live, warn when it should be and
	// isn't, dark when not set up; a name and a line on what it means now.
	// Given `figure`, the lamp is a reading instead: a number in her pixel face.
	import type { Snippet } from 'svelte';

	let {
		title,
		lit = false,
		figure,
		href,
		children
	}: {
		title: string;
		lit?: boolean | 'warn';
		figure?: string;
		href?: string;
		children?: Snippet;
	} = $props();
</script>

<li class="lamp">
	{#if figure !== undefined}
		<span class="figure bitty-display">{figure}</span>
		<span class="text-sm text-muted-foreground">{title}</span>
	{:else}
		<span class="flex items-center gap-2.5">
			<span class="led" data-lit={lit}></span>
			{#if href}
				<!-- eslint-disable-next-line svelte/no-navigation-without-resolve -- callers give a resolve()d path -->
				<a class="name" {href}>{title}</a>
			{:else}
				<span class="name">{title}</span>
			{/if}
		</span>
		{#if children}<span class="text-sm text-muted-foreground">{@render children()}</span>{/if}
	{/if}
</li>

<style>
	.lamp {
		display: flex;
		flex-direction: column;
		gap: 0.375rem;
		padding: 1rem 1.125rem;
	}
	.name {
		font-weight: 600;
	}
	a.name:hover {
		color: var(--bitty-led);
	}
	.figure {
		font-size: 2rem;
		line-height: 1.1;
		color: var(--bitty-violet-100);
	}
</style>
