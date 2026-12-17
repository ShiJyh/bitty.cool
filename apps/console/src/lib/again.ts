import { toast } from 'svelte-sonner';
import { act, runNight } from './act.js';
import { post } from './api.svelte.js';
import { plural } from './format.js';

/**
 * Has the night transcribe again the recordings kept of `days` (all of
 * them, when null), and offers to run it now; whether it was asked. A day's
 * lines stay until the new ones are in.
 */
export async function transcribeAgain(days: string[] | null): Promise<boolean> {
	let queued = 0;
	const asked = await act(async () => {
		const body = days ? { days } : { all: true };
		queued = (await post<{ queued: number }>('/v1/console/days/again', body)).queued;
	});
	if (!asked) return false;
	if (queued === 0) {
		toast('No recordings are kept for that, so there’s nothing to transcribe again.');
		return true;
	}
	toast.success(`${plural(queued, 'recording', 'recordings')} will be transcribed again tonight.`, {
		action: {
			label: 'Run it now',
			onClick: () => void runNight()
		}
	});
	return true;
}
