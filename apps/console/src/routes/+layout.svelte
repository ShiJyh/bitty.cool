<script lang="ts">
	import './layout.css';
	// her ink for the browser's own colours, which can't read CSS variables
	import brand from '../../../../design/brand/brand.json';
	import ActivityIcon from '@lucide/svelte/icons/activity';
	import AudioLinesIcon from '@lucide/svelte/icons/audio-lines';
	import CalendarDaysIcon from '@lucide/svelte/icons/calendar-days';
	import EarIcon from '@lucide/svelte/icons/ear';
	import LogOutIcon from '@lucide/svelte/icons/log-out';
	import SlidersHorizontalIcon from '@lucide/svelte/icons/sliders-horizontal';
	import ZapIcon from '@lucide/svelte/icons/zap';
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { resolve } from '$app/paths';
	import { Toaster } from '#lib/components/ui/sonner/index.js';
	import { Button } from '#lib/components/ui/button/index.js';
	import { Spinner } from '#lib/components/ui/spinner/index.js';
	import * as Sidebar from '#lib/components/ui/sidebar/index.js';
	import { IsMobile } from '#lib/hooks/is-mobile.svelte.js';
	import ClosesOnNavigate from '#lib/components/ClosesOnNavigate.svelte';
	import PhoneBar from '#lib/components/PhoneBar.svelte';
	import SidebarTop from '#lib/components/SidebarTop.svelte';
	import Login from '#lib/components/Login.svelte';
	import { Unauthorized, checkSession, inHermes, post, session } from '#lib/api.svelte.js';
	import { refresh, status } from '#lib/status.svelte.js';
	import type { LayoutProps } from './$types';

	let { children }: LayoutProps = $props();
	// as the sidebar was left (its cookie), else open; folded to begin with in
	// Hermes's dashboard, beside its own pages
	const remembered = document.cookie.match(/(?:^|; )sidebar_state=(true|false)/)?.[1];
	const sidebarOpen = remembered ? remembered === 'true' : !inHermes;
	// a page's name as a tooltip, shown on the folded rail; none in the drawer,
	// where a tooltip stays mounted and takes the first Escape
	const phone = new IsMobile();
	const tip = (label: string) => (phone.current ? undefined : label);
	let problem = $state('');
	// set when logging out didn't reach the server: the session may still be open
	let stillIn = $state(false);

	const pages = [
		{ href: resolve('/'), label: 'Now', icon: ActivityIcon, exact: true },
		{ href: resolve('/voices'), label: 'Voices', icon: AudioLinesIcon },
		{ href: resolve('/days'), label: 'Days', icon: CalendarDaysIcon },
		{ href: resolve('/listening'), label: 'Listening', icon: EarIcon },
		{ href: resolve('/commands'), label: 'Commands', icon: ZapIcon },
		{ href: resolve('/settings'), label: 'Settings', icon: SlidersHorizontalIcon }
	];
	const here = (link: (typeof pages)[number]) =>
		link.exact
			? page.url.pathname === link.href || page.url.pathname === `${link.href}/`
			: page.url.pathname.startsWith(link.href);
	// how many things wait on the user from each page, shown as a lit LED
	const waiting = (label: string) =>
		label === 'Voices' ? status.unnamed : label === 'Commands' ? status.proposals : 0;

	let checking = $state(false);
	async function check() {
		checking = true;
		problem = '';
		await checkSession().catch((error: Error) => (problem = error.message));
		checking = false;
	}

	onMount(() => {
		void check();
		// what waits is read again when the console comes back into view, not
		// on every page: each read lists every voice
		const back = () => {
			if (document.visibilityState === 'visible' && session.in) void refresh();
		};
		document.addEventListener('visibilitychange', back);
		return () => document.removeEventListener('visibilitychange', back);
	});
	// at login (Now reads it again each time it's shown)
	$effect(() => {
		if (session.in) void refresh();
	});

	async function logOut() {
		try {
			await post('/v1/console/logout');
		} catch (error) {
			// a 401 means there was no session left anyway
			if (!(error instanceof Unauthorized)) {
				stillIn = true;
				return;
			}
		}
		stillIn = false;
		session.in = false;
	}
</script>

<svelte:head>
	<meta name="theme-color" content={brand.colours.ink} />
</svelte:head>

<Toaster theme="dark" position="bottom-right" />

