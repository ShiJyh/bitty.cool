<script lang="ts">
	import { Button } from '#lib/components/ui/button/index.js';
	import * as Card from '#lib/components/ui/card/index.js';
	import { Input } from '#lib/components/ui/input/index.js';
	import { Label } from '#lib/components/ui/label/index.js';
	import LedFace from '#lib/components/LedFace.svelte';
	import { checkSession, inHermes, post, session } from '#lib/api.svelte.js';

	let password = $state('');
	let problem = $state('');
	let busy = $state(false);
	// a browser keeps the login's cookie only over HTTPS (or on this computer)
	const plain =
		location.protocol === 'http:' && !/^(localhost|127\.0\.0\.1|\[::1\])$/.test(location.hostname);

	async function logIn(event: SubmitEvent) {
		event.preventDefault();
		busy = true;
		problem = '';
		try {
			await post('/v1/console/login', { password });
			password = '';
			await checkSession();
			// the password was right, but the browser dropped the cookie
			if (!session.in)
				problem =
					'Logged in, but this browser didn’t keep the login: open Bitty at its https:// address.';
		} catch (error) {
			problem = (error as Error).message;
		} finally {
			busy = false;
		}
	}
</script>

<svelte:head>
	<title>Bitty</title>
</svelte:head>

<main class="flex min-h-dvh items-center justify-center p-4">
	<Card.Root class="w-full max-w-sm">
		<Card.Header class="items-center text-center">
			<div class="mx-auto mb-3 w-24"><LedFace mood="idle" label="Bitty's face" /></div>
			<Card.Title class="bitty-display text-3xl">Bitty</Card.Title>
			<Card.Description>Her console. Your password, please.</Card.Description>
		</Card.Header>
		<Card.Content>
			{#if inHermes}
				<!-- the dashboard signs in for whoever it let in; no second password -->
				<p class="text-sm text-destructive">
					Hermes's dashboard couldn't sign in to Bitty's server: give the dashboard its sign-in, and
					<code>BITTY_DASHBOARD_FILE</code> with the token
					<code>bitty-server dashboard-token</code> prints.
				</p>
			{:else if !session.setUp}
				<p class="text-sm text-destructive">
					No password is set on Bitty's server yet. Where Bitty runs:
					<code>docker compose exec server bitty-server password</code>
				</p>
			{:else}
				{#if plain}
					<p class="mb-4 text-sm text-destructive">
						This page is plain http://, so the browser won't keep a login. Open Bitty at its
						https:// address.
					</p>
				{/if}
				<form class="space-y-4" onsubmit={logIn}>
					<div class="space-y-2">
						<Label for="password">Password</Label>
						<Input
							id="password"
							type="password"
							autocomplete="current-password"
							required
							autofocus
							bind:value={password}
						/>
					</div>
					{#if problem}<p class="text-sm text-destructive" role="alert">{problem}</p>{/if}
					<Button type="submit" class="w-full" disabled={busy}>Log in</Button>
				</form>
			{/if}
		</Card.Content>
	</Card.Root>
</main>
