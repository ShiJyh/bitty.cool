import { MediaQuery } from 'svelte/reactivity';

// In rem, as the sidebar's CSS (Tailwind's md:) hides the desktop sidebar
// below 48rem: in pixels the two disagree when the browser's text isn't
// 16px, and between them neither the sheet nor the sidebar would show.
export class IsMobile extends MediaQuery {
	constructor() {
		super('width < 48rem');
	}
}
