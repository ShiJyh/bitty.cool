<script lang="ts">
	// On a phone the pages are a sheet over the page: it closes once one is
	// picked. Inside the sidebar's provider, where its state is.
	import { afterNavigate } from '$app/navigation';
	import { useSidebar } from '#lib/components/ui/sidebar/index.js';

	const sidebar = useSidebar();
	afterNavigate(() => sidebar.setOpenMobile(false));
</script>
