// Plays Bitty's face from the frames packages/face exports to static/face: the
// moods as they are, and the clock put together from its parts, the face plus
// the light of each digit of the time. The clock's rules mirror
// packages/face/src/bitty_face/clock.py; its test checks the parts add up.
// Given a gaze, what's drawn on the glass moves to look that way (the site's
// face follows the pointer); without one, frames are as exported.

export type Mood =
	| 'idle'
	| 'happy'
	| 'sleepy'
	| 'surprised'
	| 'love'
	| 'listening'
	| 'thinking'
	| 'speaking'
	| 'asking'
	| 'offline'
	| 'clock';
export const MOODS: Mood[] = [
	'idle',
	'happy',
	'sleepy',
	'surprised',
	'love',
	'listening',
	'thinking',
	'speaking',
	'asking',
	'offline',
	'clock'
];

type Loop = { sheet: string; frames: number };

/** Where the eyes look, in pixels of the face: right (x) and down (y). */
export type Gaze = { x: number; y: number };
type Manifest = {
	size: number;
	columns: number;
	frameMs: number;
	moods: Record<Exclude<Mood, 'clock'>, Loop>;
	clock: Loop & {
		eyesShut: number;
		digitsOpen: number;
		digitsShut: number;
		digitsMs: number;
		colonMs: number;
		night: { from: number; until: number; brightness: number };
		faces: Record<'idle' | 'sleepy' | 'surprised', { start: number }>;
		digits: number;
		colon: number;
	};
	/** the glass alone, and the rows where the brows end and the eyes begin;
	 * only in a square export */
	look?: { glass: string; browsEnd: number; eyesStart: number };
};

const SLOTS = 4;

export class Face {
	readonly size: number;
	private sheets = new Map<string, ImageData>();
	private loading = new Map<string, Promise<void>>();

	private constructor(
		private manifest: Manifest,
		private base: string
	) {
		this.size = manifest.size;
	}

	static async load(base = '/face'): Promise<Face> {
		const response = await fetch(`${base}/face.json`);
		if (!response.ok) throw new Error(`${response.status} for ${response.url}`);
		return new Face(await response.json(), base);
	}

	private loop(mood: Mood): Loop {
		return mood === 'clock' ? this.manifest.clock : this.manifest.moods[mood];
	}

	/** Loads a mood's frames, once at a time; `frame` draws nothing for it
	 * until then. A failed load can be tried again. */
	prepare(mood: Mood): Promise<void> {
		return this.need(this.loop(mood).sheet);
	}

	/** Loads the glass a gaze moves the face over; until then, and in an
	 * export without it, `frame` looks straight ahead. */
	prepareLook(): Promise<void> {
		const look = this.manifest.look;
		return look ? this.need(look.glass) : Promise.resolve();
	}

	private need(sheet: string): Promise<void> {
		if (this.sheets.has(sheet)) return Promise.resolve();
		let pending = this.loading.get(sheet);
		if (!pending) {
			pending = this.decode(sheet).finally(() => this.loading.delete(sheet));
			this.loading.set(sheet, pending);
		}
		return pending;
	}

	private async decode(sheet: string): Promise<void> {
		const image = new Image();
		image.src = `${this.base}/${sheet}`;
		await image.decode();
		const canvas = document.createElement('canvas');
		canvas.width = image.width;
		canvas.height = image.height;
		const ctx = canvas.getContext('2d', { willReadFrequently: true })!;
		ctx.drawImage(image, 0, 0);
		this.sheets.set(sheet, ctx.getImageData(0, 0, image.width, image.height));
	}

	loopMs(mood: Mood): number {
		const { frameMs, clock } = this.manifest;
		return this.loop(mood).frames * frameMs + (mood === 'clock' ? clock.digitsMs : 0);
	}

	/** The face `ms` into a loop of `mood` begun at `at`, as RGBA pixels, or
	 * null while its frames load; looking toward `gaze`, if given. */
	frame(mood: Mood, ms: number, at: Date, gaze?: Gaze): Uint8ClampedArray | null {
		const out = this.drawn(mood, ms, at);
		if (out && gaze && (gaze.x || gaze.y)) this.look(out, gaze);
		return out;
	}

