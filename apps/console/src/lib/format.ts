import type { BatteryPoint } from './api.svelte.js';

export function heard(seconds: number): string {
	if (seconds < 60) return `${Math.round(seconds)} s`;
	const hours = Math.floor(seconds / 3600);
	const minutes = Math.round((seconds % 3600) / 60);
	return hours ? `${hours} h ${minutes} min` : `${minutes} min`;
}

export function when(iso: string | null): string {
	if (!iso) return 'never';
	return new Date(iso).toLocaleString(undefined, {
		day: 'numeric',
		month: 'short',
		hour: '2-digit',
		minute: '2-digit'
	});
}

/** A day as said in a list: today, yesterday, a weekday this past week,
 * else its date. */
export function lately(iso: string | null): string {
	if (!iso) return 'never';
	const then = new Date(iso);
	const days = Math.round(
		(new Date().setHours(0, 0, 0, 0) - new Date(then).setHours(0, 0, 0, 0)) / 86_400_000
	);
	if (days === 0) return 'today';
	if (days === 1) return 'yesterday';
	if (days < 7) return then.toLocaleDateString(undefined, { weekday: 'long' });
	return then.toLocaleDateString(undefined, { day: 'numeric', month: 'short' });
}

/** How long ago `seconds` (epoch seconds) was, roughly. */
export function ago(seconds: number | null): string {
	if (!seconds) return 'never';
	const minutes = Math.round((Date.now() / 1000 - seconds) / 60);
	if (minutes < 1) return 'just now';
	if (minutes < 60) return `${minutes} min ago`;
	const hours = Math.round(minutes / 60);
	return hours < 48 ? `${hours} h ago` : `${Math.round(hours / 24)} days ago`;
}

export const time = (iso: string) =>
	new Date(iso).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' });

export const dayName = (day: string, year = false) =>
	new Date(`${day}T12:00`).toLocaleDateString(undefined, {
		weekday: 'long',
		day: 'numeric',
		month: 'long',
		year: year ? 'numeric' : undefined
	});

/** Battery used per hour over the longest stretch off the charger (an hour at least). */
export function drain(points: BatteryPoint[]): string {
	let best: { hours: number; used: number } | null = null;
	let start: BatteryPoint | null = null;
	for (const point of points) {
		if (point.charging) {
			start = null;
			continue;
		}
		start ??= point;
		const hours = (Date.parse(point.at) - Date.parse(start.at)) / 3.6e6;
		if (hours >= 1 && (!best || hours > best.hours))
			best = { hours, used: start.percent - point.percent };
	}
	return best ? `${(best.used / best.hours).toFixed(1)}% / h` : '–';
}

/** `n` and the word for that many: "1 voice", "2 voices". */
export const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;
