<script lang="ts">
	// The watches paired with this Bitty, and pairing another: closed until
	// opened here for ten minutes; the watch shows a code, typed here.
	import { onMount } from 'svelte';
	import { Button } from '#lib/components/ui/button/index.js';
	import { Input } from '#lib/components/ui/input/index.js';
	import Confirm from '#lib/components/Confirm.svelte';
	import LedLine from '#lib/components/LedLine.svelte';
	import Loading from '#lib/components/Loading.svelte';
	import Section from '#lib/components/Section.svelte';
	import { act, read } from '#lib/act.js';
	import { api, inHermes, post, type Watches } from '#lib/api.svelte.js';
	import { ago } from '#lib/format.js';

	// how many watches are paired, for the page around it
	let { paired = $bindable(0) }: { paired?: number } = $props();

	let watches = $state<Watches | null>(null);
	let problem = $state<string | null>(null);
	let code = $state('');
	let adbPass = $state<string | null>(null);
	let now = $state(Date.now() / 1000);

	async function load() {
		problem = await read(async () => {
			watches = await api<Watches>('/v1/console/watches');
			paired = watches.watches.length;
		}, watches !== null);
	}

	onMount(() => {
		void load();
		const tick = setInterval(() => (now = Date.now() / 1000), 1000);
		// while pairing is open, who asks shows as they ask; quietly, as a
		// connection that drops for a moment would otherwise toast every time
		const poll = setInterval(async () => {
			if (!watches?.open_until) return;
			try {
				watches = await api<Watches>('/v1/console/watches');
				paired = watches.watches.length;
			} catch {
				// asked again in a moment
			}
		}, 3000);
		return () => {
			clearInterval(tick);
			clearInterval(poll);
		};
	});

	async function pairing(body: object, done?: string): Promise<boolean> {
		const asked = await act(() => post('/v1/console/watches/pairing', body), done);
		if (asked) await load();
		return asked;
	}

	async function approve(event: SubmitEvent) {
		event.preventDefault();
		// a code mistyped stays, to be put right
		if (await pairing({ approve: code }, 'Paired')) code = '';
	}

	async function adb() {
		await act(async () => {
			adbPass = (await post<{ adb_pass: string }>('/v1/console/watches/pairing', { adb: true }))
				.adb_pass;
		});
	}

	async function forget(watch: string) {
		const path = `/v1/console/watches/${encodeURIComponent(watch)}`;
		if (await act(() => post(path, { forget: true }), 'Unpaired')) await load();
	}

	const left = (until: number) => {
		const seconds = Math.max(0, Math.round(until - now));
		return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;
	};
	// Bitty's own address: in Hermes's dashboard this page's is the dashboard's
	const address = $derived(watches?.address ?? (inHermes ? null : location.origin));
	// the watch talks only HTTPS: a plain http:// address can't pair
	const plain = $derived(address?.startsWith('http:') ?? false);
</script>

<Section
	id="watches"
	title="Watches"
	about="Each watch pairs with this Bitty once, with a key of its own; unpairing one shuts it out at once."
>
	{#if watches === null}
		<Loading {problem} retry={load}><p class="text-sm text-muted-foreground">Asking…</p></Loading>
	{:else}
		{#if watches.watches.length === 0}
			<p class="text-muted-foreground">
				No watch is paired yet. Install Bitty on the watch, then pair it here.
			</p>
		{:else}
			<ul class="rows">
				{#each watches.watches as watch (watch.id)}
					<li>
						<span class="led" data-lit={watch.push === 'on'}></span>
						<div class="min-w-0 flex-1">
							<div class="font-medium">{watch.name}</div>
							<div class="text-sm text-muted-foreground">
								Last seen {ago(watch.last_seen)}{watch.address
									? `, from ${watch.address}`
									: ''}{watch.push === 'on'
									? ''
									: watch.push === 'blocked'
										? '. Registered on a push service this server no longer sends to: add its host to BITTY_PUSH_HOSTS to get messages.'
										: watch.push === 'update'
											? '. Its app is older than this server: update the watch app to get messages.'
											: '. Not registered for messages yet: open Bitty on it.'}
							</div>
						</div>
						<Confirm
							label="Unpair"
							title={`Unpair ${watch.name}?`}
							description="Its key stops working at once; to use it with this Bitty again, pair it again."
							confirm="Unpair"
							onconfirm={() => forget(watch.id)}
						/>
					</li>
				{/each}
			</ul>
		{/if}

		<div class="mt-6">
			{#if !address}
				<!-- in Hermes's dashboard, without BITTY_PUBLIC_URL: this page's address isn't Bitty's -->
				<p class="text-sm text-muted-foreground">
					Pair a watch from Bitty's console at Bitty's own address.
				</p>
			{:else if plain}
				<LedLine lit="warn">
					This console is open at <code>{address}</code>, and the watch talks only HTTPS. Open it at
					Bitty’s https:// address to pair, or set <code>BITTY_PUBLIC_URL</code> to it.
				</LedLine>
			{:else if watches.open_until}
				<LedLine lit>
					Pairing is open for
					<span class="tabular-nums">{left(watches.open_until)}</span>. On the watch, open Bitty and
					type this address: <code>{address}</code>
				</LedLine>
				<form class="mt-4 flex flex-wrap items-center gap-2" onsubmit={approve}>
					<Input
						class="w-40 font-mono tracking-widest"
						inputmode="numeric"
						autocomplete="off"
						placeholder="123 456"
						aria-label="The code the watch shows"
						bind:value={code}
					/>
					<Button type="submit" disabled={code.replace(/\s/g, '').length !== 6}>Pair</Button>
					<Button variant="outline" onclick={() => pairing({ open: false })}>Close pairing</Button>
				</form>
				<!-- who asks appears as they ask: said to a screen reader too -->
				<div aria-live="polite">
					{#if watches.pending.length}
						<p class="mt-4 text-sm text-muted-foreground">
							Waiting: pair only the one whose code your watch shows.
						</p>
						<ul class="rows text-sm">
							{#each watches.pending as asking (asking.asked_at)}
								<li>
									<span class="led" data-lit="true"></span>
									<span>{asking.name}, from {asking.address}, asked {ago(asking.asked_at)}</span>
								</li>
							{/each}
						</ul>
					{/if}
				</div>
			{:else}
				<div class="flex flex-wrap gap-2">
					<Button onclick={() => pairing({ open: true })}>Pair a watch</Button>
					<Button variant="outline" onclick={adb}>Pair over adb</Button>
				</div>
			{/if}
			{#if adbPass && !plain}
				<p class="mt-4 text-sm text-muted-foreground">
					With the watch connected over adb (and Bitty installed on it), run this within ten
					minutes. The pass works once.
				</p>
				<pre
					class="command">adb shell am broadcast -n cool.bitty.watch/.server.ProvisionReceiver -a cool.bitty.watch.PAIR --es url {address} --es pass {adbPass}</pre>
			{/if}
		</div>
	{/if}
</Section>

<style>
	.command {
		margin-top: 0.5rem;
		padding: 0.75rem 1rem;
		overflow-x: auto;
		border-radius: var(--radius);
		background: var(--muted);
		font-size: 0.8rem;
		white-space: pre-wrap;
		word-break: break-all;
	}
</style>
