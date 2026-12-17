import { toast } from 'svelte-sonner';
import { post, Unauthorized } from './api.svelte.js';

/** Runs a change and says how it went (`done`, or what it makes of the
 * change's answer); the login screen takes over when logged out. */
export async function act<T>(
	change: () => Promise<T>,
	done?: string | ((answer: T) => string)
): Promise<boolean> {
	try {
		const answer = await change();
		if (done) toast.success(typeof done === 'string' ? done : done(answer));
		return true;
	} catch (error) {
		if (!(error instanceof Unauthorized)) toast.error((error as Error).message);
		return false;
	}
}

/** Reads what a page shows: null once it's in, else why not, for the page to
 * say with a way to try again (Loading.svelte). With the page `shown`
 * already, a failure is a toast instead and the page stays as it was. */
export async function read(get: () => Promise<unknown>, shown = false): Promise<string | null> {
	try {
		await get();
		return null;
	} catch (error) {
		if (error instanceof Unauthorized) return null;
		const why = (error as Error).message;
		if (!shown) return why;
		toast.error(why);
		return null;
	}
}

/** Starts the night now rather than at its hour; whether it started. */
export const runNight = () => act(() => post('/v1/console/night/run'), 'The night is running');
