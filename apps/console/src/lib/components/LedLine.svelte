<script lang="ts">
	// A line led by an LED: lit when on or live, warn when it should be and
	// isn't, dark when off or not set up.
	import type { Snippet } from 'svelte';

	let {
		lit = false,
		class: className = '',
		children
	}: { lit?: boolean | 'warn'; class?: string; children: Snippet } = $props();
</script>

<p class="flex items-baseline gap-2 text-sm {className}">
	<span class="led shrink-0 translate-y-px" data-lit={lit}></span>
	<span class="min-w-0">{@render children()}</span>
</p>
