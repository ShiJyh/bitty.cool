<script lang="ts">
	import { onMount } from 'svelte';
	import ArrowDownIcon from '@lucide/svelte/icons/arrow-down';
	import ArrowUpIcon from '@lucide/svelte/icons/arrow-up';
	import GripVerticalIcon from '@lucide/svelte/icons/grip-vertical';
	import { Button } from '#lib/components/ui/button/index.js';
	import { Input } from '#lib/components/ui/input/index.js';
	import * as NativeSelect from '#lib/components/ui/native-select/index.js';
	import { Skeleton } from '#lib/components/ui/skeleton/index.js';
	import { Switch } from '#lib/components/ui/switch/index.js';
	import LedLine from '#lib/components/LedLine.svelte';
	import Loading from '#lib/components/Loading.svelte';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import Section from '#lib/components/Section.svelte';
	import WatchesSection from '#lib/components/WatchesSection.svelte';
	import WatchMetricsSection from '#lib/components/WatchMetricsSection.svelte';
	import ComputersSection from '#lib/components/ComputersSection.svelte';
	import { act, read } from '#lib/act.js';
	import {
		api,
		changeWatch,
		PAGES,
		SECOND_LANGUAGES,
		type Page,
		type SecondLanguage,
		type Worker,
		type WatchSettings
	} from '#lib/api.svelte.js';
	import { when } from '#lib/format.js';
	import { workerLamp } from '#lib/status.svelte.js';

	type Key = keyof WatchSettings['watch'];

	let settings = $state<WatchSettings | null>(null);
	let worker = $state<Worker | null>(null);
	let saving = $state(false);
	let problem = $state<string | null>(null);
	// how many watches are paired (WatchesSection): a change is sent to them
	let paired = $state(0);

	async function load() {
		problem = await read(async () => {
			[settings, worker] = await Promise.all([
				api<WatchSettings>('/v1/console/watch'),
				api<Worker>('/v1/console/worker')
			]);
		}, settings !== null);
	}
	onMount(load);

	// her names as typed, commas between them: filled from the server only
	// when its names changed, so another setting saved meanwhile keeps what's typed
	let names = $state('');
	let namesFilled: string | null = null;
	$effect(() => {
		const words = settings?.watch.wake_words.join(', ');
		if (words !== undefined && words !== namesFilled) names = namesFilled = words;
	});
	const typedNames = () =>
		names
			.split(',')
			.map((name) => name.trim())
			.filter(Boolean);

	async function change(key: Key, value: boolean | string | string[] | null) {
		saving = true;
		// the server's answer first, then a fresh read (after a failure too)
		await act(
			async () => {
				const saved = await changeWatch({ [key]: value } as Partial<WatchSettings['watch']>);
				settings!.watch = saved.watch;
				settings!.changed_at = saved.changed_at;
			},
			paired ? (paired === 1 ? 'Sent to the watch' : 'Sent to the watches') : 'Saved'
		);
		await load();
		saving = false;
	}

	// a voice's language, English for a worker or watch from before they said
	const workerVoices = (language: string) =>
		(worker?.voices ?? []).filter((voice) => (voice.language ?? 'en') === language);
	const watchVoices = (language: string) =>
		(settings?.voices ?? []).filter((voice) => voice.language === language);

	// the pages in their order, then those turned off
	const allPages = (order: Page[]) => [
		...order,
		...(Object.keys(PAGES) as Page[]).filter((page) => !order.includes(page))
	];
	const moved = (order: Page[], page: Page, to: number) => {
		const rest = order.filter((other) => other !== page);
		return [...rest.slice(0, to), page, ...rest.slice(to)];
	};
	let dragged = $state<Page | null>(null);
</script>

<PageHeader
	title="Settings"
	lead="Your watches, the computers whose coding agents ask on them, and how Bitty talks on them. A change here reaches a watch at once when it's online, or the next time Bitty opens on it."
/>

<WatchesSection bind:paired />

<WatchMetricsSection />

<ComputersSection />

