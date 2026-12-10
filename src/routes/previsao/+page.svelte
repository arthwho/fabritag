<script lang="ts">
	import { untrack } from 'svelte';
	import { goto } from '$app/navigation';
	import {
		Alert,
		Badge,
		Button,
		ButtonGroup,
		TableSearch,
		TableHead,
		TableHeadCell,
		TableBody,
		TableBodyRow,
		TableBodyCell
	} from '$lib/uicomponents.js';
	import { colunasRedimensionaveis } from '$lib/tabelaRedimensionavel.js';
	import InfoCard from '$lib/components/InfoCard.svelte';
	import PaginationFooter from '$lib/components/PaginationFooter.svelte';
	import {
		STATUS_REPOSICAO,
		formatUnidades,
		formatPercentual,
		formatSemanaPrevista
	} from '$lib/previsao.js';

	let { data } = $props();

	const NOMES_MODELO: Record<string, string> = {
		random_forest_calibrated: 'Random Forest calibrado',
		moving_average_4: 'Média móvel de 4 semanas'
	};
	const FILTROS_STATUS = [
		{ value: '', label: 'Todos' },
		{ value: 'REPOR', label: 'Repor' },
		{ value: 'OK', label: 'Em dia' },
		{ value: 'INATIVO', label: 'Inativos' }
	];
	const BUSCA_DEBOUNCE_MS = 300;

	type PrevisaoItem = {
		produto_id: string;
		produto: string;
		demanda_prevista: number;
		saldo: number;
		estoque_seguranca: number;
		ponto_reposicao: number;
		nivel_alvo: number;
		pedido_sugerido: number;
		status: keyof typeof STATUS_REPOSICAO;
	};

	let itens = $derived(data.itens as PrevisaoItem[]);
	let resumo = $derived(data.resumo);
	let execucao = $derived(resumo?.execucao ?? null);
	let busca = $state(untrack(() => data.busca));

	/** Atualiza a URL com os filtros; o load do servidor busca a nova página. */
	function goToFiltros(changes: { pagina?: number; busca?: string; status?: string }) {
		const filtros = { pagina: data.pagina, busca: data.busca, status: data.status, ...changes };
		const params = new URLSearchParams();
		if (filtros.pagina > 1) params.set('pagina', String(filtros.pagina));
		if (filtros.busca) params.set('busca', filtros.busca);
		if (filtros.status) params.set('status', filtros.status);
		const search = params.toString();
		goto(search ? `?${search}` : '?', { keepFocus: true, noScroll: true, replaceState: true });
	}

	$effect(() => {
		const digitado = busca.trim();
		if (digitado === untrack(() => data.busca)) return;
		const timer = setTimeout(() => goToFiltros({ busca: digitado, pagina: 1 }), BUSCA_DEBOUNCE_MS);
		return () => clearTimeout(timer);
	});

	const formatGeradoEm = (iso: string) =>
		new Date(iso).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' });
</script>

