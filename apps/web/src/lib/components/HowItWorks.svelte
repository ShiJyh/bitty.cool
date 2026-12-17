<script lang="ts">
	// Who talks to whom: the watch only to her server; the server, on a machine
	// of yours, to everything else; messages back by Web Push, sealed for the watch
	const PARTS = [
		{
			name: 'Your assistant',
			what: 'Hermes Agent or OpenClaw: anything you say that isn’t a command, and what it wants to tell you.'
		},
		{
			name: 'The worker',
			what: 'An NVIDIA GPU, optional: her hearing and her voice, and each night, who said what.'
		},
		{
			name: 'Your coding agents',
			what: 'OpenChamber (OpenCode), Claude Code and Codex: what they wait on you for.'
		},
		{
			name: 'Your home',
			what: 'Home Assistant’s own assistant, and machines to wake or check on.'
		}
	];
</script>

<section aria-labelledby="how-title">
	<h2 id="how-title">How it works</h2>
	<p class="lede">
		The watch talks only to her server. The server runs on a machine of yours and talks to
		everything else, so the watch never holds a key to any of it, and every connection is optional.
	</p>

	<figure class="map">
		<div class="node watch">
			<strong>Your watch</strong>
			<span>Wear OS. Wi-Fi, your phone or LTE: anywhere it can reach her address.</span>
		</div>
		<div class="wire" aria-hidden="true"><span>HTTPS</span></div>
		<div class="home">
			<p class="home-name">Your machines</p>
			<div class="node hub">
				<strong>Her server</strong>
				<span>Docker Compose, with its database and the console, her web pages.</span>
			</div>
			<ul class="parts">
				{#each PARTS as part (part.name)}
					<li class="node">
						<strong>{part.name}</strong>
						<span>{part.what}</span>
					</li>
				{/each}
			</ul>
		</div>
		<div class="node push">
			<strong>Messages to the watch</strong>
			<span>
				Her server sends them by standard Web Push, straight to the watch’s push service (Google’s,
				through Play services on the watch, or a UnifiedPush distributor such as ntfy). Each is
				sealed for that one watch with keys only it and her server hold: the push service sees when
				one goes and roughly how big, never what it says. Nothing to set up, no account to make.
			</span>
		</div>
		<figcaption class="visually-hidden">
			The watch reaches her server over HTTPS. Her server, on your machines, connects to your
			assistant, the worker, your coding agents and your home. Messages back to the watch go by Web
			Push, sealed for that watch.
		</figcaption>
	</figure>

	<h3>When you talk to her</h3>
	<ol class="steps">
		<li>
			The watch records until you stop and sends it to her server. The worker hears it; without one,
			the watch’s own speech recognition does.
		</li>
		<li>
			If what you said is one of your commands, the server runs it and she says what came of it, in
			about a second.
		</li>
		<li>
			Anything else goes to your assistant. Its answer streams back, and she speaks each sentence as
			it arrives.
		</li>
		<li>If your assistant wants your OK for something, the watch asks you first.</li>
	</ol>
</section>

<style>
	.map {
		margin: 2.5rem 0 0;
		display: grid;
		gap: 0;
		grid-template-areas: 'watch' 'wire' 'home' 'push';
	}

	@media (min-width: 52rem) {
		.map {
			grid-template-columns: 13rem 6rem 1fr;
			grid-template-areas:
				'watch wire home'
				'. . push';
			align-items: start;
		}
	}

	.node {
		display: flex;
		flex-direction: column;
		gap: 0.3rem;
		padding: 0.9rem 1rem;
		border-radius: var(--radius);
		background: var(--card);
		line-height: 1.45;
	}

	.node strong {
		font-weight: 600;
	}

	.node span {
		font-size: 0.92rem;
		color: var(--color-faint);
	}

	.watch {
		grid-area: watch;
	}

	@media (min-width: 52rem) {
		.watch {
			margin-top: 3rem;
		}
	}

	/* the line between the watch and home, down on a phone, across on a wider screen */
	.wire {
		grid-area: wire;
		position: relative;
		height: 3rem;
		display: flex;
		align-items: center;
		justify-content: center;
	}

	.wire::before {
		content: '';
		position: absolute;
		left: 50%;
		top: 0;
		bottom: 0;
		border-left: 2px dotted var(--bitty-led);
	}

	.wire span {
		position: relative;
		padding: 0.1rem 0.5rem;
		font-family: var(--bitty-font-mono);
		font-size: 0.75rem;
		color: var(--bitty-cyan-100);
		background: var(--color-dark);
	}

	@media (min-width: 52rem) {
		.wire {
			height: auto;
			margin-top: 4.25rem;
		}

		.wire::before {
			left: 0;
			right: 0;
			top: 50%;
			bottom: auto;
			border-left: none;
			border-top: 2px dotted var(--bitty-led);
		}
	}

	/* your machines: everything inside the dashed line stays there */
	.home {
		grid-area: home;
		padding: 1rem;
		border: 1px dashed color-mix(in oklab, var(--bitty-violet-300) 45%, transparent);
		border-radius: calc(var(--radius) * 1.6);
	}

	.home-name {
		margin: 0 0 0.75rem;
		font-size: 0.85rem;
		color: var(--color-accent);
	}

	.hub {
		background: color-mix(in oklab, var(--bitty-violet-800) 55%, var(--bitty-ink));
	}

	.parts {
		list-style: none;
		margin: 0.75rem 0 0;
		padding: 0 0 0 1rem;
		display: grid;
		gap: 0.5rem;
		border-left: 2px dotted var(--bitty-led);
	}

	@media (min-width: 40rem) {
		.parts {
			grid-template-columns: 1fr 1fr;
		}
	}

	.push {
		grid-area: push;
		margin-top: 1rem;
		background: transparent;
		border: 1px solid var(--border);
	}

	h3 {
		margin: 3rem 0 0;
		font-size: 1.2rem;
	}

	.steps {
		margin: 1rem 0 0;
		padding-left: 1.4rem;
		display: grid;
		gap: 0.6rem;
		max-width: 40rem;
		line-height: 1.55;
	}

	.steps li::marker {
		color: var(--color-accent);
		font-family: var(--bitty-font-mono);
	}
</style>
