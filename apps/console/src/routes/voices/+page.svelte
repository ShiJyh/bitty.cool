<script lang="ts">
	import { onMount, tick } from 'svelte';
	import { SvelteSet } from 'svelte/reactivity';
	import { resolve } from '$app/paths';
	import CheckIcon from '@lucide/svelte/icons/check';
	import GitMergeIcon from '@lucide/svelte/icons/git-merge';
	import MicIcon from '@lucide/svelte/icons/mic';
	import PauseIcon from '@lucide/svelte/icons/pause';
	import PlayIcon from '@lucide/svelte/icons/play';
	import SearchIcon from '@lucide/svelte/icons/search';
	import PlusIcon from '@lucide/svelte/icons/plus';
	import TagIcon from '@lucide/svelte/icons/tag';
	import XIcon from '@lucide/svelte/icons/x';
	import { Button } from '#lib/components/ui/button/index.js';
	import { Checkbox } from '#lib/components/ui/checkbox/index.js';
	import { Input } from '#lib/components/ui/input/index.js';
	import * as NativeSelect from '#lib/components/ui/native-select/index.js';
	import { Skeleton } from '#lib/components/ui/skeleton/index.js';
	import * as Table from '#lib/components/ui/table/index.js';
	import Confirm from '#lib/components/Confirm.svelte';
	import Loading from '#lib/components/Loading.svelte';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import Section from '#lib/components/Section.svelte';
	import { act, read } from '#lib/act.js';
	import { API, api, post, type Kind, type Voice } from '#lib/api.svelte.js';
	import { heard, lately, plural, when } from '#lib/format.js';
	import { BRIEF, counted, isPerson, toName } from '#lib/status.svelte.js';

	let voices = $state<Voice[] | null>(null);
	// the kinds of sound that aren't a person, the user's to add, rename and remove
	let kinds = $state<Kind[]>([]);
	// what's typed in each voice's name field, by id
	let names = $state<Record<string, string>>({});
	let problem = $state<string | null>(null);

	/** What's typed in a field, kept over a reload while it differs from what
	 * the server had: a name typed in one row and not saved yet stays when
	 * another row's change reads the list again. */
	const typedOver = <K extends string | number>(
		typed: Record<K, string>,
		before: Map<K, string>,
		after: [K, string][]
	) =>
		Object.fromEntries(
			after.map(([id, now]) => {
				const was = before.get(id);
				const kept = typed[id] !== undefined && was !== undefined && typed[id] !== was;
				return [id, kept ? typed[id] : now];
			})
		) as Record<K, string>;

	async function load() {
		problem = await read(async () => {
			const found = await api<{ voices: Voice[]; kinds: Kind[] }>('/v1/console/voices');
			names = typedOver(
				names,
				new Map((voices ?? []).map((v) => [v.id, v.name ?? ''])),
				found.voices.map((v) => [v.id, v.name ?? ''])
			);
			kindNames = typedOver(
				kindNames,
				new Map(kinds.map((k) => [k.id, k.name])),
				found.kinds.map((k) => [k.id, k.name])
			);
			voices = found.voices;
			kinds = found.kinds;
			// the sidebar's count, from this list rather than reading it again
			counted({ voices });
		}, voices !== null);
	}
	const kindName = (id: number | null) => kinds.find((k) => k.id === id)?.name ?? 'Background';
	onMount(load);

	// the filters, each a question about a voice; most heard first, as the server lists them;
	// then one for each kind of sound, and those unmarked that sounded played back
	type Question = { label: string; short: string; of: (v: Voice) => boolean };
	const FILTERS: Record<string, Question> = {
		name: {
			label: 'To name',
			short: 'To name',
			of: toName
		},
		like: {
			label: 'Sound like someone',
			short: 'Like someone',
			of: (v: Voice) =>
				unnamed(v) && (v.likely?.kind === 'person' || v.likely?.kind === 'background')
		},
		alike: {
			label: 'Sound like each other',
			short: 'Alike',
			of: (v: Voice) => unnamed(v) && v.likely?.kind === 'unnamed'
		},
		brief: {
			label: `Brief, under ${BRIEF} s`,
			short: 'Brief',
			of: (v: Voice) => unnamed(v) && v.seconds < BRIEF
		},
		people: { label: 'People', short: 'People', of: (v: Voice) => isPerson(v) && v.name !== null }
	};
	const questions = $derived<Record<string, Question>>({
		...FILTERS,
		...Object.fromEntries(
			kinds.map((k) => [
				`kind-${k.id}`,
				{ label: k.name, short: k.name, of: (v: Voice) => v.kind === k.id }
			])
		),
		played: {
			label: 'Sounded played back',
			short: 'Played back',
			of: (v: Voice) => v.kind === null && !isPerson(v)
		}
	});
	type Filter = string;
	const unnamed = (v: Voice) => isPerson(v) && v.name === null;

	let filter = $state<Filter>('name');
	let search = $state('');
	// rows shown at once: a household's few hundred voices, a page at a time
	const PAGE = 50;
	let shown = $state(PAGE);
	let cursor = $state(0);
	let opened = $state<string | null>(null);
	const picked = new SvelteSet<string>();

	const counts = $derived(
		Object.fromEntries(
			Object.entries(questions).map(([key, f]) => [key, (voices ?? []).filter(f.of).length])
		) as Record<Filter, number>
	);
	const matching = $derived.by(() => {
		const words = search.trim().toLowerCase();
		// a kind just removed: its filter is gone, so everyone to name
		const question = questions[filter] ?? FILTERS.name;
		return (voices ?? []).filter(
			(v) =>
				question.of(v) &&
				(!words ||
					[v.id, v.name ?? '', v.sample_text ?? '', ...v.said].some((t) =>
						t.toLowerCase().includes(words)
					))
		);
	});
	const rows = $derived(matching.slice(0, shown));
	const people = $derived(
		(voices ?? [])
			.filter((v) => isPerson(v) && v.name !== null)
			.sort((a, b) => (a.name ?? '').localeCompare(b.name ?? ''))
	);
	// those as alike as the night's own match with someone named or background: merged in one go
	const sure = $derived((voices ?? []).filter((v) => unnamed(v) && v.likely?.sure));
	const sureTo = $derived.by(() => {
		// eslint-disable-next-line svelte/prefer-svelte-reactivity -- made afresh each time, never changed after
		const by = new Map<string, number>();
		for (const v of sure) {
			// a background voice said as its kind: merging into it folds the lines away
			const who =
				(v.likely!.name ?? v.likely!.id) +
				(v.likely!.kind === 'background' ? ` (${kindName(v.likely!.of)})` : '');
			by.set(who, (by.get(who) ?? 0) + 1);
		}
		return [...by].sort((a, b) => b[1] - a[1]);
	});

	function show(next: Filter) {
		filter = next;
		shown = PAGE;
		cursor = 0;
		opened = null;
		picked.clear();
	}

	const path = (voice: Voice, change: string) =>
		`/v1/console/voices/${encodeURIComponent(voice.id)}/${change}`;

	async function change(voice: Voice, what: string, body: object, done: string) {
		if (await act(() => post(path(voice, what), body), done)) await changed();
	}

	async function changed() {
		opened = null;
		await load();
	}

	/** Saves the name typed for `voice`: one someone already has makes it
	 * that person; then on to the next voice's name. */
	async function saveName(voice: Voice, at: number) {
		const typed = (names[voice.id] ?? '').trim();
		if (!typed || typed === voice.name) return;
		const same = people.find(
			(p) => p.id !== voice.id && p.name!.toLowerCase() === typed.toLowerCase()
		);
		// a name someone has already is them: said so, as a merge can't be undone
		if (same)
			await change(
				voice,
				'merge',
				{ into: same.id },
				`Merged into ${same.name}, who already had that name`
			);
		else await change(voice, 'name', { name: typed }, voice.name ? 'Renamed' : 'Named');
		// the next voice moved up into this place (named, it left the list)
		cursor = Math.min(at, rows.length - 1);
		await tick();
		document.querySelector<HTMLInputElement>(`[data-name="${rows[cursor]?.id}"]`)?.focus();
	}

	async function yes(voice: Voice) {
		const likely = voice.likely!;
		await change(voice, 'merge', { into: likely.id }, `Now ${likely.name ?? likely.id}`);
	}

	async function no(voice: Voice) {
		await change(voice, 'apart', { from: voice.likely!.id }, 'Not suggested again');
	}

	// the server merges each only while it still is what was shown, and says how many it did
	const merged = (answer: { merged: number }) =>
		`Merged ${plural(answer.merged, 'voice', 'voices')}`;

	async function mergeSure() {
		// what each was shown as: the server merges it only while it still is
		const shown = sure.map((v) => [v.id, v.likely!.id, v.likely!.kind]);
		const request = () => post<{ merged: number }>('/v1/console/voices/merge', { sure: shown });
		if (await act(request, merged)) await changed();
	}

	// the person picked in a "Same person as…": for the picked voices, and for the one opened
	let into = $state('');
	let openedInto = $state('');
	// what the picked voices are to be marked as: a kind's id, or `person`
	let markAs = $state('');

	/** The user's word on a voice: a kind's id, `person`, or '' for none. */
	const markOf = (voice: Voice) =>
		voice.kind !== null ? String(voice.kind) : voice.person ? 'person' : '';
	const markBody = (mark: string) => ({
		kind: mark === 'person' ? 'person' : mark ? Number(mark) : null
	});
	const marked = (mark: string) =>
		mark === 'person'
			? 'A person'
			: mark
				? `${kindName(Number(mark))} from now on`
				: 'Unmarked: the night decides';

	async function mark(voice: Voice, to: string) {
		await change(voice, 'kind', markBody(to), marked(to));
	}

	// the kinds' names as typed, by id; and a new one's
	let kindNames = $state<Record<number, string>>({});
	let newKind = $state('');

	async function addKind() {
		const name = newKind.trim();
		if (!name) return;
		if (await act(() => post('/v1/console/kinds', { name }), `Added ${name}`)) {
			newKind = '';
			await changed();
		}
	}

	async function renameKind(kind: Kind) {
		const name = (kindNames[kind.id] ?? '').trim();
		if (!name || name === kind.name) return;
		if (await act(() => post(`/v1/console/kinds/${kind.id}`, { name }), 'Renamed')) await changed();
	}

	async function removeKind(kind: Kind) {
		const done = kind.voices
			? `Removed: ${kind.voices === 1 ? 'its voice is' : `its ${kind.voices} voices are`} unmarked`
			: 'Removed';
		if (await act(() => post(`/v1/console/kinds/${kind.id}`, { remove: true }), done)) {
			if (filter === `kind-${kind.id}`) show('name');
			await changed();
		}
	}

	/** Does `what` to each picked voice in turn. */
	async function toPicked(what: (voice: Voice) => Promise<unknown>, done: string) {
		const chosen = (voices ?? []).filter((v) => picked.has(v.id));
		const all = async () => {
			for (const voice of chosen) await what(voice);
		};
		if (await act(all, done)) picked.clear();
		// after a failure halfway too: those already changed show as they are now
		await changed();
	}

	async function mergePicked() {
		const pairs = [...picked].map((id) => [id, into]);
		if (await act(() => post<{ merged: number }>('/v1/console/voices/merge', { pairs }), merged)) {
			picked.clear();
			into = '';
			await changed();
		}
	}

	// one sample plays at a time
	let playing = $state<string | null>(null);
	let player: HTMLAudioElement | null = null;
	function play(voice: Voice) {
		player?.pause();
		if (playing === voice.id) {
			playing = null;
			return;
		}
		player = new Audio(API + path(voice, 'sample'));
		player.onended = () => (playing = null);
		playing = voice.id;
		void player.play().catch(() => (playing = null));
	}

	// the keys, beside the list: only while it has focus (a click in it gives
	// it that), never while typing in a field
	function onkey(event: KeyboardEvent) {
		const target = event.target instanceof Element ? event.target : null;
		if (!target?.closest('.list')) return;
		// a held Enter or Space on a button clicks it again and again: once is
		// what was meant (Merge all, Yes, Merge can't be undone)
		if (event.repeat && (event.key === 'Enter' || event.key === ' ') && target?.closest('button')) {
			event.preventDefault();
			return;
		}
		// a field takes its own keys, a focused button its Space and Enter, and
		// an open dialog (Forget's confirmation) all of them
		if (
			target?.closest('input, textarea, select') ||
			document.querySelector('[role="dialog"], [role="alertdialog"]') ||
			(target?.closest('button') && (event.key === ' ' || event.key === 'Enter')) ||
			event.metaKey ||
			event.ctrlKey
		)
			return;
		const voice = rows[cursor];
		const keys: Record<string, () => void> = {
			ArrowDown: () => (cursor = Math.min(cursor + 1, rows.length - 1)),
			ArrowUp: () => (cursor = Math.max(cursor - 1, 0)),
			' ': () => voice?.sample && play(voice),
			y: () => voice?.likely && void yes(voice),
			n: () => voice?.likely && void no(voice),
			x: () => voice && (picked.has(voice.id) ? picked.delete(voice.id) : picked.add(voice.id)),
			o: () => voice && (opened = opened === voice.id ? null : voice.id),
			Enter: () => document.querySelector<HTMLInputElement>(`[data-name="${voice?.id}"]`)?.focus()
		};
		const run = keys[event.key];
		if (!run) return;
		event.preventDefault();
		// a key held down: only moving repeats, never Yes, No or a pick on
		// voices that slid up meanwhile, unseen (a merge can't be undone)
		if (event.repeat && event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
		run();
		// the voice moved to stays in sight
		void tick().then(() =>
			document.querySelector('.list tr.cursor')?.scrollIntoView({ block: 'nearest' })
		);
	}

	const quote = (v: Voice) => v.sample_text || v.said[0] || '';
</script>

<svelte:window onkeydown={onkey} />

<PageHeader title="Voices" lead="Everyone the watch has heard, and who they are." />

{#snippet filters()}
	<nav class="filters" aria-label="Which voices">
		{#each Object.entries(questions) as [key, f] (key)}
			{#if key === 'people'}<div class="h-2"></div>{/if}
			<button aria-pressed={filter === key} onclick={() => show(key)}>
				<span class="led" data-lit={key === 'name' && counts.name > 0 ? 'true' : 'false'}></span>
				{f.label}<span class="n">{counts[key]}</span>
			</button>
		{/each}
	</nav>
	<p class="keys-lead">In the list, once it's clicked:</p>
	<dl class="keys" aria-label="Keys in the list">
		<dt><kbd>↑</kbd><kbd>↓</kbd></dt>
		<dd>Move between voices</dd>
		<dt><kbd>Space</kbd></dt>
		<dd>Play the sample</dd>
		<dt><kbd>Y</kbd><kbd>N</kbd></dt>
		<dd>Yes or no to who it sounds like</dd>
		<dt><kbd>⏎</kbd></dt>
		<dd>Name it, then the next</dd>
		<dt><kbd>X</kbd></dt>
		<dd>Pick it for a change to several</dd>
		<dt><kbd>O</kbd></dt>
		<dd>Open: lines and more</dd>
	</dl>
{/snippet}

{#snippet likeCell(voice: Voice)}
	{#if voice.likely}
		{@const likely = voice.likely}
		<div class="like">
			<span class="grow truncate" title="How alike the two voices sound, 0 to 1">
				{#if voice.name}<span class="text-muted-foreground">Same as </span>{/if}<span
					class="font-medium"
				>
					{likely.name ?? likely.id}
				</span>
				<span class="text-muted-foreground tabular-nums">{likely.similarity.toFixed(2)}</span>
			</span>
			<Button
				variant="outline"
				size="icon"
				class="yn"
				aria-label="Yes, {likely.name ?? likely.id}"
				onclick={() => yes(voice)}
			>
				<CheckIcon />
			</Button>
			<Button
				variant="ghost"
				size="icon"
				class="yn"
				aria-label="No, not them"
				onclick={() => no(voice)}
			>
				<XIcon />
			</Button>
		</div>
	{/if}
{/snippet}

{#snippet markSelect(
	value: string,
	onpick: (to: string) => void,
	label: string,
	none = 'Not marked'
)}
	<NativeSelect.Root
		aria-label={label}
		{value}
		onchange={(event) => onpick((event.currentTarget as HTMLSelectElement).value)}
	>
		<NativeSelect.Option value="">{none}</NativeSelect.Option>
		<NativeSelect.Option value="person">A person</NativeSelect.Option>
		{#each kinds as kind (kind.id)}
			<NativeSelect.Option value={String(kind.id)}>{kind.name}</NativeSelect.Option>
		{/each}
	</NativeSelect.Root>
{/snippet}

{#snippet detail(voice: Voice)}
	<div class="detail">
		{#if voice.said.length}
			<ul class="said">
				{#each voice.said as line, i (i)}<li>“{line}”</li>{/each}
			</ul>
		{/if}
		<p class="text-sm text-muted-foreground">
			Last heard {when(voice.last_heard)}{voice.media_share > 0
				? `; ${Math.round(voice.media_share * 100)}% of it sounded played back`
				: ''}.
			{#if voice.resampling}A new sample comes the next night it's heard.{/if}
		</p>
		<div class="acts">
			<div class="flex gap-2">
				<NativeSelect.Root aria-label="Same person as" bind:value={openedInto}>
					<NativeSelect.Option value="">Same person as…</NativeSelect.Option>
					{#each people.filter((p) => p.id !== voice.id) as person (person.id)}
						<NativeSelect.Option value={person.id}>{person.name}</NativeSelect.Option>
					{/each}
				</NativeSelect.Root>
				<Button
					variant="outline"
					size="sm"
					disabled={!openedInto}
					onclick={() =>
						change(voice, 'merge', { into: openedInto }, 'Merged').then(() => (openedInto = ''))}
				>
					<GitMergeIcon />Merge
				</Button>
			</div>
			{@render markSelect(markOf(voice), (to) => mark(voice, to), 'What it is')}
			<Button
				variant="ghost"
				size="sm"
				disabled={voice.resampling}
				title="This sample has others in it: a new one is taken the next night it's heard"
				onclick={() => change(voice, 'resample', {}, 'A new sample comes the next night')}
			>
				<MicIcon />New sample
			</Button>
			<Confirm
				label="Forget"
				variant="ghost"
				title="Forget {voice.name ?? voice.id}?"
				description="Their voice print and sample go, and their lines in the transcripts become “unknown”. If they're heard again, they're learned afresh."
				confirm="Forget"
				onconfirm={() => change(voice, 'forget', {}, 'Forgotten')}
			/>
		</div>
	</div>
{/snippet}

{#if voices === null}
	<Loading {problem} retry={load}><Skeleton class="h-96 w-full rounded-xl" /></Loading>
{:else if voices.length === 0}
	<p class="max-w-[62ch] text-muted-foreground">
		No one yet. Voices appear after the first night transcribes what the watch heard, which needs
		<a class="underline" href={resolve('/listening')}>listening all day</a> on and a worker set up.
	</p>
{:else}
	<Section
		title="Who is this?"
		about="Every voice in one list. Type a name in its row: a name you've used already makes it the same person. Pick several to change them at once."
		aside={filters}
	>
		<nav class="tabs" aria-label="Which voices">
			{#each Object.entries(questions) as [key, f] (key)}
				<button aria-pressed={filter === key} onclick={() => show(key)}>
					{f.short}
					{counts[key]}
				</button>
			{/each}
		</nav>

		{#if sure.length}
			<div class="sure">
				<span class="grow text-sm">
					<span class="font-medium">
						{plural(sure.length, 'voice sounds', 'voices sound')} surely like one you know
					</span>
					<span class="text-muted-foreground">
						· {sureTo.map(([who, n]) => `${who} ${n}`).join(', ')}
					</span>
				</span>
				<Button variant="ghost" size="sm" onclick={() => show('like')}>Look first</Button>
				<Confirm
					label="Merge all {sure.length}"
					variant="default"
					title="Merge {plural(sure.length, 'voice', 'voices')}?"
					description="Each goes into who it sounds like: {sureTo
						.map(([who, n]) => `${n} into ${who}`)
						.join(', ')}. A merge can't be undone."
					confirm="Merge"
					onconfirm={mergeSure}
				/>
			</div>
		{/if}

		<div class="toolbar">
			<div class="relative grow">
				<SearchIcon
					class="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground"
				/>
				<Input
					class="pl-9"
					aria-label="Find a voice"
					placeholder="Find a voice or something it said"
					bind:value={search}
				/>
			</div>
		</div>

		{#if picked.size}
			<div class="bulk">
				<span class="mr-1 text-sm font-medium">{picked.size} picked</span>
				<NativeSelect.Root aria-label="Same person as" bind:value={into}>
					<NativeSelect.Option value="">Same person as…</NativeSelect.Option>
					{#each people.filter((p) => !picked.has(p.id)) as person (person.id)}
						<NativeSelect.Option value={person.id}>{person.name}</NativeSelect.Option>
					{/each}
				</NativeSelect.Root>
				<Confirm
					label="Merge"
					disabled={!into}
					title="Merge {plural(picked.size, 'voice', 'voices')}?"
					description="The {plural(picked.size, 'voice', 'voices')} picked become {people.find(
						(p) => p.id === into
					)?.name ?? 'them'}. A merge can't be undone."
					confirm="Merge"
					onconfirm={mergePicked}
				/>
				{@render markSelect(markAs, (to) => (markAs = to), 'Mark as', 'Mark as…')}
				<Button
					variant="outline"
					size="sm"
					disabled={!markAs}
					onclick={() =>
						toPicked((v) => post(path(v, 'kind'), markBody(markAs)), marked(markAs)).then(
							() => (markAs = '')
						)}
				>
					<TagIcon />Mark
				</Button>
				<Confirm
					label="Forget"
					variant="ghost"
					title="Forget {picked.size} voices?"
					description="Their voice prints and samples go, and their lines in the transcripts become “unknown”."
					confirm="Forget"
					onconfirm={() => toPicked((v) => post(path(v, 'forget'), {}), 'Forgotten')}
				/>
				<Button
					variant="ghost"
					size="icon"
					class="ml-auto"
					aria-label="Pick none"
					onclick={() => picked.clear()}
				>
					<XIcon />
				</Button>
			</div>
		{/if}

		<datalist id="people">
			{#each people as person (person.id)}<option value={person.name}></option>{/each}
		</datalist>

		{#if rows.length === 0}
			<p class="mt-6 text-muted-foreground">
				{search
					? 'Nothing heard matches that.'
					: filter === 'name'
						? 'Everyone heard so far has a name.'
						: 'None.'}
			</p>
		{:else}
			<!-- focusable by a click, so the keys work while it has focus -->
			<div class="list" tabindex="-1">
				<Table.Root class="voices" aria-label="Voices: {questions[filter]?.label}">
					<Table.Header>
						<Table.Row>
							<Table.Head class="c-check"><span class="sr-only">Picked</span></Table.Head>
							<Table.Head class="c-play"><span class="sr-only">Sample</span></Table.Head>
							<Table.Head>Voice</Table.Head>
							<Table.Head class="c-heard text-right">Heard</Table.Head>
							<Table.Head class="c-like">Sounds like</Table.Head>
							<Table.Head class="c-name">Name</Table.Head>
						</Table.Row>
					</Table.Header>
					<Table.Body>
						{#each rows as voice, at (voice.id)}
							<Table.Row
								class={[
									at === cursor && 'cursor',
									opened === voice.id && 'open',
									unnamed(voice) && 'waiting'
								]}
								onclick={(event) => {
									cursor = at;
									if (!(event.target as HTMLElement).closest('button, input, select, a, label'))
										opened = opened === voice.id ? null : voice.id;
								}}
							>
								<Table.Cell class="c-check">
									<Checkbox
										aria-label="Pick {voice.name ?? voice.id}"
										checked={picked.has(voice.id)}
										onCheckedChange={(on) => (on ? picked.add(voice.id) : picked.delete(voice.id))}
									/>
								</Table.Cell>
								<Table.Cell class="c-play">
									{#if voice.sample}
										<button
											class="play"
											aria-label={playing === voice.id ? 'Stop' : 'Play the sample'}
											onclick={() => play(voice)}
										>
											{#if playing === voice.id}<PauseIcon class="size-3.5" />{:else}<PlayIcon
													class="size-3.5"
												/>{/if}
										</button>
									{/if}
								</Table.Cell>
								<Table.Cell class="c-voice whitespace-normal">
									<div>
										<button
											type="button"
											class="font-medium hover:underline"
											aria-expanded={opened === voice.id}
											onclick={() => (opened = opened === voice.id ? null : voice.id)}
										>
											{voice.name ?? voice.id}
										</button>
										<span class="text-xs text-muted-foreground">· {lately(voice.last_heard)}</span>
									</div>
									{#if quote(voice)}<div class="quote">“{quote(voice)}”</div>{/if}
								</Table.Cell>
								<Table.Cell class="c-heard text-right tabular-nums">
									{heard(voice.seconds)}
								</Table.Cell>
								<Table.Cell class="c-like whitespace-normal">{@render likeCell(voice)}</Table.Cell>
								<Table.Cell class="c-name">
									<form
										onsubmit={(event) => {
											event.preventDefault();
											void saveName(voice, at);
										}}
									>
										<Input
											data-name={voice.id}
											class="name"
											list="people"
											aria-label="Name for {voice.name ?? voice.id}"
											placeholder={voice.name ? 'Rename…' : 'Name…'}
											bind:value={names[voice.id]}
											onfocus={() => (cursor = at)}
										/>
									</form>
								</Table.Cell>
							</Table.Row>
							{#if opened === voice.id}
								<Table.Row class="detail-row">
									<Table.Cell colspan={6}>{@render detail(voice)}</Table.Cell>
								</Table.Row>
							{/if}
						{/each}
					</Table.Body>
				</Table.Root>
			</div>
			<div class="foot">
				<span>
					{rows.length} of {matching.length}
					{#if rows.length < matching.length}
						· <button
							class="text-foreground underline-offset-4 hover:underline"
							onclick={() => (shown += PAGE)}
						>
							Show {Math.min(PAGE, matching.length - rows.length)} more
						</button>
					{/if}
				</span>
				<span>
					Most heard first{filter === 'name' && counts.brief
						? '. Brief voices wait under their own filter.'
						: '.'}
				</span>
			</div>
		{/if}
	</Section>

	<Section
		title="Not people"
		about="What a voice can be instead of a person. Its lines fold away as background, and the night knows it again when it's heard. Add your own, rename or remove them; removing one leaves its voices unmarked."
	>
		<Table.Root class="kinds" aria-label="Kinds of sound">
			<Table.Body>
				{#each kinds as kind (kind.id)}
					<Table.Row>
						<Table.Cell>
							<form
								onsubmit={(event) => {
									event.preventDefault();
									void renameKind(kind);
								}}
							>
								<Input
									aria-label="Name of {kind.name}"
									bind:value={kindNames[kind.id]}
									onblur={() => renameKind(kind)}
								/>
							</form>
						</Table.Cell>
						<Table.Cell class="text-right whitespace-nowrap text-muted-foreground tabular-nums">
							{kind.voices === 1 ? '1 voice' : `${kind.voices} voices`}
						</Table.Cell>
						<Table.Cell class="w-0 text-right">
							<Confirm
								label="Remove"
								variant="ghost"
								title="Remove {kind.name}?"
								description={kind.voices
									? `Its ${kind.voices === 1 ? 'voice goes' : `${kind.voices} voices go`} back to unmarked: the night judges their lines again.`
									: 'No voice is marked as it.'}
								confirm="Remove"
								onconfirm={() => removeKind(kind)}
							/>
						</Table.Cell>
					</Table.Row>
				{/each}
			</Table.Body>
		</Table.Root>
		<form
			class="mt-3 flex gap-2"
			onsubmit={(event) => {
				event.preventDefault();
				void addKind();
			}}
		>
			<Input
				aria-label="A new kind"
				placeholder="A new kind: a radio, a pet, a doorbell…"
				maxlength={40}
				bind:value={newKind}
			/>
			<Button type="submit" variant="outline" disabled={!newKind.trim()}>
				<PlusIcon />Add
			</Button>
		</form>
	</Section>
{/if}

<style>
	.filters {
		display: flex;
		flex-direction: column;
		gap: 0.125rem;
		margin-top: 1.25rem;
		font-size: 0.875rem;
	}
	.filters button {
		display: flex;
		align-items: center;
		gap: 0.625rem;
		height: 2.125rem;
		padding: 0 0.625rem;
		border-radius: calc(var(--radius) * 0.8);
		color: var(--muted-foreground);
		text-align: left;
	}
	.filters button:hover,
	.filters button[aria-pressed='true'] {
		background: var(--accent);
		color: var(--foreground);
	}
	.filters button[aria-pressed='true'] {
		font-weight: 500;
	}
	.filters .n {
		margin-left: auto;
		font-variant-numeric: tabular-nums;
	}
	.keys {
		display: grid;
		grid-template-columns: auto 1fr;
		gap: 0.4rem 0.75rem;
		align-items: center;
		margin-top: 1.5rem;
		font-size: 0.8125rem;
		color: var(--muted-foreground);
	}
	.keys dt {
		display: flex;
		gap: 0.25rem;
	}
	kbd {
		padding: 0 0.3rem;
		border: 1px solid var(--border);
		border-radius: 0.25rem;
		font-family: var(--bitty-font-mono);
		font-size: 0.6875rem;
	}
	/* a phone and a narrow window: the filters as tabs above the list */
	.tabs {
		display: flex;
		gap: 0.25rem;
		overflow-x: auto;
		margin-bottom: 1rem;
	}
	.tabs button {
		flex: none;
		height: 2rem;
		padding: 0 0.75rem;
		border: 1px solid var(--input);
		border-radius: 999px;
		font-size: 0.8125rem;
		color: var(--muted-foreground);
	}
	.tabs button[aria-pressed='true'] {
		border-color: transparent;
		background: var(--accent);
		color: var(--foreground);
	}
	.keys-lead {
		margin-top: 1.5rem;
		font-size: 0.8125rem;
		color: var(--muted-foreground);
	}
	.keys-lead + .keys {
		margin-top: 0.5rem;
	}
	@media (width < 64rem) {
		.filters,
		.keys-lead,
		.keys {
			display: none;
		}
	}
	@media (width >= 64rem) {
		.tabs {
			display: none;
		}
	}
	.sure {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0.5rem 1rem;
		margin-bottom: 1rem;
		padding: 0.5rem 0.5rem 0.5rem 1rem;
		border: 1px solid var(--border);
		border-left: 2px solid color-mix(in oklab, var(--bitty-led) 55%, transparent);
		border-radius: var(--radius);
	}
	.grow {
		flex: 1 1 14rem;
		min-width: 0;
	}
	.toolbar {
		display: flex;
		align-items: center;
		gap: 0.75rem;
	}
	.bulk {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0.5rem;
		margin-top: 0.75rem;
		padding: 0.375rem 0.375rem 0.375rem 0.75rem;
		border-radius: calc(var(--radius) * 0.8);
		background: var(--accent);
	}
	.list :global(.voices) {
		width: 100%;
		/* the voice takes what the fixed columns leave */
		table-layout: fixed;
		margin-top: 0.5rem;
		border-collapse: collapse;
		font-size: 0.875rem;
	}
	.list :global(th) {
		height: 2.5rem;
		padding: 0 0.5rem;
		font-weight: 500;
		text-align: left;
		color: var(--muted-foreground);
	}
	.list :global(td) {
		padding: 0.5rem;
		vertical-align: middle;
	}
	.list :global(tbody tr.cursor) {
		background: color-mix(in oklab, var(--bitty-violet-800) 45%, transparent);
	}
	.list :global(tbody tr.open),
	.list :global(tr.detail-row) {
		background: color-mix(in oklab, var(--bitty-violet-800) 25%, transparent);
	}
	/* the row and what it opened read as one */
	.list :global(tbody tr.open) {
		border-bottom: 0;
	}
	/* waiting on the user: lit along the left edge */
	.list :global(tr.waiting > td:first-child) {
		box-shadow: inset 2px 0 0 color-mix(in oklab, var(--bitty-led) 45%, transparent);
	}
	.list :global(.c-check) {
		width: 1.75rem;
	}
	.list :global(.c-play) {
		width: 2.5rem;
	}
	.list :global(.c-heard) {
		width: 4.5rem;
		white-space: nowrap;
	}
	.list :global(.c-like) {
		width: 10.5rem;
	}
	.list :global(.c-name) {
		width: 9.5rem;
	}
	.quote {
		display: -webkit-box;
		overflow: hidden;
		-webkit-line-clamp: 1;
		line-clamp: 1;
		-webkit-box-orient: vertical;
		color: var(--muted-foreground);
	}
	.play {
		display: grid;
		place-items: center;
		width: 1.875rem;
		height: 1.875rem;
		border-radius: 999px;
		background: var(--muted);
		color: var(--bitty-violet-300);
	}
	.like {
		display: flex;
		align-items: center;
		gap: 0.25rem;
	}
	.like :global(.yn) {
		width: 1.75rem;
		height: 1.75rem;
	}
	.list :global(.c-name .name) {
		height: 2rem;
	}
	.list :global(.c-name .name:placeholder-shown) {
		border-style: dashed;
	}
	.detail {
		display: flex;
		flex-direction: column;
		gap: 0.75rem;
		padding: 0.25rem 0.5rem 0.75rem 4.25rem;
	}
	.said {
		display: flex;
		flex-direction: column;
		gap: 0.125rem;
		color: var(--muted-foreground);
	}
	.acts {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0.5rem;
	}
	.foot {
		display: flex;
		flex-wrap: wrap;
		justify-content: space-between;
		gap: 0.5rem;
		padding: 0.75rem 0.5rem 0;
		font-size: 0.875rem;
		color: var(--muted-foreground);
	}
	/* a phone: each voice a card of its own */
	@media (width < 40rem) {
		.list :global(.voices),
		.list :global(tbody) {
			display: block;
		}
		.list :global(thead) {
			display: none;
		}
		.list :global(tbody tr) {
			display: grid;
			grid-template-columns: auto auto minmax(0, 1fr) auto;
			grid-template-areas: 'check play voice heard' 'like like like like' 'name name name name';
			gap: 0.5rem 0.75rem;
			padding: 0.75rem 0;
		}
		/* the columns' widths are the table's: none on a card */
		.list :global(td),
		.list :global(td.c-play),
		.list :global(td.c-heard),
		.list :global(td.c-like),
		.list :global(td.c-name) {
			width: auto;
			padding: 0;
		}
		.list :global(td.c-check) {
			grid-area: check;
		}
		.list :global(.c-play) {
			grid-area: play;
		}
		.list :global(.c-voice) {
			grid-area: voice;
		}
		.list :global(.c-heard) {
			grid-area: heard;
		}
		.list :global(.c-like) {
			grid-area: like;
		}
		.list :global(.c-like:empty) {
			display: none;
		}
		.list :global(.c-name) {
			grid-area: name;
		}
		.list :global(.c-name .name) {
			height: 2.5rem;
		}
		.list :global(tr.waiting > td:first-child) {
			box-shadow: none;
		}
		.list :global(tr.detail-row) {
			display: block;
			padding: 0 0 1rem;
		}
		.list :global(tr.detail-row td) {
			display: block;
		}
		.detail {
			padding: 0;
		}
		.quote {
			-webkit-line-clamp: 2;
			line-clamp: 2;
		}
	}
</style>
