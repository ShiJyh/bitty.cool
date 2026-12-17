<script lang="ts">
	import { resolve } from '$app/paths';
	import PanelFace from '$lib/components/PanelFace.svelte';
	import Features from '$lib/components/Features.svelte';
	import HowItWorks from '$lib/components/HowItWorks.svelte';
	import { CLONE, CLONE_DIR, RELEASES, REPO, repoFile } from '$lib/site';
	import { MOODS, type Mood } from '../../../../packages/face/player/player';

	let mood = $state<Mood | 'auto'>('auto');
	let playing = $state<Mood>('idle');

	// a heart in lit pixels, like the panel's
	const HEART = ['.##.##.', '#######', '#######', '.#####.', '..###..', '...#...'];
	const LIT = HEART.flatMap((row, y) => [...row].flatMap((c, x) => (c === '#' ? [[x, y]] : [])));

	// what a setup needs: lit, it must have; unlit, it can do without
	const NEEDS = [
		{
			need: true,
			name: 'A Wear OS watch',
			what: 'On Wear OS 5 or newer (the watch’s Settings, About watch, Software says which).'
		},
		{
			need: true,
			name: 'A machine that’s always on, with Docker',
			what: 'Linux, x86-64 or ARM64, with Docker Compose. A Raspberry Pi 4 or 5 is enough for her server.'
		},
		{
			need: true,
			name: 'An HTTPS address for it',
			what: 'A domain pointed at it (her installer’s Caddy gets the certificate), a Cloudflare Tunnel (nothing to open on your router), or a reverse proxy you already run.'
		},
		{
			need: true,
			name: 'A computer with adb, once',
			what: 'Android’s debugging tool, to put the watch app on the watch over Wi-Fi.'
		},
		{
			need: false,
			name: 'An assistant',
			what: 'Hermes Agent or OpenClaw, so you can ask her anything. Without one she still runs your commands and Home Assistant’s.'
		},
		{
			need: false,
			name: 'An NVIDIA GPU with 8 GB',
			what: 'On an x86-64 machine, for the worker: better hearing and speaking than the watch’s own, and the night’s transcript of who said what.'
		},
		{
			need: false,
			name: 'Coding agents, Home Assistant',
			what: 'Connect them whenever you like; the watch offers only what’s connected.'
		}
	];

	const KEPT = [
		[
			'Your watch',
			'Its own key, the chat’s last lines and recordings not yet sent. With Only my voice, your voice print, which is never sent anywhere.'
		],
		[
			'Her server',
			'Paired watches (a fingerprint of each key, never the key), settings, commands, and the day’s recordings: kept to replay for a week unless you change it.'
		],
		[
			'Her database',
			'The voices you named, the lines heard and your assistant’s notes on each day: 30 days unless you change it.'
		],
		['The worker', 'Its models. Nothing it hears.']
	];
</script>

