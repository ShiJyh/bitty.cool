<script lang="ts">
	// What a page shows until its first read is in (`children`, a skeleton),
	// or, when that read failed (`read` in act.ts), why, and a way to try
	// again: never a skeleton that waits forever.
	import type { Snippet } from 'svelte';
	import { Button } from '#lib/components/ui/button/index.js';
	import LedLine from '#lib/components/LedLine.svelte';

	let {
		problem,
		retry,
		children
	}: { problem: string | null; retry: () => unknown; children: Snippet } = $props();
	let trying = $state(false);

	async function again() {
		trying = true;
		await retry();
		trying = false;
	}
</script>

{#if problem}
	<div class="flex flex-col items-start gap-3" role="alert">
		<LedLine lit="warn">Couldn’t load this: {problem}</LedLine>
		<Button variant="outline" disabled={trying} onclick={again}>Try again</Button>
	</div>
{:else}
	{@render children()}
{/if}