{#if problem}
	<main class="flex min-h-dvh flex-col items-center justify-center gap-4 p-4 text-center">
		<p class="max-w-md text-destructive">Bitty's server didn't answer: {problem}</p>
		<p class="max-w-md text-sm text-muted-foreground">
			If it goes on, see whether Bitty's server is running: its <code>/health</code> page says.
		</p>
		<Button disabled={checking} onclick={check}>Try again</Button>
	</main>
{:else if !session.checked}
	<main class="flex min-h-dvh items-center justify-center"><Spinner class="size-6" /></main>
{:else if stillIn}
	<main class="flex min-h-dvh flex-col items-center justify-center gap-4 p-4 text-center">
		<p class="max-w-sm">
			Logging out didn't reach Bitty's server, so this browser may still be logged in.
		</p>
		<Button onclick={logOut}>Try again</Button>
	</main>
{:else if !session.in}
	<Login />
{:else}
	<Sidebar.Provider open={sidebarOpen}>
		<ClosesOnNavigate />
		<!-- on a phone, a drawer: 85% of the screen, at most 20rem (over the sheet's own width) -->
		<Sidebar.Root collapsible="icon" class="data-[mobile=true]:w-[min(85vw,20rem)]!">
			<SidebarTop />
			<Sidebar.Content>
				<Sidebar.Group>
					<Sidebar.GroupLabel>Pages</Sidebar.GroupLabel>
					<nav aria-label="Console">
						<Sidebar.Menu>
							{#each pages as link (link.href)}
								<Sidebar.MenuItem>
									<Sidebar.MenuButton isActive={here(link)} tooltipContent={tip(link.label)}>
										{#snippet child({ props })}
											<a href={link.href} aria-current={here(link) ? 'page' : undefined} {...props}>
												<link.icon />
												<span>{link.label}</span>
											</a>
										{/snippet}
									</Sidebar.MenuButton>
									{#if waiting(link.label)}
										<Sidebar.MenuBadge
											class="waiting-count"
											aria-label="{waiting(link.label)} waiting for you"
										>
											<span class="led" data-lit="true"></span>{waiting(link.label)}
										</Sidebar.MenuBadge>
									{/if}
								</Sidebar.MenuItem>
							{/each}
						</Sidebar.Menu>
					</nav>
				</Sidebar.Group>
			</Sidebar.Content>
			<!-- in Hermes's dashboard, signing out is the dashboard's -->
			{#if !inHermes}
				<!-- its own full width would run past the sidebar's edge -->
				<Sidebar.Separator class="data-horizontal:w-auto" />
				<Sidebar.Footer>
					<Sidebar.GroupLabel>Account</Sidebar.GroupLabel>
					<Sidebar.Menu>
						<Sidebar.MenuItem>
							<Sidebar.MenuButton onclick={logOut} tooltipContent={tip('Log out')}>
								<LogOutIcon />
								<span>Log out</span>
							</Sidebar.MenuButton>
						</Sidebar.MenuItem>
					</Sidebar.Menu>
				</Sidebar.Footer>
			{/if}
		</Sidebar.Root>
		<Sidebar.Inset class="bg-transparent">
			<PhoneBar />
			<!-- Sidebar.Inset is the page's main -->
			<div class="content">
				{@render children()}
			</div>
		</Sidebar.Inset>
	</Sidebar.Provider>
{/if}

<style>
	/* behind the drawer, the page dimmed with her ink, so the drawer stands out */
	:global([data-slot='sheet-overlay']) {
		background-color: color-mix(in oklab, var(--bitty-ink) 60%, transparent) !important;
	}
	/* in the drawer, the page you're on: a violet bar at its left edge */
	:global([data-mobile='true'] [aria-current='page']) {
		position: relative;
	}
	:global([data-mobile='true'] [aria-current='page']::before) {
		content: '';
		position: absolute;
		inset: 0.25rem auto 0.25rem 0;
		width: 3px;
		border-radius: 0 2px 2px 0;
		background: var(--bitty-violet-300);
	}
	:global(.waiting-count) {
		gap: 0.375rem;
		color: var(--bitty-led) !important;
	}
	.content {
		width: 100%;
		max-width: 76rem;
		padding: 2.5rem 2.5rem 5rem;
	}
	@media (width < 48rem) {
		.content {
			padding: 1.5rem 1rem 4rem;
		}
	}
</style>
