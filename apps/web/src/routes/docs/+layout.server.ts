import { listDocs } from '$lib/server/docs';

export function load() {
	return { docs: listDocs() };
}
