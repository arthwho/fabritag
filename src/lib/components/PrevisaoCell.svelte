<script lang="ts">
	import { Badge } from '$lib/uicomponents.js';
	import { STATUS_REPOSICAO, formatUnidades } from '$lib/previsao.js';

	interface Previsao {
		demanda_prevista: number;
		status: keyof typeof STATUS_REPOSICAO;
		pedido_sugerido: number;
	}

	interface Props {
		/** Previsão anexada pela API; null quando o produto não tem previsão. */
		previsao: Previsao | null | undefined;
	}

	let { previsao }: Props = $props();
	let status = $derived(previsao ? STATUS_REPOSICAO[previsao.status] : null);
</script>

{#if previsao && status}
	<div class="flex items-center gap-2 whitespace-nowrap">
		<span>{formatUnidades(previsao.demanda_prevista)} un.</span>
		<Badge color={status.color}>{status.label}</Badge>
	</div>
{:else}
	<span class="text-gray-400">—</span>
{/if}