<main>
	<div class="hero">
		<div class="stage">
			<PanelFace {mood} bind:playing />
		</div>

		<div class="prompt" role="radiogroup" aria-labelledby="mood-label">
			<span class="cmd" id="mood-label"><span class="caret">❯</span> bitty --mood</span>
			{#each ['auto', ...MOODS] as option (option)}
				<label class:playing={mood === 'auto' && option === playing}>
					<input type="radio" name="mood" value={option} bind:group={mood} />{option}
				</label>
			{/each}
		</div>

		<div class="intro">
			<h1>Bitty is an assistant on your wrist</h1>
			<p>
				Hold your watch’s key and talk. She answers out loud, runs your commands in about a second,
				and asks before your agents do anything. Open source and self-hosted: her server runs on a
				machine of yours, and keeps what she hears there.
			</p>
			<nav class="actions" aria-label="Start here">
				<a class="button primary" href="#start">Get started</a>
				<a class="button" href={resolve('/docs')}>Read the docs</a>
				<a class="button" href={REPO} rel="external noopener">Source on GitHub</a>
			</nav>
		</div>
	</div>

	<div class="content">
		<Features />

		<section aria-labelledby="agents-title">
			<h2 id="agents-title">Works with what you run</h2>
			<p class="lede">
				Bitty doesn’t bring her own brain. She’s the wrist for the agents you already use, and each
				one is optional.
			</p>
			<div class="agents">
				<div class="group">
					<h3>The assistant you talk to</h3>
					<p class="names">Hermes Agent, OpenClaw</p>
					<p>
						Anything you say that isn’t a command goes to it, and she speaks its answer. It can
						message your watch, offer you new commands and keep a note on each day she heard. It
						can’t approve anything or read a secret: those stay yours, on the watch.
					</p>
				</div>
				<div class="group">
					<h3>Your coding agents</h3>
					<p class="names">OpenChamber (OpenCode), Claude Code, Codex</p>
					<p>
						A tool’s permission, a question, a choice: answer with a tap or a short typed reply. All
						of OpenChamber’s; Claude Code’s permissions and questions; Codex’s permissions and its
						finished notice (its questions stay on the computer). Answered on the computer, it
						clears from your wrist.
					</p>
				</div>
				<div class="group">
					<h3>Your home</h3>
					<p class="names">Home Assistant, Wake-on-LAN</p>
					<p>
						“Turn off the kitchen light” goes to Home Assistant’s own assistant for the devices you
						exposed to it. “Wake the desktop” wakes it. Neither needs a model.
					</p>
				</div>
			</div>
			<p class="more">
				How to connect each: <a href={resolve('/docs/connections')}>Connect what you have</a>.
			</p>
		</section>

		<HowItWorks />

		<section aria-labelledby="privacy-title">
			<h2 id="privacy-title">What stays yours</h2>
			<p class="lede">
				Everything she keeps, she keeps on your machines. Here is all of it, and where it lives.
			</p>
			<div class="kept">
				<table>
					<thead>
						<tr><th scope="col">Where</th><th scope="col">What’s kept</th></tr>
					</thead>
					<tbody>
						{#each KEPT as [where, what] (where)}
							<tr><th scope="row">{where}</th><td>{what}</td></tr>
						{/each}
					</tbody>
				</table>
			</div>
			<ul class="promises">
				<li>
					<strong>Pause.</strong> One switch turns her microphone and voice off, with every other setting
					kept for when you switch her back on.
				</li>
				<li>
					<strong>Approvals are yours.</strong> Once or for the session, never “always”. Her server refuses
					your assistant any approval or secret, whatever it’s told.
				</li>
				<li>
					<strong>Her logs never hold what was said</strong>, nor keys, tokens or push addresses.
				</li>
				<li>
					<strong>Where it does leave.</strong> What you ask your assistant goes wherever your assistant
					sends it: a model at home keeps it home, a hosted one sees it. Without a worker, the watch hears
					with its own speech recognition (Google’s). Messages to the watch pass through its push service
					(Google’s, unless you use a UnifiedPush distributor such as ntfy), sealed for that watch: it
					sees when one goes and roughly how big, not what it says.
				</li>
				<li>
					<strong>Listen all day hears everyone near you</strong>, not only you. Tell the people
					around you, and check what the law where you live asks of you.
				</li>
			</ul>
			<p class="more">
				Who is trusted with what, in full: <a href={resolve('/docs/architecture')}
					>How Bitty fits together</a
				>.
			</p>
		</section>

		<section aria-labelledby="needs-title">
			<h2 id="needs-title">What you need</h2>
			<p class="lede">Lit: you need it. Unlit: optional, and connected whenever you like.</p>
			<ul class="needs">
				{#each NEEDS as item (item.name)}
					<li>
						<span class="led" class:on={item.need} aria-hidden="true"></span>
						<div>
							<strong>{item.name}</strong>
							<span class="visually-hidden">{item.need ? '(needed)' : '(optional)'}</span>
							<p>{item.what}</p>
						</div>
					</li>
				{/each}
			</ul>
		</section>

		<section id="start" aria-labelledby="start-title">
			<h2 id="start-title">Get started</h2>
			<p class="lede">
				The short way through. The <a href={resolve('/docs/install')}>install guide</a> has every step
				in full, and what to do when one goes wrong.
			</p>
			<ol class="start">
				<li>
					<h3>Get Bitty</h3>
					<p>
						On the machine that will run her server, check out the latest release, its tag from the
						<a href={RELEASES} rel="external noopener">releases page</a>:
					</p>
					<pre><code
							>git clone --branch &lt;tag&gt; {CLONE}
cd {CLONE_DIR}/deploy</code
						></pre>
				</li>
				<li>
					<h3>Run the installer</h3>
					<pre><code>./install.sh</code></pre>
					<p>
						It asks for her address, your time zone, how HTTPS is done and what to connect (a
						worker, your assistant, your coding agents), then downloads her images, starts them and
						checks that each part answers. Nothing to set up for messages to the watch. Run it again
						any time: it keeps your answers and asks only for what’s missing.
					</p>
				</li>
				<li>
					<h3>Open the console</h3>
					<p>
						Her web pages, at <code>https://&lt;her address&gt;/console/</code>, with the password
						you gave the installer. Its Now page shows what’s connected and what waits for you.
					</p>
				</li>
				<li>
					<h3>Put the app on your watch</h3>
					<p>
						Download <code>bitty-watch.apk</code> and <code>bitty-watch.dm</code> (its profile, so she
						opens fast) from the same release. A watch has no way to open an app file itself, so it goes
						on once with adb, over Wi-Fi: on the watch, turn on developer options (tap Software version
						in About watch seven times), then Wireless debugging, which shows an address and a pairing
						code. On the computer:
					</p>
					<pre><code
							>adb pair &lt;watch-ip&gt;:&lt;pairing-port&gt;
adb connect &lt;watch-ip&gt;:&lt;port&gt;
adb install-multiple bitty-watch.apk bitty-watch.dm</code
						></pre>
					<p>
						Then make her the watch’s assistant, so holding the key opens her: Settings, Apps,
						Choose default apps, Digital assistant app, Bitty.
					</p>
				</li>
				<li>
					<h3>Pair the watch</h3>
					<p>
						On the console: Settings, Watches, Pair a watch. Open Bitty on the watch, type her
						address, and type the six-digit code the watch shows into the console. The watch makes
						its own key; it never leaves the watch.
					</p>
				</li>
				<li>
					<h3>Say something</h3>
					<p>Hold the key and talk. She’s listening ⚡</p>
				</li>
			</ol>
			<nav class="actions" aria-label="Install">
				<a class="button primary" href={resolve('/docs/install')}>Read the install guide</a>
				<a class="button" href={RELEASES} rel="external noopener">Download the watch app</a>
			</nav>
		</section>

		<section aria-labelledby="questions-title">
			<h2 id="questions-title">Questions</h2>
			<div class="questions">
				<details>
					<summary>Which watches does she run on?</summary>
					<p>
						Wear OS 5 or newer (Android 14). Not an Apple Watch, and not a watch on another system
						(Fitbit, Garmin, or Galaxy Watches before Wear OS). There’s no phone app: the watch
						reaches her server however it’s online, through Wi-Fi, your phone or LTE.
					</p>
				</details>
				<details>
					<summary>Why install with adb?</summary>
					<p>
						Bitty’s watch app is a signed APK on GitHub Releases, not a store listing, and a watch
						can’t open an APK by itself. adb puts it on from a computer on the same Wi-Fi; it’s a
						few minutes, once. A newer release installs over it the same way, signed with the same
						key, so its pairing and settings stay. Some watches refuse <code
							>adb install-multiple</code
						>
						over wireless debugging: the <a href={resolve('/docs/install')}>install guide</a> has the
						way around it.
					</p>
				</details>
				<details>
					<summary>Do I need a GPU?</summary>
					<p>
						No. Without the worker, the watch hears and speaks with its own speech recognition and
						voices, and what Listen all day records waits on your server until you add one. With an
						NVIDIA GPU (8 GB), she hears better, speaks with her own voice, and the day gets its
						transcript. The worker can run on another machine than her server.
					</p>
				</details>
				<details>
					<summary>Do I need a domain?</summary>
					<p>
						The watch talks only HTTPS, so her server needs an address with a certificate: a domain
						pointed at it, a domain on Cloudflare for a Cloudflare Tunnel, or a reverse proxy you
						already run. A plain <code>http://</code> address won’t pair.
					</p>
				</details>
				<details>
					<summary>Does anything leave my machines?</summary>
					<p>
						Messages to the watch go by Web Push through its push service (Google’s, or a
						UnifiedPush distributor such as ntfy), sealed for that watch with keys only it and her
						server hold: the push service sees when one goes and roughly how big, not what it says.
						What you ask your assistant goes where your assistant sends it. Without a worker, the
						watch’s own speech recognition hears you. Everything she keeps stays on your server.
					</p>
				</details>
				<details>
					<summary>Is she a person?</summary>
					<p>
						No. She’s an app, a server and the assistant you connect. What carries over from one day
						to the next is memory, notes, skills and the jobs you give her, kept on your machines.
					</p>
				</details>
				<details>
					<summary>What does it cost?</summary>
					<p>
						Bitty is free and open source, under the MIT license. You bring the watch and the
						machines; your assistant’s model costs what it costs.
					</p>
				</details>
				<details>
					<summary>Something isn’t working</summary>
					<p>
						Run <code>docker compose exec server bitty-server doctor</code> in <code>deploy/</code>:
						it says what’s set up and what to fix. The
						<a href={resolve('/docs/install')}>install guide</a> ends with what to check when
						something’s wrong. Still stuck?
						<a href="{REPO}/issues" rel="external noopener">Open an issue</a>.
					</p>
				</details>
			</div>
		</section>
	</div>

	<footer>
		<nav class="links" aria-label="Bitty">
			<a href={resolve('/docs')}>Docs</a>
			<a href={REPO} rel="external noopener">GitHub</a>
			<a href={RELEASES} rel="external noopener">Releases</a>
			<a href={repoFile('SECURITY.md')} rel="external noopener">Security</a>
			<a href={repoFile('LICENSE')} rel="external noopener">MIT License</a>
		</nav>
		<a class="credit" href="https://avilabs.net" target="_blank" rel="noopener">
			with
			<svg class="heart" viewBox="0 0 7 6" role="img" aria-label="love">
				{#each LIT as [x, y] (`${x},${y}`)}
					<rect x={x + 0.08} y={y + 0.08} width="0.84" height="0.84" rx="0.15" />
				{/each}
			</svg>
			by avilabs
		</a>
	</footer>
</main>

<style>
	main {
		display: flex;
		flex-direction: column;
		align-items: center;
	}

	/* her face, the prompt and what she is: the first screen */
	.hero {
		min-height: 100dvh;
		width: 100%;
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: 1.25rem;
		padding: 1.25rem;
	}

	/* her face and the prompt, in the middle of what's above the intro */
	.stage {
		/* as large as fits with the prompt and the intro on a laptop screen */
		width: min(100%, calc(100dvh - 23rem), 46rem);
		min-width: min(100%, 18rem);
		margin-top: auto;
	}

	.prompt {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		justify-content: center;
		gap: 0.15rem 0.35rem;
		font-family: var(--bitty-font-mono);
		font-size: 0.85rem;
		width: min(100%, 46rem);
	}

	.cmd {
		margin-right: 0.35rem;
		white-space: nowrap;
	}

	.caret {
		color: var(--color-accent);
	}

	label {
		position: relative;
		color: var(--color-faint);
		padding: 0.1rem 0.35rem;
		cursor: pointer;
		border-radius: 0.2rem;
	}

	label:hover {
		color: var(--color-cream);
	}

	label.playing {
		color: var(--color-accent);
	}

	label:has(:checked) {
		color: var(--color-dark);
		background: var(--color-accent);
	}

	label:has(:focus-visible) {
		outline: 1px solid var(--color-accent);
		outline-offset: 3px;
	}

	/* the label is the control; the radio itself stays for keyboards and screen readers */
	input {
		position: absolute;
		inset: 0;
		margin: 0;
		opacity: 0;
		cursor: pointer;
	}

	.intro {
		width: min(100%, 42rem);
		margin-bottom: auto;
		padding-top: 0.25rem;
		text-align: center;
	}

	h1 {
		margin: 0;
		font-size: clamp(1.6rem, 1.2rem + 1.6vw, 2.3rem);
	}

	.intro p {
		margin: 0.75rem auto 0;
		max-width: 36rem;
		line-height: 1.6;
		color: var(--color-faint);
	}

	.actions {
		display: flex;
		flex-wrap: wrap;
		gap: 0.6rem;
		margin-top: 1.25rem;
	}

	.intro .actions {
		justify-content: center;
	}

	.content {
		width: min(100%, var(--measure));
		padding: 0 1.25rem;
	}

	.content > :global(section) {
		padding-top: 6rem;
	}

	#start {
		scroll-margin-top: -4rem;
	}

	.more {
		margin: 1.5rem 0 0;
		color: var(--color-faint);
	}

	/* the agents */
	.agents {
		display: grid;
		gap: 1rem;
		margin-top: 2rem;
	}

	@media (min-width: 52rem) {
		.agents {
			grid-template-columns: repeat(3, 1fr);
		}
	}

	.group {
		padding: 1.1rem 1.2rem 1.25rem;
		border-radius: var(--radius);
		background: var(--card);
	}

	.group h3 {
		margin: 0;
		font-size: 0.95rem;
		color: var(--color-accent);
	}

	.group .names {
		margin: 0.4rem 0 0;
		font-size: 1.2rem;
		font-weight: 650;
		line-height: 1.35;
	}

	.group p:last-child {
		margin: 0.6rem 0 0;
		line-height: 1.55;
		color: var(--color-faint);
	}

	/* what's kept where */
	.kept {
		margin-top: 2rem;
		overflow-x: auto;
	}

	table {
		width: 100%;
		border-collapse: collapse;
		line-height: 1.5;
	}

	th,
	td {
		text-align: left;
		vertical-align: top;
		padding: 0.75rem 1rem 0.75rem 0;
		border-bottom: 1px solid var(--border);
	}

	thead th {
		font-size: 0.85rem;
		font-weight: 600;
		color: var(--color-faint);
	}

	tbody th {
		white-space: nowrap;
		font-weight: 650;
	}

	td {
		color: var(--color-faint);
	}

	.promises {
		margin: 2rem 0 0;
		padding-left: 1.2rem;
		display: grid;
		gap: 0.75rem;
		max-width: 44rem;
		line-height: 1.55;
		color: var(--color-faint);
	}

	.promises strong {
		color: var(--color-cream);
	}

	.promises li::marker {
		color: var(--color-accent);
	}

	/* what you need, lit or not */
	.needs {
		list-style: none;
		margin: 2rem 0 0;
		padding: 0;
		display: grid;
		gap: 1.25rem 2rem;
	}

	@media (min-width: 46rem) {
		.needs {
			grid-template-columns: 1fr 1fr;
		}
	}

	.needs li {
		display: flex;
		gap: 0.9rem;
	}

	.needs p {
		margin: 0.3rem 0 0;
		line-height: 1.55;
		color: var(--color-faint);
	}

	.led {
		flex: none;
		width: 0.7rem;
		height: 0.7rem;
		margin-top: 0.3rem;
		border-radius: 0.15rem;
		background: var(--bitty-led-off);
		box-shadow: inset 0 0 0 1px color-mix(in oklab, var(--bitty-violet-300) 25%, transparent);
	}

	.led.on {
		background: var(--bitty-led);
		box-shadow: 0 0 0.6rem var(--bitty-led);
	}

	/* the steps to install */
	.start {
		list-style: none;
		counter-reset: step;
		margin: 2rem 0 0;
		padding: 0;
		display: grid;
		/* a long command scrolls in its box rather than widening the page */
		grid-template-columns: minmax(0, 1fr);
		gap: 1.75rem;
		max-width: 46rem;
	}

	.start li {
		counter-increment: step;
		position: relative;
		padding-left: 3rem;
	}

	.start li::before {
		content: counter(step);
		position: absolute;
		left: 0;
		top: -0.1rem;
		width: 2rem;
		height: 2rem;
		display: grid;
		place-items: center;
		border-radius: 50%;
		font-family: var(--bitty-font-display);
		font-weight: 600;
		color: var(--color-dark);
		background: var(--color-accent);
	}

	.start h3 {
		margin: 0;
		font-size: 1.15rem;
	}

	.start p {
		margin: 0.5rem 0 0;
		line-height: 1.6;
		color: var(--color-faint);
	}

	pre {
		margin: 0.75rem 0 0;
		padding: 0.85rem 1rem;
		border-radius: var(--radius);
		background: color-mix(in oklab, var(--bitty-violet-800) 30%, var(--bitty-ink));
		overflow-x: auto;
		font-size: 0.85rem;
		line-height: 1.6;
	}

	code {
		font-size: 0.9em;
		color: var(--color-cream);
		overflow-wrap: anywhere;
	}

	pre code {
		overflow-wrap: normal;
	}

	#start .actions {
		margin-top: 2.25rem;
	}

	/* questions */
	.questions {
		margin-top: 2rem;
		max-width: 46rem;
		border-top: 1px solid var(--border);
	}

	details {
		border-bottom: 1px solid var(--border);
	}

	summary {
		padding: 1rem 0;
		font-weight: 650;
		font-size: 1.05rem;
		cursor: pointer;
	}

	summary::marker {
		color: var(--color-accent);
	}

	details p {
		margin: 0 0 1.1rem;
		line-height: 1.6;
		color: var(--color-faint);
	}

	footer {
		width: min(100%, var(--measure));
		margin-top: 6rem;
		padding: 2rem 1.25rem 1.25rem;
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		justify-content: space-between;
		gap: 1rem;
		font-size: 0.8rem;
		border-top: 1px solid var(--border);
	}

	.links {
		display: flex;
		flex-wrap: wrap;
		gap: 0.5rem 1.25rem;
	}

	.links a {
		color: var(--color-faint);
		text-decoration: none;
	}

	.links a:hover {
		color: var(--color-cream);
	}

	footer .credit {
		display: inline-flex;
		align-items: center;
		gap: 0.45em;
		color: var(--color-faint);
		text-decoration: none;
		transition: color 0.2s;
	}

	footer .credit:hover {
		color: var(--color-cream);
	}

	/* the pinks of Bitty's heart eyes */
	.heart {
		width: 1.05em;
		height: 0.9em;
		fill: var(--bitty-pink-400);
		filter: drop-shadow(0 0 0.2em var(--bitty-pink-600));
		animation: heartbeat 2s ease-in-out infinite;
	}

	@keyframes heartbeat {
		0%,
		30%,
		100% {
			transform: scale(1);
		}
		15% {
			transform: scale(1.2);
		}
	}

	@media (prefers-reduced-motion: reduce) {
		.heart {
			animation: none;
		}
	}
</style>
