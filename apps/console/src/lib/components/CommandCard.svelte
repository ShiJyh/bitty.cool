<script lang="ts">
	import ChevronDownIcon from '@lucide/svelte/icons/chevron-down';
	import { Badge } from '#lib/components/ui/badge/index.js';
	import { Button } from '#lib/components/ui/button/index.js';
	import * as Card from '#lib/components/ui/card/index.js';
	import { Input } from '#lib/components/ui/input/index.js';
	import { Label } from '#lib/components/ui/label/index.js';
	import { Switch } from '#lib/components/ui/switch/index.js';
	import { Textarea } from '#lib/components/ui/textarea/index.js';
	import Confirm from '#lib/components/Confirm.svelte';
	import { act } from '#lib/act.js';
	import { post, type Command } from '#lib/api.svelte.js';

	let {
		command,
		proposal = false,
		changed
	}: { command: Command; proposal?: boolean; changed: () => Promise<boolean> } = $props();

	let open = $state(false);
	let saving = $state(false);
	// what the server answered to a switch, until a fresh read has it too
	let enabled = $state<boolean | undefined>();
	let editing = $state(false);
	let draft = $state({ description: '', phrases: '', command: '' });

	function edit() {
		draft = {
			description: command.description ?? '',
			phrases: (command.said_as ?? []).join(', '),
			command: command.command ?? ''
		};
		editing = true;
	}

	async function run(path: string, body: object, done: string) {
		saving = true;
		if (await act(() => post(`/v1/console/commands/${path}`, { id: command.id, ...body }), done)) {
			editing = false;
			await changed();
		}
		saving = false;
	}

	async function enable(on: boolean) {
		saving = true;
		await act(
			async () => {
				const saved = await post<{ enabled: boolean }>('/v1/console/commands/enable', {
					id: command.id,
					enabled: on
				});
				enabled = saved.enabled;
			},
			on ? 'Switched on' : 'Switched off'
		);
		if (await changed()) enabled = undefined;
		saving = false;
	}

	async function save(event: SubmitEvent) {
		event.preventDefault();
		await run(
			'update',
			{
				description: draft.description,
				command: draft.command,
				phrases: draft.phrases
					.split(',')
					.map((p) => p.trim())
					.filter(Boolean)
			},
			'Saved'
		);
	}
</script>

<Card.Root size="sm" class={proposal ? 'proposed' : command.enabled === false ? 'opacity-70' : ''}>
	<Card.Header>
		<button
			type="button"
			class="flex min-w-0 items-start gap-2 text-left"
			aria-expanded={open}
			onclick={() => (open = !open)}
		>
			<ChevronDownIcon
				class="mt-0.5 size-4 shrink-0 text-muted-foreground transition-transform {open
					? ''
					: '-rotate-90'}"
			/>
			<span class="min-w-0 space-y-1.5">
				<Card.Title>{command.description}</Card.Title>
				<span class="flex flex-wrap gap-1">
					{#each command.said_as ?? [] as phrase (phrase)}<Badge variant="secondary">
							{phrase}
						</Badge>{/each}
				</span>
			</span>
		</button>
		{#if !proposal}
			<Card.Action>
				<!-- shows what the server has; a change shows once it's saved -->
				<Switch
					bind:checked={() => enabled ?? command.enabled ?? true, enable}
					disabled={saving}
					aria-label="On: {command.description}"
				/>
			</Card.Action>
		{/if}
	</Card.Header>
	{#if open}
		<Card.Content class="space-y-4">
			{#if editing}
				<form class="space-y-4" onsubmit={save}>
					<div class="space-y-2">
						<Label for="description-{command.id}">What it does</Label>
						<Input id="description-{command.id}" bind:value={draft.description} />
					</div>
					<div class="space-y-2">
						<Label for="phrases-{command.id}">Phrases, commas between them</Label>
						<Input id="phrases-{command.id}" bind:value={draft.phrases} />
					</div>
					<div class="space-y-2">
						<Label for="command-{command.id}">Runs, in the agent's container (30 s at most)</Label>
						<Textarea
							id="command-{command.id}"
							class="font-mono text-xs"
							rows={4}
							bind:value={draft.command}
						/>
					</div>
					<div class="flex gap-2">
						<Button type="submit">Save</Button>
						<Button variant="ghost" onclick={() => (editing = false)}>Cancel</Button>
					</div>
				</form>
			{:else}
				<pre
					class="overflow-x-auto rounded-lg border bg-background/60 p-3 font-mono text-xs whitespace-pre-wrap">{command.command}</pre>
				<div class="flex flex-wrap gap-2">
					{#if proposal}
						<Button onclick={() => run('approve', {}, 'Approved: it runs from now on')}>
							Approve
						</Button>
						<Button variant="outline" onclick={edit}>Edit</Button>
						<Confirm
							label="No"
							size="default"
							variant="ghost"
							title="Turn this command down?"
							description="Bitty won’t propose it again."
							confirm="Turn down"
							onconfirm={() => run('remove', {}, 'Turned down: she won’t propose it again')}
						/>
					{:else}
						<Button variant="outline" onclick={edit}>Edit</Button>
						<Confirm
							label="Delete"
							size="default"
							variant="destructive"
							title="Delete this command?"
							description="It stops running, and Bitty won't propose it again."
							confirm="Delete"
							onconfirm={() => run('remove', {}, 'Deleted')}
						/>
					{/if}
				</div>
			{/if}
		</Card.Content>
	{/if}
</Card.Root>

<style>
	/* a proposal waits on the user: lit along its edge, as an unnamed voice is */
	:global(.proposed) {
		border-left: 2px solid color-mix(in oklab, var(--bitty-led) 55%, transparent);
	}
</style>
