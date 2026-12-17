<script lang="ts">
	// The sidebar's top row, as GitLab's: her face and name (home), and at its
	// right end the button that folds the sidebar to icons. Folded, her face is
	// the button that opens it again, and shows so on hover or focus. In the
	// drawer on a phone, its right end closes the drawer.
	import PanelLeftCloseIcon from '@lucide/svelte/icons/panel-left-close';
	import PanelLeftOpenIcon from '@lucide/svelte/icons/panel-left-open';
	import XIcon from '@lucide/svelte/icons/x';
	import { resolve } from '$app/paths';
	import { Button } from '#lib/components/ui/button/index.js';
	import * as Sidebar from '#lib/components/ui/sidebar/index.js';
	import * as Tooltip from '#lib/components/ui/tooltip/index.js';
	import LedFace from '#lib/components/LedFace.svelte';
	import { mood, status } from '#lib/status.svelte.js';

	const sidebar = Sidebar.useSidebar();
	// the shortcut the sidebar answers (Ctrl or ⌘ and B), as this computer writes it
	const shortcut = /Mac|iPhone|iPad/.test(navigator.userAgent) ? '⌘B' : 'Ctrl B';
	const face = $derived(status.loaded ? mood() : 'idle');

	// the toggle a keyboard was on is replaced by the other one: focus follows
	// it, shown as keyboard focus (Firefox wouldn't carry that over). Not after
	// a click: focus would open the new one's tooltip under no pointer.
	let top = $state<HTMLElement | null>(null);
	let keyboardOnToggle = false;
	$effect.pre(() => {
		void sidebar.state;
		const had = document.activeElement?.closest('[data-toggle]');
		keyboardOnToggle = !!had?.matches(':focus-visible');
	});
	$effect(() => {
		void sidebar.state;
		if (keyboardOnToggle) {
			top
				?.querySelector<HTMLElement>('[data-toggle]')
				?.focus({ focusVisible: true } as FocusOptions);
		}
	});
</script>

{#snippet hint(label: string)}
	{label} <kbd class="ms-1 font-mono opacity-70">{shortcut}</kbd>
{/snippet}

<Sidebar.Header class="sidebar-top" bind:ref={top}>
	{#if sidebar.state === 'collapsed' && !sidebar.isMobile}
		<Tooltip.Root>
			<Tooltip.Trigger>
				{#snippet child({ props })}
					<button
						{...props}
						type="button"
						class="unfold"
						data-toggle
						aria-label="Expand sidebar"
						onclick={() => sidebar.setOpen(true)}
					>
						<span class="unfold-face"><LedFace mood={face} label="" /></span>
						<PanelLeftOpenIcon class="unfold-icon" aria-hidden="true" />
					</button>
				{/snippet}
			</Tooltip.Trigger>
			<Tooltip.Content side="right">{@render hint('Expand sidebar')}</Tooltip.Content>
		</Tooltip.Root>
	{:else}
		<div class="flex items-center justify-between gap-2">
			<a href={resolve('/')} class="brand-link" aria-label="Bitty, now">
				<span class="brand-face"><LedFace mood={face} label="Bitty's face" /></span>
				<span class="brand-name bitty-display">Bitty</span>
			</a>
			{#if sidebar.isMobile}
				<Button
					variant="ghost"
					size="icon"
					aria-label="Close menu"
					onclick={() => sidebar.setOpenMobile(false)}
				>
					<XIcon />
				</Button>
			{:else}
				<Tooltip.Root>
					<Tooltip.Trigger>
						{#snippet child({ props })}
							<Button
								{...props}
								variant="ghost"
								size="icon"
								class="text-muted-foreground"
								data-toggle
								aria-label="Collapse sidebar"
								onclick={() => sidebar.setOpen(false)}
							>
								<PanelLeftCloseIcon />
							</Button>
						{/snippet}
					</Tooltip.Trigger>
					<Tooltip.Content side="right">{@render hint('Collapse sidebar')}</Tooltip.Content>
				</Tooltip.Root>
			{/if}
		</div>
	{/if}
</Sidebar.Header>

<style>
	:global(.sidebar-top) {
		padding: 1rem 0.75rem 0.75rem;
	}
	.brand-link {
		display: flex;
		min-width: 0;
		align-items: center;
		gap: 0.75rem;
	}
	.brand-face {
		display: block;
		flex: none;
		width: 2.5rem;
	}
	.brand-name {
		font-size: 1.75rem;
		line-height: 1;
		color: var(--bitty-violet-100);
	}
	/* folded to icons: her face, the button that opens the sidebar again */
	:global([data-collapsible='icon']) :global(.sidebar-top) {
		padding: 0.75rem 0.5rem;
	}
	.unfold {
		position: relative;
		display: grid;
		place-items: center;
		width: 2rem;
		height: 2rem;
		border-radius: calc(var(--radius) * 0.8);
		color: var(--sidebar-foreground);
	}
	/* her face and the icon in the same place, one showing at a time */
	.unfold > :global(*) {
		grid-area: 1 / 1;
	}
	.unfold-face {
		display: block;
		width: 2rem;
	}
	.unfold :global(.unfold-icon) {
		width: 1.125rem;
		height: 1.125rem;
		opacity: 0;
	}
	.unfold:hover,
	.unfold:focus-visible {
		background: var(--sidebar-accent);
	}
	.unfold:focus-visible {
		outline: 2px solid var(--ring);
		outline-offset: 1px;
	}
	.unfold:hover .unfold-face,
	.unfold:focus-visible .unfold-face {
		opacity: 0;
	}
	.unfold:hover :global(.unfold-icon),
	.unfold:focus-visible :global(.unfold-icon) {
		opacity: 1;
	}
</style>
