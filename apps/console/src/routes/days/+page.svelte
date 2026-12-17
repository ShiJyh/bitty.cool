<script lang="ts">
	import { onMount } from 'svelte';
	import { SvelteSet } from 'svelte/reactivity';
	import { resolve } from '$app/paths';
	import { Button } from '#lib/components/ui/button/index.js';
	import { Checkbox } from '#lib/components/ui/checkbox/index.js';
	import { Skeleton } from '#lib/components/ui/skeleton/index.js';
	import * as Table from '#lib/components/ui/table/index.js';
	import Confirm from '#lib/components/Confirm.svelte';
	import Loading from '#lib/components/Loading.svelte';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import { read } from '#lib/act.js';
	import { transcribeAgain } from '#lib/again.js';
	import { api, type DaySummary } from '#lib/api.svelte.js';
	import { dayName } from '#lib/format.js';

	let days = $state<DaySummary[] | null>(null);
	let problem = $state<string | null>(null);
	// the days ticked to be transcribed again
	const ticked = new SvelteSet<string>();
	const recorded = $derived(days?.filter((day) => day.transcribed > 0) ?? []);

	async function load() {
		problem = await read(
			async () => (days = (await api<{ days: DaySummary[] }>('/v1/console/days')).days)
		);
	}
	onMount(load);

	async function again(which: string[] | null) {
		if (await transcribeAgain(which)) ticked.clear();
	}
</script>

<PageHeader
	title="Days"
	lead="What the watch heard, day by day, with Bitty's note on it and its recordings."
/>

{#if days === null}
	<Loading {problem} retry={load}>
		<div class="space-y-3">
			{#each [0, 1, 2] as i (i)}<Skeleton class="h-12 w-full rounded-lg" />{/each}
		</div>
	</Loading>
{:else if days.length === 0}
	<p class="max-w-[62ch] text-muted-foreground">
		Nothing recorded yet. Turn on <a class="underline" href={resolve('/listening')}>
			listening all day
		</a> for a paired watch: a day appears here once it has sent what it heard.
	</p>
{:else}
	{#if recorded.length}
		<div class="mb-4 flex flex-wrap items-center gap-2">
			<span class="text-sm text-muted-foreground">Transcribe again:</span>
			<Button
				size="sm"
				variant="outline"
				disabled={!ticked.size}
				onclick={() => again([...ticked])}
			>
				{ticked.size ? `The ${ticked.size} ticked` : 'Tick the days'}
			</Button>
			<Confirm
				label="Every day with recordings"
				title="Transcribe every day again?"
				description="Tonight the worker hears every recording kept again, with the voices as they are now. Each day's lines are replaced once its new ones are in; names and marks on voices stay."
				confirm="Transcribe again"
				onconfirm={() => again(null)}
			/>
		</div>
	{/if}
	<Table.Root aria-label="Days">
		<Table.Header>
			<Table.Row>
				<Table.Head class="w-8"><span class="sr-only">Tick</span></Table.Head>
				<Table.Head>Day</Table.Head>
				<Table.Head class="text-right">Things said</Table.Head>
				<Table.Head class="max-md:hidden">Who</Table.Head>
				<Table.Head class="text-right max-sm:hidden">Background</Table.Head>
				<Table.Head class="text-right max-sm:hidden">Recordings</Table.Head>
				<Table.Head>Note</Table.Head>
			</Table.Row>
		</Table.Header>
		<Table.Body>
			{#each days as day (day.day)}
				<Table.Row class="relative">
					<Table.Cell>
						<!-- above the row's link -->
						<Checkbox
							class="relative z-10"
							aria-label="Transcribe {dayName(day.day)} again"
							disabled={!day.transcribed}
							bind:checked={
								() => ticked.has(day.day),
								(on) => (on ? ticked.add(day.day) : ticked.delete(day.day))
							}
						/>
					</Table.Cell>
					<Table.Cell class="font-medium">
						<!-- the whole row is the link -->
						<a class="after:absolute after:inset-0" href={resolve('/days/[day]', { day: day.day })}>
							{dayName(day.day)}
						</a>
					</Table.Cell>
					<Table.Cell class="text-right tabular-nums">
						{#if day.utterances || day.background || day.transcribed}
							{day.utterances}
						{:else}
							<span class="text-muted-foreground">tonight</span>
						{/if}
					</Table.Cell>
					<Table.Cell class="max-w-[22rem] truncate text-muted-foreground max-md:hidden">
						{day.speakers.slice(0, 4).join(', ')}{day.speakers.length > 4 ? '…' : ''}
					</Table.Cell>
					<Table.Cell class="text-right text-muted-foreground tabular-nums max-sm:hidden">
						{day.background || '–'}
					</Table.Cell>
					<Table.Cell class="text-right text-muted-foreground tabular-nums max-sm:hidden">
						{day.recordings || '–'}
					</Table.Cell>
					<Table.Cell>
						<span class="led" data-lit={day.note}></span>
						<span class="sr-only">{day.note ? 'A note' : 'No note'}</span>
					</Table.Cell>
				</Table.Row>
			{/each}
		</Table.Body>
	</Table.Root>
{/if}
