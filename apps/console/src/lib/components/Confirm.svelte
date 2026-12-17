<script lang="ts">
	import * as AlertDialog from '#lib/components/ui/alert-dialog/index.js';
	import { buttonVariants, type ButtonVariant } from '#lib/components/ui/button/index.js';

	let {
		label,
		title,
		description,
		confirm,
		onconfirm,
		variant = 'outline',
		size = 'sm',
		disabled = false
	}: {
		label: string;
		title: string;
		description: string;
		confirm: string;
		onconfirm: () => void;
		variant?: ButtonVariant;
		size?: 'sm' | 'default';
		disabled?: boolean;
	} = $props();
</script>

<AlertDialog.Root>
	<AlertDialog.Trigger class={buttonVariants({ variant, size })} {disabled}>
		{label}
	</AlertDialog.Trigger>
	<AlertDialog.Content>
		<AlertDialog.Header>
			<AlertDialog.Title>{title}</AlertDialog.Title>
			<AlertDialog.Description>{description}</AlertDialog.Description>
		</AlertDialog.Header>
		<AlertDialog.Footer>
			<AlertDialog.Cancel>Keep</AlertDialog.Cancel>
			<AlertDialog.Action variant="destructive" onclick={onconfirm}>{confirm}</AlertDialog.Action>
		</AlertDialog.Footer>
	</AlertDialog.Content>
</AlertDialog.Root>
