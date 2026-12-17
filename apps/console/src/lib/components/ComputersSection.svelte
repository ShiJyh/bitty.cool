<script lang="ts">
	// The computers whose Claude Code and Codex reach the watch: each has a
	// token of its own for its hook (bitty-agent), shown once when it's made;
	// revoking one shuts it out at once.
	import { onMount } from 'svelte';
	import { Button } from '#lib/components/ui/button/index.js';
	import { Input } from '#lib/components/ui/input/index.js';
	import Confirm from '#lib/components/Confirm.svelte';
	import LedLine from '#lib/components/LedLine.svelte';
	import Loading from '#lib/components/Loading.svelte';
	import Section from '#lib/components/Section.svelte';
	import { act, read } from '#lib/act.js';
	import { api, inHermes, post, type Computers, type Watches } from '#lib/api.svelte.js';
	import { ago } from '#lib/format.js';

	// where the hook is published: the release the watch app comes from
	const HOOK =
		'https://raw.githubusercontent.com/avilabss/bitty.cool/v1.0.0/apps/agent-hook/bitty-agent';
	const REPOSITORY = 'avilabss/bitty.cool';

	let computers = $state<Computers | null>(null);
	let problem = $state<string | null>(null);
	let name = $state('');
	// the token just made: shown this once, with how to set the computer up
	let made = $state<{ name: string; token: string } | null>(null);
	// Bitty's own address, for the setup command (the watches' address)
	let address = $state<string | null>(inHermes ? null : location.origin);

	async function load() {
		problem = await read(async () => {
			computers = await api<Computers>('/v1/console/computers');
		}, computers !== null);
	}

	onMount(() => {
		void load();
		void api<Watches>('/v1/console/watches').then(
			(found) => (address = found.address ?? address),
			() => {}
		);
	});

	async function connect(event: SubmitEvent) {
		event.preventDefault();
		await act(async () => {
			made = await post<{ id: string; name: string; token: string }>('/v1/console/computers', {
				name
			});
			name = '';
		});
		await load();
	}

	async function revoke(computer: string) {
		const path = `/v1/console/computers/${encodeURIComponent(computer)}`;
		if (await act(() => post(path, { forget: true }), 'Revoked')) await load();
	}
</script>

<Section
	id="computers"
	title="Computers"
	about="Claude Code and Codex on your computers ask on the watch while you're away from them: a tool to allow, a question, a turn that ended. Each computer has a token of its own."
>
	{#if computers === null}
		<Loading {problem} retry={load}><p class="text-sm text-muted-foreground">Asking…</p></Loading>
	{:else}
		{#if computers.computers.length === 0}
			<p class="text-muted-foreground">No computer is connected yet.</p>
		{:else}
			<ul class="rows">
				{#each computers.computers as computer (computer.id)}
					<li>
						<span class="led" data-lit={computer.last_seen !== null}></span>
						<div class="min-w-0 flex-1">
							<div class="font-medium">{computer.name}</div>
							<div class="text-sm text-muted-foreground">
								{computer.last_seen === null
									? 'Not heard from yet.'
									: `Last asked ${ago(computer.last_seen)}.`}
							</div>
						</div>
						<Confirm
							label="Revoke"
							title={`Revoke ${computer.name}?`}
							description="Its token stops working at once, and what it asked goes from the watch. To connect it again, make a new token."
							confirm="Revoke"
							onconfirm={() => revoke(computer.id)}
						/>
					</li>
				{/each}
			</ul>
		{/if}

		<form class="mt-6 flex flex-wrap items-center gap-2" onsubmit={connect}>
			<Input
				class="w-56"
				autocomplete="off"
				placeholder="Studio laptop"
				aria-label="The computer's name"
				maxlength={60}
				bind:value={name}
			/>
			<Button type="submit" disabled={!name.trim()}>Connect a computer</Button>
		</form>

		{#if made}
			<div class="mt-6" aria-live="polite">
				<LedLine lit>
					{made.name}’s token, shown this once. Copy it now: Bitty keeps only its fingerprint.
				</LedLine>
				<pre class="command">{made.token}</pre>
				<p class="mt-4 text-sm text-muted-foreground">On {made.name}, in a terminal:</p>
				<pre class="command">curl -fsSLo ~/.local/bin/bitty-agent {HOOK}
chmod +x ~/.local/bin/bitty-agent
bitty-agent setup {address ?? 'https://bitty.example.org'}</pre>
				<p class="mt-2 text-sm text-muted-foreground">
					It asks for the token, keeps it readable by you alone and checks that Bitty takes it.
					Then, for Claude Code, in Claude Code:
				</p>
				<pre class="command">/plugin marketplace add {REPOSITORY}
/plugin install bitty-agent@bitty</pre>
				<p class="mt-2 text-sm text-muted-foreground">For Codex, in a terminal:</p>
				<pre class="command">bitty-agent codex-hooks &gt; ~/.codex/hooks.json</pre>
				<p class="mt-2 text-sm text-muted-foreground">
					(merge by hand if you have hooks there already), then start Codex and pick
					<em>Trust all and continue</em>. While you're at the computer nothing changes: the
					terminal asks. The watch asks once its screen is locked or it's been idle for two minutes.
				</p>
				<Button class="mt-4" variant="outline" onclick={() => (made = null)}>Done</Button>
			</div>
		{/if}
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