<div class="flex w-full flex-col p-8">
	{#if data.error}
		<Alert color="red" class="mt-6">{data.error}</Alert>
	{:else if !execucao}
		<Alert class="mt-6">
			Nenhuma previsão importada. Execute <code>docs/ml/05_importar_previsao.py</code> para gerar a primeira.
		</Alert>
	{:else}
		<div class="flex flex-wrap items-center gap-x-6 gap-y-2 text-sm text-gray-600">
			<span>
				Semana prevista: <strong class="text-gray-900">{formatSemanaPrevista(execucao)}</strong>
			</span>
			<span>Modelo: {NOMES_MODELO[execucao.modelo] ?? execucao.modelo}</span>
			<span>Gerada em {formatGeradoEm(execucao.gerado_em)}</span>
			<span>
				Erro no teste (WAPE): {formatPercentual(execucao.metricas?.teste_wape_pct)} · Viés:
				{formatPercentual(execucao.metricas?.teste_vies_pct)}
			</span>
			<span>Nível de serviço: {formatPercentual(execucao.nivel_servico * 100)}</span>
		</div>

		<div
			class="mt-[var(--size-6)] mb-[var(--size-6)] grid grid-cols-1 gap-[var(--size-3)] md:grid-cols-4"
		>
			<InfoCard
				title="Abaixo do ponto de reposição"
				description={`Nº de produtos de ${formatUnidades(resumo.total_produtos)} com previsão`}
				value={formatUnidades(resumo.produtos_repor)}
			/>
			<InfoCard
				title="Reposição sugerida"
				description="Unidades para levar os produtos ao nível-alvo"
				value={`${formatUnidades(resumo.unidades_sugeridas)} un.`}
			/>
			<InfoCard
				title="Demanda prevista"
				description="Unidades previstas para a semana"
				value={`${formatUnidades(resumo.unidades_previstas)} un.`}
			/>
			<InfoCard
				title="Produtos inativos"
				description="Sem saída há 13 semanas ou mais; ficam fora da reposição"
				value={formatUnidades(resumo.produtos_inativos)}
			/>
		</div>

		<Alert color="yellow" class="mb-[var(--size-6)]">
			O saldo usado no status vem dos lotes ativos no banco. Com a base histórica adaptada (Online
			Retail II), as reposições são sintéticas e o saldo reflete só as devoluções, por isso a
			maioria dos produtos aparece como "Repor". Com leituras RFID reais, o mesmo cálculo passa a
			usar o estoque físico.
		</Alert>

		<TableSearch
			{@attach colunasRedimensionaveis()}
			placeholder="Buscar produto..."
			hoverable={true}
			bind:inputValue={busca}
			divClass="overflow-x-auto rounded-xl bg-white dark:bg-gray-800 shadow-none border border-gray-300 dark:border-gray-300"
			innerDivClass="flex flex-col md:flex-row items-center justify-between p-4 gap-4"
			searchClass="w-full md:w-1/2"
		>
			{#snippet header()}
				<ButtonGroup>
					{#each FILTROS_STATUS as filtro (filtro.value)}
						<Button
							size="sm"
							color={data.status === filtro.value ? 'dark' : 'light'}
							onclick={() => goToFiltros({ status: filtro.value, pagina: 1 })}
						>
							{filtro.label}
						</Button>
					{/each}
				</ButtonGroup>
			{/snippet}
			<TableHead>
				<TableHeadCell>Produto</TableHeadCell>
				<TableHeadCell class="text-right">Previsão (semana)</TableHeadCell>
				<TableHeadCell class="text-right">Saldo atual</TableHeadCell>
				<TableHeadCell class="text-right">Estoque de segurança</TableHeadCell>
				<TableHeadCell class="text-right">Ponto de reposição</TableHeadCell>
				<TableHeadCell class="text-right">Nível-alvo</TableHeadCell>
				<TableHeadCell class="text-right">Pedido sugerido</TableHeadCell>
				<TableHeadCell>Status</TableHeadCell>
			</TableHead>
			<TableBody>
				{#each itens as item (item.produto_id)}
					<TableBodyRow>
						<TableBodyCell>{item.produto}</TableBodyCell>
						<TableBodyCell class="text-right">{formatUnidades(item.demanda_prevista)}</TableBodyCell
						>
						<TableBodyCell class="text-right">{formatUnidades(item.saldo)}</TableBodyCell>
						<TableBodyCell class="text-right"
							>{formatUnidades(item.estoque_seguranca)}</TableBodyCell
						>
						<TableBodyCell class="text-right">{formatUnidades(item.ponto_reposicao)}</TableBodyCell>
						<TableBodyCell class="text-right">{formatUnidades(item.nivel_alvo)}</TableBodyCell>
						<TableBodyCell class="text-right font-semibold">
							{item.pedido_sugerido > 0 ? formatUnidades(item.pedido_sugerido) : '—'}
						</TableBodyCell>
						<TableBodyCell>
							<Badge color={STATUS_REPOSICAO[item.status].color}>
								{STATUS_REPOSICAO[item.status].label}
							</Badge>
						</TableBodyCell>
					</TableBodyRow>
				{:else}
					<TableBodyRow>
						<TableBodyCell colspan={8} class="py-4 text-center text-gray-500">
							Nenhum produto encontrado.
						</TableBodyCell>
					</TableBodyRow>
				{/each}
			</TableBody>
		</TableSearch>
		<PaginationFooter
			pagina={data.pagina}
			itensPorPagina={data.itensPorPagina}
			itensNaPagina={itens.length}
			total={data.total}
			rotulo="produtos"
			onPageChange={(pagina) => goToFiltros({ pagina })}
		/>
	{/if}
</div>