	private drawn(mood: Mood, ms: number, at: Date): Uint8ClampedArray | null {
		const sheet = this.sheets.get(this.loop(mood).sheet);
		if (!sheet) return null;
		const out = new Uint8ClampedArray(this.size * this.size * 4);
		if (mood !== 'clock') {
			const frames = this.loop(mood).frames;
			this.add(out, sheet, Math.floor(ms / this.manifest.frameMs) % frames);
			return out;
		}

		const { frameMs } = this.manifest;
		const clock = this.manifest.clock;
		const hours = at.getHours();
		const night = hours >= clock.night.from || hours < clock.night.until;
		const face = clock.faces[night ? 'sleepy' : at.getMinutes() === 0 ? 'surprised' : 'idle'];
		const holdFrom = (clock.digitsOpen + 1) * frameMs;

		// the face, then the time held still while the colon blinks, then the face
		let index: number;
		let colon = true;
		if (ms < holdFrom) index = Math.floor(ms / frameMs);
		else if (ms < holdFrom + clock.digitsMs) {
			index = clock.digitsOpen;
			colon = Math.floor((ms - holdFrom) / clock.colonMs) % 2 === 0;
		} else index = Math.min(clock.frames - 1, Math.floor((ms - clock.digitsMs) / frameMs));
		this.add(out, sheet, face.start + index);

		if (index >= clock.eyesShut && index <= clock.digitsShut) {
			const brightness = night ? clock.night.brightness : 1;
			const time =
				String(hours % 12 || 12).padStart(2, '0') + String(at.getMinutes()).padStart(2, '0');
			const step = index - clock.eyesShut;
			[...time].forEach((digit, slot) => {
				const tile = clock.digits + (step * SLOTS + slot) * 10 + Number(digit);
				this.add(out, sheet, tile, brightness);
			});
			if (colon) this.add(out, sheet, clock.colon + step, brightness);
		}
		return out;
	}

	/** Moves what's drawn on the glass in `out` toward `gaze`: the eyes and
	 * their glow all the way, the brows half as far (the face's own look
	 * moves them so), easing between. A part of a pixel lights the pixels it
	 * falls on in part, as an LED panel shows a move smoothly. */
	private look(out: Uint8ClampedArray, gaze: Gaze) {
		const look = this.manifest.look;
		const glass = look && this.sheets.get(look.glass);
		if (!look || !glass) return;
		const n = this.size;
		const drawn = new Float32Array(n * n * 3);
		for (let i = 0; i < n * n; i++) {
			for (let c = 0; c < 3; c++) drawn[i * 3 + c] = out[i * 4 + c] - glass.data[i * 4 + c];
		}
		const at = (x: number, y: number, c: number) =>
			x < 0 || y < 0 || x >= n || y >= n ? 0 : drawn[(y * n + x) * 3 + c];
		const span = look.eyesStart - look.browsEnd;
		for (let y = 0; y < n; y++) {
			const share = 0.5 + 0.5 * Math.min(1, Math.max(0, (y + 0.5 - look.browsEnd) / span));
			const fy = y - gaze.y * share;
			const y0 = Math.floor(fy);
			const ty = fy - y0;
			for (let x = 0; x < n; x++) {
				const fx = x - gaze.x * share;
				const x0 = Math.floor(fx);
				const tx = fx - x0;
				const to = (y * n + x) * 4;
				for (let c = 0; c < 3; c++) {
					const moved =
						(at(x0, y0, c) * (1 - tx) + at(x0 + 1, y0, c) * tx) * (1 - ty) +
						(at(x0, y0 + 1, c) * (1 - tx) + at(x0 + 1, y0 + 1, c) * tx) * ty;
					out[to + c] = glass.data[to + c] + moved;
				}
			}
		}
	}

	/** Adds a tile's light to `out`, times `brightness`. */
	private add(out: Uint8ClampedArray, sheet: ImageData, tile: number, brightness = 1) {
		const { size, columns } = this.manifest;
		const left = (tile % columns) * size;
		const top = Math.floor(tile / columns) * size;
		for (let y = 0; y < size; y++) {
			for (let x = 0; x < size; x++) {
				const from = ((top + y) * sheet.width + left + x) * 4;
				const to = (y * size + x) * 4;
				for (let c = 0; c < 3; c++) out[to + c] += Math.round(sheet.data[from + c] * brightness);
				out[to + 3] = 255;
			}
		}
	}
}
