<script lang="ts">
	// A phone's top bar, as GitHub's mobile site: the button that opens the
	// pages as a drawer, then her face (home) and her name. Not on a wider
	// screen, where the sidebar shows.
	import MenuIcon from '@lucide/svelte/icons/menu';
	import { asset, resolve } from '$app/paths';
	import { Button } from '#lib/components/ui/button/index.js';
	import * as Sidebar from '#lib/components/ui/sidebar/index.js';

	const sidebar = Sidebar.useSidebar();
</script>

<header class="phone-bar">
	<Button
		variant="outline"
		size="icon"
		aria-label="Open menu"
		aria-expanded={sidebar.openMobile}
		onclick={(event) => {
			// a tap doesn't focus a button everywhere (Safari): the drawer gives
			// focus back to what had it, so make that this
			event.currentTarget.focus({ preventScroll: true });
			sidebar.setOpenMobile(true);
		}}
	>
		<MenuIcon />
	</Button>
	<a href={resolve('/')} class="phone-home" aria-label="Bitty, now">
		<img src={asset('favicon.svg')} alt="" width="28" height="28" />
		<span class="bitty-display">Bitty</span>
	</a>
</header>

<style>
	.phone-bar {
		position: sticky;
		top: 0;
		z-index: 20;
		display: flex;
		align-items: center;
		gap: 0.75rem;
		height: 3.5rem;
		padding: 0 1rem;
		background: color-mix(in oklab, var(--bitty-ink) 85%, transparent);
		backdrop-filter: blur(10px);
		border-bottom: 1px solid var(--border);
	}
	.phone-home {
		display: flex;
		align-items: center;
		gap: 0.5rem;
		font-size: 1.375rem;
		color: var(--bitty-violet-100);
	}
	.phone-home img {
		border-radius: 0.375rem;
	}
	@media (width >= 48rem) {
		.phone-bar {
			display: none;
		}
	}
</style>
