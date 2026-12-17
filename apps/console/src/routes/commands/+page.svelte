<script lang="ts">
	import { onMount } from 'svelte';
	import { Badge } from '#lib/components/ui/badge/index.js';
	import { Skeleton } from '#lib/components/ui/skeleton/index.js';
	import CommandCard from '#lib/components/CommandCard.svelte';
	import Loading from '#lib/components/Loading.svelte';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import Section from '#lib/components/Section.svelte';
	import { read } from '#lib/act.js';
	import { api, type Commands } from '#lib/api.svelte.js';
	import { counted } from '#lib/status.svelte.js';

	let listed = $state<Commands | null>(null);
	let problem = $state<string | null>(null);

	// Bitty's own (approved, on or off), alphabetically; the machines' are built in
	const mine = $derived(
		listed
			? [...listed.commands.filter((c) => c.command !== undefined), ...listed.disabled].sort(
					(a, b) => (a.description ?? '').localeCompare(b.description ?? '')
				)
			: []
	);
	const builtIn = $derived(listed ? listed.commands.filter((c) => c.command === undefined) : []);

	/** Reads the commands; whether it could. */
	async function load(): Promise<boolean> {
		let fresh = false;
		problem = await read(async () => {
			listed = await api<Commands>('/v1/console/commands');
			counted({ commands: listed });
			fresh = true;
		}, listed !== null);
		return fresh;
	}
	onMount(load);
</script>

<PageHeader
	title="Commands"
	lead="Things Bitty does at once, without a model, when you say one of their phrases on the watch."
/>

{#if listed === null}
	<Loading {problem} retry={load}>
		<div class="space-y-3">
			{#each [0, 1] as i (i)}<Skeleton class="h-20 w-full rounded-xl" />{/each}
		</div>
	</Loading>
{:else}
	{#if listed.proposals.length}
		<Section title="Waiting for you" about="Bitty proposed these. They run only once approved.">
			<div class="space-y-3">
				{#each listed.proposals as command (command.id)}
					<CommandCard {command} proposal changed={load} />
				{/each}
			</div>
		</Section>
	{/if}
	<Section title="Bitty's">
		<div class="space-y-3">
			{#each mine as command (command.id)}
				<CommandCard {command} changed={load} />
			{:else}
				<p class="text-muted-foreground">
					None yet. When she keeps running the same thing for you, she offers to make it a command.
				</p>
			{/each}
		</div>
	</Section>
	<Section title="Built in" about="Waking and asking after the machines this Bitty knows.">
		<div class="flex flex-wrap gap-1.5">
			{#each builtIn as command (command.id)}
				<Badge variant="outline">{command.id}</Badge>
			{:else}
				<span class="text-muted-foreground">No machines set up.</span>
			{/each}
		</div>
	</Section>
{/if}
