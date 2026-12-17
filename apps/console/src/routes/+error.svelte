<script lang="ts">
	// A page that isn't there, or one that broke loading (a new build's
	// files after an update): said in her look, with the way back.
	import { page } from '$app/state';
	import { resolve } from '$app/paths';
	import { Button } from '#lib/components/ui/button/index.js';
	import PageHeader from '#lib/components/PageHeader.svelte';
</script>

{#if page.status === 404}
	<PageHeader title="Not here" lead="The console has no page at this address." />
{:else}
	<PageHeader
		title="Something broke"
		lead="This page didn't load{page.error?.message
			? `: ${page.error.message}`
			: ''}. Loading it again usually helps, after Bitty's server was updated most of all."
	/>
{/if}
<div class="flex flex-wrap gap-2">
	<Button href={resolve('/')}>Back to Now</Button>
	{#if page.status !== 404}
		<Button variant="outline" onclick={() => location.reload()}>Load it again</Button>
	{/if}
</div>
