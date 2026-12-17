// The watch's own face, the round export packages/face writes for it
// (apps/watch/app/src/main/assets/face), served under /watch-face at build so
// the site shows the frames the watch plays without keeping a copy of them.
import { error } from '@sveltejs/kit';
import { readdir, readFile } from 'node:fs/promises';
import path from 'node:path';
import type { EntryGenerator, RequestHandler } from './$types';

export const prerender = true;

// from apps/web, where the build runs
const DIR = path.resolve('../watch/app/src/main/assets/face');
const TYPES: Record<string, string> = { json: 'application/json', png: 'image/png' };

export const entries: EntryGenerator = async () =>
	(await readdir(DIR))
		.filter((file) => /^[\w-]+\.(json|png)$/.test(file))
		.map((file) => ({ file }));

export const GET: RequestHandler = async ({ params }) => {
	const kind = params.file.match(/^[\w-]+\.(json|png)$/)?.[1];
	if (!kind) error(404, 'Not part of the face');
	const bytes = await readFile(path.join(DIR, params.file)).catch(() => null);
	if (!bytes) error(404, 'Not part of the face');
	return new Response(new Uint8Array(bytes), { headers: { 'Content-Type': TYPES[kind] } });
};