{#snippet toggle(title: string, about: string, on: boolean, set: (on: boolean) => void)}
	<div class="setting">
		<div>
			<div class="font-medium">{title}</div>
			<div class="text-sm text-muted-foreground">{about}</div>
		</div>
		<!-- shows what the server has; a change shows once it's saved -->
		<Switch bind:checked={() => on, set} disabled={saving} aria-label={title} />
	</div>
{/snippet}

{#snippet voicePicker(
	title: string,
	about: string,
	value: string | null,
	voices: { id: string; label: string }[],
	set: (voice: string | null) => void
)}
	<div class="setting">
		<div>
			<div class="font-medium">{title}</div>
			<div class="text-sm text-muted-foreground">{about}</div>
		</div>
		<NativeSelect.Root
			aria-label={title}
			disabled={saving || !voices.length}
			value={value ?? ''}
			onchange={(event) => set((event.currentTarget as HTMLSelectElement).value || null)}
		>
			<NativeSelect.Option value="">The default</NativeSelect.Option>
			{#each voices as voice (voice.id)}
				<NativeSelect.Option value={voice.id}>{voice.label}</NativeSelect.Option>
			{/each}
		</NativeSelect.Root>
	</div>
{/snippet}

{#snippet voices(language: string, name: string, worker_key: Key, watch_key: Key)}
	{@const current = settings!.watch}
	{@const fromWorker = workerVoices(language)}
	{@const fromWatch = watchVoices(language)}
	<h3 class="group">{name}</h3>
	{@render voicePicker(
		'The worker’s voice',
		fromWorker.length
			? 'Bitty says hello in it on the watch.'
			: 'Its voices show here when it answers.',
		current[worker_key] as string | null,
		fromWorker.map((voice) => ({ id: voice.id, label: `${voice.name}, ${voice.about}` })),
		(voice) => change(worker_key, voice)
	)}
	{@render voicePicker(
		'The watch’s voice',
		fromWatch.length
			? 'Google’s voices on the watch, when the worker doesn’t speak.'
			: 'The watch hasn’t said which voices it has yet: open Bitty on it once.',
		current[watch_key] as string | null,
		fromWatch.map((voice) => ({ id: voice.name, label: voice.label })),
		(voice) => change(watch_key, voice)
	)}
{/snippet}

{#if settings === null}
	<Loading {problem} retry={load}><Skeleton class="h-96 w-full rounded-xl" /></Loading>
{:else}
	{@const current = settings}
	{@const second = current.watch.second_language}
	<Section
		title="Pause"
		about="For a while when nothing should be heard: everything else stays as it is for when she's back."
	>
		<div class="settings">
			{@render toggle(
				'Paused',
				'The watch’s microphone and her voice are off: no listening all day, no answering to her name, no follow-ups, no talking. Typing and messages still work.',
				current.watch.paused,
				(on) => change('paused', on)
			)}
		</div>
	</Section>

	<Section title="Conversation">
		<div class="settings">
			{@render toggle('Speak replies', 'Off: replies are only shown.', current.watch.speak, (on) =>
				change('speak', on)
			)}
			{@render toggle(
				'Follow-ups',
				'Listen again after answering, while the wrist is up.',
				current.watch.follow_ups,
				(on) => change('follow_ups', on)
			)}
		</div>
	</Section>

	<Section
		title="Languages & voices"
		about="She answers in the language you speak to her, and in the two mixed when you mix them, with that language's voice."
	>
		<div class="settings">
			<div class="setting">
				<div>
					<div class="font-medium">Second language</div>
					<div class="text-sm text-muted-foreground">
						One you speak to her besides English. The worker and the watch both hear and say it.
					</div>
				</div>
				<NativeSelect.Root
					aria-label="Second language"
					disabled={saving}
					value={second ?? ''}
					onchange={(event) =>
						change(
							'second_language',
							((event.currentTarget as HTMLSelectElement).value as SecondLanguage) || null
						)}
				>
					<NativeSelect.Option value="">None</NativeSelect.Option>
					{#each Object.entries(SECOND_LANGUAGES) as [code, name] (code)}
						<NativeSelect.Option value={code}>{name}</NativeSelect.Option>
					{/each}
				</NativeSelect.Root>
			</div>
			{@render voices('en', 'English', 'worker_voice', 'voice')}
			{#if second}
				{@render voices(second, SECOND_LANGUAGES[second], 'worker_voice_second', 'voice_second')}
			{/if}
		</div>
	</Section>

	<Section title="Listening">
		<div class="settings">
			{@render toggle(
				'Listen all day',
				"For the day's transcript. Switched on here, it starts the next time Bitty opens on the watch.",
				current.watch.ambient,
				(on) => change('ambient', on)
			)}
			{@render toggle(
				'Answer to her name',
				'Say her name anywhere in what you say: the watch hears it all day and comes on. Switched on here, it starts the next time Bitty opens on the watch.',
				current.watch.wake,
				(on) => change('wake', on)
			)}
			<form
				class="setting"
				onsubmit={(event) => {
					event.preventDefault();
					void change('wake_words', typedNames());
				}}
			>
				<div>
					<div class="font-medium">Her names</div>
					<div class="text-sm text-muted-foreground">
						What she answers to, commas between: up to five, in English letters (the watch's spotter
						hears English sounds).
					</div>
				</div>
				<div class="flex gap-2">
					<Input class="w-56" aria-label="Her names" placeholder="Bitty" bind:value={names} />
					<Button
						type="submit"
						variant="outline"
						disabled={saving ||
							!typedNames().length ||
							typedNames().join() === current.watch.wake_words.join()}
					>
						Save
					</Button>
				</div>
			</form>
			{@render toggle(
				'Only my voice',
				'Called by name or overhearing a follow-up, she answers only your voice. It’s learned on the watch (Settings, Listening, Learn my voice) and stays there.',
				current.watch.only_me,
				(on) => change('only_me', on)
			)}
		</div>
	</Section>

	<Section
		title="Pages"
		about="The watch's pages between her face and Settings. Drag them into order; a page for something not connected stays hidden until it is."
	>
		{@const order = current.watch.pages}
		<ol class="settings" aria-label="Pages, in order">
			{#each allPages(order) as page (page)}
				{@const on = order.includes(page)}
				{@const at = order.indexOf(page)}
				<li
					class="setting page"
					data-dragged={dragged === page}
					draggable={on && !saving}
					ondragstart={() => (dragged = page)}
					ondragend={() => (dragged = null)}
					ondragover={(event) => {
						if (dragged && on) event.preventDefault();
					}}
					ondrop={(event) => {
						event.preventDefault();
						if (dragged && dragged !== page && on) void change('pages', moved(order, dragged, at));
						dragged = null;
					}}
				>
					<div class="flex items-center gap-3">
						<GripVerticalIcon
							class="size-4 shrink-0 text-muted-foreground"
							data-hidden={!on}
							aria-hidden="true"
						/>
						<span class="font-medium" class:text-muted-foreground={!on}>{PAGES[page]}</span>
					</div>
					<div class="flex items-center gap-1">
						<!-- for a phone or a keyboard, where dragging doesn't work -->
						<Button
							variant="ghost"
							size="icon"
							aria-label="Move {PAGES[page]} earlier"
							disabled={saving || !on || at === 0}
							onclick={() => change('pages', moved(order, page, at - 1))}
						>
							<ArrowUpIcon />
						</Button>
						<Button
							variant="ghost"
							size="icon"
							aria-label="Move {PAGES[page]} later"
							disabled={saving || !on || at === order.length - 1}
							onclick={() => change('pages', moved(order, page, at + 1))}
						>
							<ArrowDownIcon />
						</Button>
						<Switch
							class="ms-2"
							bind:checked={
								() => on,
								(turned) =>
									change('pages', turned ? [...order, page] : order.filter((p) => p !== page))
							}
							disabled={saving}
							aria-label="Show {PAGES[page]}"
						/>
					</div>
				</li>
			{/each}
		</ol>
	</Section>

	<Section
		title="Worker"
		about="Better ears and a better voice than the watch's own, on a GPU. When it doesn't answer, the watch hears and speaks on its own."
	>
		<LedLine lit={workerLamp(worker).lit} class="mb-4">{workerLamp(worker).text}</LedLine>
		<div class="settings">
			{@render toggle(
				'Hear with it',
				'Off: the watch’s own speech recognition hears.',
				current.watch.hearing === 'worker',
				(on) => change('hearing', on ? 'worker' : 'watch')
			)}
			{@render toggle(
				'Speak with it',
				'Off: the watch’s own voice speaks.',
				current.watch.speaking === 'worker',
				(on) => change('speaking', on ? 'worker' : 'watch')
			)}
		</div>
	</Section>

	<p class="mt-10 text-sm text-muted-foreground">Last changed {when(current.changed_at)}.</p>
{/if}

<style>
	.settings {
		display: flex;
		flex-direction: column;
	}
	.setting {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		justify-content: space-between;
		gap: 0.75rem 1.5rem;
		padding: 0.875rem 0;
		border-bottom: 1px solid var(--border);
	}
	/* the words take what's left, and give way to the control on a phone */
	.setting > :first-child {
		flex: 1 1 14rem;
	}
	.setting:last-child {
		border-bottom: none;
	}
	/* a language's voices, under its name */
	.group {
		padding-top: 1.25rem;
		font-size: 0.75rem;
		font-weight: 600;
		letter-spacing: 0.04em;
		text-transform: uppercase;
		color: var(--muted-foreground);
	}
	.page[draggable='true'] {
		cursor: grab;
	}
	.page[data-dragged='true'] {
		opacity: 0.5;
	}
	.page :global([data-hidden='true']) {
		visibility: hidden;
	}
</style>
