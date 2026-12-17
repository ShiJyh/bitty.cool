<script lang="ts">
	import ArrowLeftIcon from '@lucide/svelte/icons/arrow-left';
	import SearchIcon from '@lucide/svelte/icons/search';
	import { page } from '$app/state';
	import { resolve } from '$app/paths';
	import { Button } from '#lib/components/ui/button/index.js';
	import { Input } from '#lib/components/ui/input/index.js';
	import { Skeleton } from '#lib/components/ui/skeleton/index.js';
	import DayRecordings from '#lib/components/DayRecordings.svelte';
	import Loading from '#lib/components/Loading.svelte';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import Section from '#lib/components/Section.svelte';
	import { read } from '#lib/act.js';
	import { transcribeAgain } from '#lib/again.js';
	import { api, type Day, type Utterance } from '#lib/api.svelte.js';
	import { dayName, plural, time } from '#lib/format.js';
	import { blocks } from '#lib/note.js';

	let found = $state<Day | null>(null);
	let problem = $state<string | null>(null);
	let wanted = $state('');

	async function load(which: string) {
		problem = await read(
			async () => (found = await api<Day>(`/v1/console/days/${encodeURIComponent(which)}`))
		);
	}

	$effect(() => {
		const which = page.params.day ?? '';
		found = null;
		void load(which);
	});

	// each line lowercased once, not again for every letter typed
	const lowered = $derived(found?.said.map((u) => `${u.text}\n${u.speaker}`.toLowerCase()) ?? []);
	const shown = $derived.by(() => {
		const words = wanted.trim().toLowerCase();
		if (!found) return [];
		return words ? found.said.filter((_, i) => lowered[i].includes(words)) : found.said;
	});

	// background (music, a TV) folded into one row a run, opened on a tap
	const groups = $derived(
		shown.reduce<{ media: boolean; first: number; lines: Utterance[] }[]>((runs, line) => {
			const media = line.media === true;
			const last = runs.at(-1);
			if (last && last.media && media) last.lines.push(line);
			else runs.push({ media, first: position.get(line) ?? -1, lines: [line] });
			return runs;
		}, [])
	);
	// a run by where its first line is in the day: two lines can share a
	// second and a speaker, and a search mustn't move what's opened
	const position = $derived(new Map(found?.said.map((line, at) => [line, at]) ?? []));
	let unfolded = $state<Record<number, boolean>>({});

	let player = $state<DayRecordings>();
	const playable = $derived(new Set(found?.recordings.map((recording) => recording.piece) ?? []));
	const transcribed = $derived(
		found?.recordings.some((recording) => recording.transcribed) ?? false
	);

	/** Plays a line from its recording, a moment before it's said; a piece
	 * is named for the millisecond it began. */
	function hear(line: Utterance) {
		player?.play(line.piece, Math.max(0, (Date.parse(line.start) - line.piece) / 1000 - 1));
	}
</script>

<a
	href={resolve('/days')}
	class="mb-4 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"
>
	<ArrowLeftIcon class="size-4" /> Days
</a>
<PageHeader title={dayName(page.params.day ?? '', true)} />

{#if found === null}
	<Loading {problem} retry={() => load(page.params.day ?? '')}>
		<Skeleton class="h-96 w-full rounded-xl" />
	</Loading>
{:else}
	<Section title="Bitty's note">
		<div class="max-w-[64ch] space-y-3 leading-relaxed break-words">
			{#if found.note}
				{#each blocks(found.note) as block, i (i)}
					{#if block.kind === 'heading'}
						<h3 class="pt-2 font-medium text-primary">{block.text}</h3>
					{:else if block.kind === 'list'}
						<ul class="list-disc space-y-1 pl-5">
							{#each block.items as item, j (j)}
								<li>
									{#each item as part, k (k)}{#if part.strong}<strong>
												{part.text}
											</strong>{:else}{part.text}{/if}{/each}
								</li>
							{/each}
						</ul>
					{:else}
						<p>
							{#each block.parts as part, k (k)}{#if part.strong}<strong>
										{part.text}
									</strong>{:else}{part.text}{/if}{/each}
						</p>
					{/if}
				{/each}
			{:else}
				<p class="text-muted-foreground">
					No note for this day. With an assistant connected, Bitty writes one the morning after.
				</p>
			{/if}
		</div>
	</Section>

	{#if found.recordings.length}
		<Section
			title="Recordings"
			about="What the watch heard, kept for the days set on Listening. A tap on a line's time plays it."
		>
			<DayRecordings bind:this={player} recordings={found.recordings} />
			{#if transcribed}
				<Button
					class="mt-4"
					size="sm"
					variant="outline"
					onclick={() => transcribeAgain([found!.day])}
				>
					Transcribe this day again
				</Button>
			{/if}
		</Section>
	{/if}

	<Section
		title="Transcript"
		about={found.said.length
			? `${plural(found.said.length, 'thing', 'things')} said.`
			: 'Not transcribed yet: the night does it.'}
	>
		{#if found.said.length}
			<div class="space-y-4">
				<div class="relative">
					<SearchIcon
						class="absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground"
					/>
					<Input
						type="search"
						class="pl-8"
						placeholder="Find a word or a name"
						bind:value={wanted}
					/>
				</div>
				<div class="divide-y text-sm">
					{#each groups as group (group.first)}
						{#if group.media && !unfolded[group.first]}
							<button
								type="button"
								class="grid w-full grid-cols-[5.5rem_1fr] gap-3 py-2 text-left text-muted-foreground"
								onclick={() => (unfolded[group.first] = true)}
							>
								<span class="tabular-nums">{time(group.lines[0].start)}</span>
								<span class="min-w-0">
									▸ Background, {group.lines.length}
									{group.lines.length === 1 ? 'line' : 'lines'}
								</span>
							</button>
						{:else}
							{#each group.lines as said, i (i)}
								<div
									class="grid grid-cols-[5.5rem_7rem_1fr] gap-3 py-2 max-sm:grid-cols-[5.5rem_1fr] {said.media
										? 'text-muted-foreground'
										: ''}"
								>
									{#if playable.has(said.piece)}
										<button
											type="button"
											class="self-start text-left whitespace-nowrap text-muted-foreground tabular-nums hover:text-primary"
											aria-label="Play from {time(said.start)}"
											onclick={() => hear(said)}
										>
											▸ {time(said.start)}
										</button>
									{:else}
										<span class="text-muted-foreground tabular-nums">{time(said.start)}</span>
									{/if}
									<span class="truncate font-medium text-primary max-sm:hidden">
										{said.speaker}
									</span>
									<!-- a long word (an address) wraps rather than widen the page -->
									<span class="min-w-0 break-words">
										<span class="me-1 font-medium text-primary sm:hidden">
											{said.speaker}:
										</span>{said.text}
									</span>
								</div>
							{/each}
						{/if}
					{:else}
						<p class="py-2 text-muted-foreground">Nothing here matches.</p>
					{/each}
				</div>
			</div>
		{/if}
	</Section>
{/if}
