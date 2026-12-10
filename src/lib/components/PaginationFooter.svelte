<script lang="ts">
	import { Button } from '$lib/uicomponents.js';

	interface Props {
		/** Página atual, começando em 1. */
		pagina: number;
		itensPorPagina: number;
		/** Quantidade de itens exibidos na página atual. */
		itensNaPagina: number;
		/** Total de itens que atendem ao filtro. */
		total: number;
		/** Nome dos itens no plural, como "lotes". */
		rotulo: string;
		onPageChange: (pagina: number) => void;
	}

	let { pagina, itensPorPagina, itensNaPagina, total, rotulo, onPageChange }: Props = $props();

	let primeiro = $derived(itensNaPagina ? (pagina - 1) * itensPorPagina + 1 : 0);
	let ultimo = $derived((pagina - 1) * itensPorPagina + itensNaPagina);
	const formatar = (valor: number) => valor.toLocaleString('pt-BR');
</script>

<div class="mt-4 flex items-center justify-between text-sm text-gray-600">
	<span>Mostrando {formatar(primeiro)}–{formatar(ultimo)} de {formatar(total)} {rotulo}</span>
	<div class="flex gap-2">
		<Button
			size="sm"
			outline
			color="dark"
			disabled={pagina <= 1}
			onclick={() => onPageChange(pagina - 1)}
		>
			Anterior
		</Button>
		<Button
			size="sm"
			outline
			color="dark"
			disabled={ultimo >= total}
			onclick={() => onPageChange(pagina + 1)}
		>
			Próxima
		</Button>
	</div>
</div>
