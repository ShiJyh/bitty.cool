<script lang="ts">
	// The night's judges: language models that say which voices are played
	// back, tried in order. A key is typed once and never shown again.
	import { onMount } from 'svelte';
	import { Button } from '#lib/components/ui/button/index.js';
	import { Input } from '#lib/components/ui/input/index.js';
	import LedLine from '#lib/components/LedLine.svelte';
	import Section from '#lib/components/Section.svelte';
	import Loading from '#lib/components/Loading.svelte';
	import { act, read } from '#lib/act.js';
	import { api, post, type JudgeCheck, type Judges } from '#lib/api.svelte.js';

	const MAX = 5;

	interface Row {
		url: string;
		model: string;
		/** what was saved for it: a key or none */
		hasKey: boolean;
		/** typed here: a new key; '' leaves the saved one as it is */
		key: string;
		dropKey: boolean;
	}

	let saved = $state<Judges | null>(null);
	let rows = $state<Row[]>([]);
	let checks = $state<JudgeCheck[] | null>(null);
	let checkFailed = $state<string | null>(null);
	let saving = $state(false);
	let problem = $state<string | null>(null);

	async function check() {
		checks = null;
		checkFailed = null;
		try {
			checks = (await api<{ judges: JudgeCheck[] }>('/v1/console/judges/check')).judges;
		} catch (error) {
			checkFailed = (error as Error).message;
		}
	}

	async function load() {
		problem = await read(async () => {
			saved = await api<Judges>('/v1/console/judges');
			rows = saved.judges.map((j) => ({
				url: j.url,
				model: j.model,
				hasKey: j.key,
				key: '',
				dropKey: false
			}));
		}, saved !== null);
		if (saved !== null) void check();
	}

	onMount(load);

	const changed = $derived(
		saved !== null &&
			(rows.length !== saved.judges.length ||
				rows.some(
					(row, i) =>
						row.url !== saved!.judges[i].url ||
						row.model !== saved!.judges[i].model ||
						row.key !== '' ||
						row.dropKey
				))
	);

	function move(i: number, by: number) {
		const [row] = rows.splice(i, 1);
		rows.splice(i + by, 0, row);
	}

	async function save(event: SubmitEvent) {
		event.preventDefault();
		saving = true;
		const judges = rows.map((row) => ({
			url: row.url.trim(),
			model: row.model.trim(),
			// left out: the key stays as it was
			...(row.dropKey ? { key: '' } : row.key ? { key: row.key } : {})
		}));
		if (await act(() => post('/v1/console/judges', { judges }), 'Saved')) await load();
		saving = false;
	}

	function status(i: number): { lit: boolean | 'warn'; text: string } {
		if (changed) return { lit: false, text: 'Save to check it.' };
		if (checkFailed) return { lit: false, text: `Not checked: ${checkFailed}` };
		const found = checks?.[i];
		if (!found) return { lit: false, text: 'Asking it…' };
		if (!found.answers) return { lit: 'warn', text: `Doesn’t answer the worker (${found.error}).` };
		if (found.model === false)
			return { lit: 'warn', text: 'Answers, but doesn’t list this model.' };
		return { lit: true, text: 'Answers the worker.' };
	}
</script>

<Section
	title="The night's judge"
	about="A language model reads what each voice said in a recording and says which are played back (a TV, a video), so the day leaves them out. Any OpenAI-compatible endpoint, such as llama.cpp's server or Ollama; the worker tries them in order, the next when one fails. Without one, music is still told apart and your marks still count."
>
	{#if saved === null}
		<Loading {problem} retry={load}><p class="text-sm text-muted-foreground">Asking…</p></Loading>
	{:else}
		<form class="flex flex-col gap-4" onsubmit={save}>
			{#each rows as row, i (i)}
				{@const shown = status(i)}
				<div class="judge">
					<div class="flex items-center gap-2">
						<span class="w-5 shrink-0 text-sm text-muted-foreground">{i + 1}.</span>
						<Input
							class="flex-1"
							aria-label="Its address"
							placeholder="http://host:8080/v1"
							bind:value={row.url}
						/>
					</div>
					<div class="mt-2 flex flex-wrap items-center gap-2 pl-7">
						<Input class="w-56" aria-label="The model" placeholder="model" bind:value={row.model} />
						<Input
							class="w-56"
							type="password"
							autocomplete="off"
							aria-label="Its key"
							placeholder={row.dropKey
								? 'no key'
								: row.hasKey
									? 'key kept'
									: 'key, if it needs one'}
							disabled={row.dropKey}
							bind:value={row.key}
						/>
					</div>
					<div class="mt-2 flex flex-wrap items-center gap-2 pl-7 text-sm">
						<LedLine lit={shown.lit} class="mr-auto">{shown.text}</LedLine>
						{#if row.hasKey}
							<Button variant="ghost" size="sm" onclick={() => (row.dropKey = !row.dropKey)}>
								{row.dropKey ? 'Keep its key' : 'Forget its key'}
							</Button>
						{/if}
						<Button variant="ghost" size="sm" disabled={i === 0} onclick={() => move(i, -1)}>
							Up
						</Button>
						<Button
							variant="ghost"
							size="sm"
							disabled={i === rows.length - 1}
							onclick={() => move(i, 1)}
						>
							Down
						</Button>
						<Button variant="ghost" size="sm" onclick={() => rows.splice(i, 1)}>Remove</Button>
					</div>
				</div>
			{:else}
				<LedLine>No judge: nothing is judged.</LedLine>
			{/each}
			<div class="flex flex-wrap items-center gap-2">
				<Button
					variant="outline"
					disabled={rows.length >= MAX}
					onclick={() => rows.push({ url: '', model: '', hasKey: false, key: '', dropKey: false })}
				>
					Add a judge
				</Button>
				<Button type="submit" disabled={!changed || saving}>Save</Button>
			</div>
		</form>
		<p class="mt-2 text-sm text-muted-foreground">
			{#if saved.from === 'environment'}
				From the server’s settings (<code>BITTY_JUDGE_URL</code>) until saved here.
			{:else}
				Saved here; the server’s own setting is no longer used.
			{/if} A judge on a hosted service is sent what was said: keep it on your network unless you mean
			otherwise.
		</p>
	{/if}
</Section>

<style>
	.judge {
		padding-bottom: 1rem;
		border-bottom: 1px solid var(--border);
	}
</style>
