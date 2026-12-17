<script lang="ts">
	// A panel of lamps (Lamp.svelte), like the status board on a machine: one
	// frame, its cells side by side as the width allows.
	import type { Snippet } from 'svelte';

	let { children, label }: { children: Snippet; label: string } = $props();
</script>

<div class="board">
	<ul aria-label={label}>
		{@render children()}
	</ul>
</div>

<style>
	.board {
		overflow: hidden;
		border: 1px solid var(--border);
		border-radius: var(--radius-lg);
	}
	/* each lamp draws the line on its right and below; those along the
	   frame's own edges are pushed out under it, so a short last row ends
	   cleanly */
	ul {
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(15rem, 1fr));
		margin: 0 -1px -1px 0;
	}
	ul > :global(li) {
		border-right: 1px solid var(--border);
		border-bottom: 1px solid var(--border);
	}
</style>
