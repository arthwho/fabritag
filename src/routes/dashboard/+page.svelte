<script lang="ts">
	import { onMount, untrack } from 'svelte';
	import {
		TableSearch,
		TableBody,
		TableBodyCell,
		TableBodyRow,
		TableHead,
		TableHeadCell,
		Button,
		Checkbox,
		Datepicker,
		Dropdown,
		DropdownItem,
		ChevronDownOutline,
		ButtonGroup,
		FileExportOutline
	} from '$lib/uicomponents.js';
	import { colunasRedimensionaveis } from '$lib/tabelaRedimensionavel.js';
	import InfoCard from '$lib/components/InfoCard.svelte';
	import PrevisaoCell from '$lib/components/PrevisaoCell.svelte';
	import { apiPath } from '$lib/api.js';
	import { formatUnidades, formatSemanaPrevista } from '$lib/previsao.js';

	import { sensorStore } from '$lib/dispositivos.svelte.js';

	let { data } = $props();
	let dashboard = $state(untrack(() => data.dashboard));
	let dashboardError = $state(untrack(() => data.error));
	let lastDashboardUpdate = $state<Date | null>(null);
	// Total do período filtrado; nulo até a primeira resposta com o filtro aplicado.
	let totalMovimentacoes = $state<number | null>(null);

	let searchTerm = $state('');
	let dashboardFilter = $state('Hoje');
	let selectedDate = $state<Date | undefined>(undefined);
	let selectedCamaras = $state<string[]>([]);
	let selectedProdutos = $state<string[]>([]);
	let selectedClientes = $state<string[]>([]);

	onMount(() => {
		const stopPolling = sensorStore.startPolling();
		// A primeira atualização é feita pelo $effect do filtro de período.
		const dashboardInterval = setInterval(refreshDashboard, 2000);

		return () => {
			stopPolling();
			clearInterval(dashboardInterval);
		};
	});

	/** Normaliza texto para filtros sem acento e sem diferenciar maiúsculas. */
	const normalize = (str: string) =>
		str
			.toString()
			.toLowerCase()
			.normalize('NFD')
			.replace(/[\u0300-\u036f]/g, '');

	const parseMovimentacaoDate = (value: string | null | undefined) => {
		if (!value) return null;
		const [datePart, timePart = '00:00:00'] = String(value).split(' ');
		const [year, month, day] = datePart.split('-').map(Number);
		const [hour, minute, second] = timePart.split(':').map(Number);

		if (!year || !month || !day) return null;
		return new Date(year, month - 1, day, hour || 0, minute || 0, second || 0);
	};

	const enrichDashboard = (dashboardData: typeof data.dashboard) => {
		const ultimasMovimentacoes = Array.isArray(dashboardData?.ultimas_movimentacoes)
			? dashboardData.ultimas_movimentacoes.map((item) => {
					const date = parseMovimentacaoDate(item?.data);
					const searchIndex = normalize(
						[item?.produto, item?.camara, item?.cliente, item?.movimentacao, item?.data]
							.filter(Boolean)
							.join(' ')
					);

					return {
						...item,
						date_timestamp: date ? date.getTime() : null,
						search_index: searchIndex
					};
				})
			: [];

		return {
			...dashboardData,
			ultimas_movimentacoes: ultimasMovimentacoes
		};
	};

	/** Formata Date como "YYYY-MM-DDTHH:mm:ss" no horário local, como o banco grava. */
	const toLocalIso = (date: Date) => {
		const pad = (value: number) => String(value).padStart(2, '0');
		return (
			`${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}` +
			`T${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
		);
	};

	/** Intervalo [inicio, fim) do filtro de período; limites ausentes não restringem. */
	const periodRange = (filter: string, date: Date | undefined) => {
		const now = new Date();
		const day = (base: Date, offset: number) =>
			new Date(base.getFullYear(), base.getMonth(), base.getDate() + offset);

		if (filter === 'Hoje') return { inicio: day(now, 0), fim: day(now, 1) };
		if (filter === 'Ontem') return { inicio: day(now, -1), fim: day(now, 0) };
		if (filter === 'Ultimos 7 dias') return { inicio: day(now, -6) };
		if (filter === 'Ultimos Mês') return { inicio: day(now, -29) };
		if (filter === 'Data selecionada' && date) return { inicio: day(date, 0), fim: day(date, 1) };
		return {};
	};

	// Filtro da requisição mais recente; respostas de um filtro anterior são descartadas.
	let currentPeriodFilter = '';

	const refreshDashboard = async () => {
		const periodFilter = `${dashboardFilter}|${selectedDate?.getTime() ?? ''}`;
		currentPeriodFilter = periodFilter;
		const { inicio, fim } = periodRange(dashboardFilter, selectedDate);
		const params = new URLSearchParams();
		if (inicio) params.set('inicio', toLocalIso(inicio));
		if (fim) params.set('fim', toLocalIso(fim));
		const query = params.toString() ? `?${params}` : '';

		try {
			const response = await fetch(apiPath(`/dashboard${query}`));
			if (periodFilter !== currentPeriodFilter) return;
			if (!response.ok) {
				dashboardError = `Falha ao atualizar dashboard: ${response.statusText}`;
				return;
			}

			const dashboardData = await response.json();
			if (periodFilter !== currentPeriodFilter) return;
			dashboard = enrichDashboard(dashboardData);
			totalMovimentacoes = dashboardData.total_movimentacoes;
			dashboardError = null;
			lastDashboardUpdate = new Date();
		} catch (error) {
			console.error('Error refreshing dashboard:', error);
			dashboardError = 'Não foi possível conectar ao backend para atualizar o dashboard.';
		}
	};

	// O backend já devolve só as movimentações mais recentes do período filtrado.
	let movimentacoesNoPeriodo = $derived(dashboard?.ultimas_movimentacoes || []);

	let movimentacoesCardTitle = $derived(
		dashboardFilter === 'Hoje'
			? totalMovimentacoes === 1
				? 'Movimentação hoje'
				: 'Movimentações hoje'
			: dashboardFilter === 'Ontem'
				? totalMovimentacoes === 1
					? 'Movimentação ontem'
					: 'Movimentações ontem'
				: dashboardFilter === 'Ultimos 7 dias'
					? totalMovimentacoes === 1
						? 'Movimentação (7 dias)'
						: 'Movimentações (7 dias)'
					: dashboardFilter === 'Ultimos Mês'
						? totalMovimentacoes === 1
							? 'Movimentação (mês)'
							: 'Movimentações (mês)'
						: dashboardFilter === 'Data selecionada'
							? totalMovimentacoes === 1
								? 'Movimentação na data'
								: 'Movimentações na data'
							: totalMovimentacoes === 1
								? 'Movimentação total'
								: 'Movimentações totais'
	);

	let movimentacoesCardDescription = $derived(
		dashboardFilter === 'Hoje'
			? 'Total de movimentações realizadas hoje'
			: dashboardFilter === 'Ontem'
				? 'Total de movimentações realizadas ontem'
				: dashboardFilter === 'Ultimos 7 dias'
					? 'Total de movimentações nos últimos 7 dias'
					: dashboardFilter === 'Ultimos Mês'
						? 'Total de movimentações nos últimos 30 dias'
						: dashboardFilter === 'Data selecionada'
							? 'Total de movimentações para a data selecionada'
							: 'Total de movimentações registradas'
	);

	$effect(() => {
		if (selectedDate) {
			dashboardFilter = 'Data selecionada';
		} else if (dashboardFilter === 'Data selecionada') {
			dashboardFilter = 'Todos';
		}
	});

	// Recarrega total e lista assim que o período muda, sem esperar o próximo polling.
	$effect(() => {
		dashboardFilter;
		selectedDate;
		untrack(refreshDashboard);
	});

	let filteredMovimentacoes = $derived(
		movimentacoesNoPeriodo.filter((item) => {
			const search = normalize(searchTerm);
			const matchesSearch = normalize(item?.search_index || '').includes(search);
			const matchesCamara = selectedCamaras.length === 0 || selectedCamaras.includes(item?.camara);
			const matchesProduto =
				selectedProdutos.length === 0 || selectedProdutos.includes(item?.produto);
			const matchesCliente =
				selectedClientes.length === 0 || selectedClientes.includes(item?.cliente);

			return matchesSearch && matchesCamara && matchesProduto && matchesCliente;
		}) || []
	);

	const uniqueFilterOptions = (field: 'camara' | 'produto' | 'cliente') => {
		const values = movimentacoesNoPeriodo
			.map((item) => item?.[field])
			.filter((value) => value && value !== '-');

		return Array.from(new Set(values)).sort((a, b) => a.localeCompare(b));
	};

	let camaraOptions = $derived(uniqueFilterOptions('camara'));
	let produtoOptions = $derived(uniqueFilterOptions('produto'));
	let clienteOptions = $derived(uniqueFilterOptions('cliente'));

	const toggleFilterValue = (
		selectedValues: string[],
		value: string,
		setSelectedValues: (values: string[]) => void
	) => {
		setSelectedValues(
			selectedValues.includes(value)
				? selectedValues.filter((selectedValue) => selectedValue !== value)
				: [...selectedValues, value]
		);
	};

	const filterButtonLabel = (
		selectedValues: string[],
		emptyLabel: string,
		singularLabel: string
	) => {
		if (selectedValues.length === 0) return emptyLabel;
		if (selectedValues.length === 1) return selectedValues[0];
		return `${selectedValues.length} ${singularLabel}s`;
	};

	const keepAvailableSelections = (selectedValues: string[], availableValues: string[]) => {
		const filteredValues = selectedValues.filter((selectedValue) =>
			availableValues.includes(selectedValue)
		);

		return filteredValues.length === selectedValues.length ? selectedValues : filteredValues;
	};

	$effect(() => {
		selectedCamaras = keepAvailableSelections(selectedCamaras, camaraOptions);
		selectedProdutos = keepAvailableSelections(selectedProdutos, produtoOptions);
		selectedClientes = keepAvailableSelections(selectedClientes, clienteOptions);
	});
</script>

<div class="main-content p-8">
	{#if dashboardError}
		<div class="mt-4 rounded-lg bg-red-100 p-4 text-center text-red-700">
			{dashboardError}
		</div>
	{/if}

	{#if dashboard}
		<div
			class="mt-6 mb-6 flex flex-col min-[1440px]:flex-row min-[1440px]:items-center min-[1440px]:justify-between"
		>
			<div class="dashboard-filter-row">
				<div class="flex shrink-0 gap-[var(--size-2)]">
					<div class="flex flex-col gap-[var(--size-1)]">
						<label for="dashboard-camara-filter-btn" class="text-text-muted text-sm font-medium">
							Câmara
						</label>
						<Button id="dashboard-camara-filter-btn" outline size="sm" color="dark" class="gap-2">
							{filterButtonLabel(selectedCamaras, 'Todas', 'selecionada')}
							<ChevronDownOutline class="h-4 w-4" />
						</Button>
						<Dropdown
							triggeredBy="#dashboard-camara-filter-btn"
							simple
							class="w-56 space-y-1 p-3 text-sm"
						>
							<li class="rounded-sm p-2 hover:bg-gray-100 dark:hover:bg-gray-600">
								<Checkbox
									checked={selectedCamaras.length === 0}
									onchange={() => (selectedCamaras = [])}
								>
									Todas
								</Checkbox>
							</li>
							{#each camaraOptions as option}
								<li class="rounded-sm p-2 hover:bg-gray-100 dark:hover:bg-gray-600">
									<Checkbox
										checked={selectedCamaras.includes(option)}
										onchange={() =>
											toggleFilterValue(
												selectedCamaras,
												option,
												(values) => (selectedCamaras = values)
											)}
									>
										{option}
									</Checkbox>
								</li>
							{/each}
						</Dropdown>
					</div>

					<div class="flex flex-col gap-[var(--size-1)]">
						<label for="dashboard-produto-filter-btn" class="text-text-muted text-sm font-medium">
							Produto
						</label>
						<Button id="dashboard-produto-filter-btn" outline size="sm" color="dark" class="gap-2">
							{filterButtonLabel(selectedProdutos, 'Todos', 'selecionado')}
							<ChevronDownOutline class="h-4 w-4" />
						</Button>
						<Dropdown
							triggeredBy="#dashboard-produto-filter-btn"
							simple
							class="w-56 space-y-1 p-3 text-sm"
						>
							<li class="rounded-sm p-2 hover:bg-gray-100 dark:hover:bg-gray-600">
								<Checkbox
									checked={selectedProdutos.length === 0}
									onchange={() => (selectedProdutos = [])}
								>
									Todos
								</Checkbox>
							</li>
							{#each produtoOptions as option}
								<li class="rounded-sm p-2 hover:bg-gray-100 dark:hover:bg-gray-600">
									<Checkbox
										checked={selectedProdutos.includes(option)}
										onchange={() =>
											toggleFilterValue(
												selectedProdutos,
												option,
												(values) => (selectedProdutos = values)
											)}
									>
										{option}
									</Checkbox>
								</li>
							{/each}
						</Dropdown>
					</div>

					<div class="flex flex-col gap-[var(--size-1)]">
						<label for="dashboard-cliente-filter-btn" class="text-text-muted text-sm font-medium">
							Cliente
						</label>
						<Button id="dashboard-cliente-filter-btn" outline size="sm" color="dark" class="gap-2">
							{filterButtonLabel(selectedClientes, 'Todos', 'selecionado')}
							<ChevronDownOutline class="h-4 w-4" />
						</Button>
						<Dropdown
							triggeredBy="#dashboard-cliente-filter-btn"
							simple
							class="w-56 space-y-1 p-3 text-sm"
						>
							<li class="rounded-sm p-2 hover:bg-gray-100 dark:hover:bg-gray-600">
								<Checkbox
									checked={selectedClientes.length === 0}
									onchange={() => (selectedClientes = [])}
								>
									Todos
								</Checkbox>
							</li>
							{#each clienteOptions as option}
								<li class="rounded-sm p-2 hover:bg-gray-100 dark:hover:bg-gray-600">
									<Checkbox
										checked={selectedClientes.includes(option)}
										onchange={() =>
											toggleFilterValue(
												selectedClientes,
												option,
												(values) => (selectedClientes = values)
											)}
									>
										{option}
									</Checkbox>
								</li>
							{/each}
						</Dropdown>
					</div>
				</div>

				<ButtonGroup>
					<Button
						size="sm"
						outline={dashboardFilter !== 'Hoje'}
						color={dashboardFilter === 'Hoje' ? 'orange' : 'dark'}
						onclick={() => {
							dashboardFilter = 'Hoje';
							selectedDate = undefined;
						}}
					>
						Hoje
					</Button>
					<Button
						size="sm"
						outline={dashboardFilter !== 'Ontem'}
						color={dashboardFilter === 'Ontem' ? 'orange' : 'dark'}
						onclick={() => {
							dashboardFilter = 'Ontem';
							selectedDate = undefined;
						}}
					>
						Ontem
					</Button>
					<Button
						size="sm"
						outline={dashboardFilter !== 'Todos'}
						color={dashboardFilter === 'Todos' ? 'orange' : 'dark'}
						onclick={() => {
							dashboardFilter = 'Todos';
							selectedDate = undefined;
						}}
					>
						Todos
					</Button>
					<Button
						size="sm"
						outline={dashboardFilter !== 'Ultimos 7 dias'}
						color={dashboardFilter === 'Ultimos 7 dias' ? 'orange' : 'dark'}
						onclick={() => {
							dashboardFilter = 'Ultimos 7 dias';
							selectedDate = undefined;
						}}
					>
						Ultimos 7 dias
					</Button>
					<Button
						size="sm"
						outline={dashboardFilter !== 'Ultimos Mês'}
						color={dashboardFilter === 'Ultimos Mês' ? 'orange' : 'dark'}
						onclick={() => {
							dashboardFilter = 'Ultimos Mês';
							selectedDate = undefined;
						}}
					>
						Ultimos Mês
					</Button>
				</ButtonGroup>

				<div class="dashboard-datepicker shrink-0">
					<Datepicker
						placeholder="Filtrar por data"
						locale="pt-BR"
						dateFormat={{ year: 'numeric', month: '2-digit', day: '2-digit' }}
						bind:value={selectedDate}
						inputClass="w-full sm:w-48 placeholder:text-gray-500"
					/>
				</div>

				<div class="export ml-auto">
					<Button id="dashboard-export-btn" outline size="sm" color="dark" class="gap-2">
						<FileExportOutline class="h-4 w-4 shrink-0" />
						Exportar visualização
						<ChevronDownOutline class="h-4 w-4" />
					</Button>
					<Dropdown triggeredBy="#dashboard-export-btn">
						<DropdownItem>Excel (.xlsx)</DropdownItem>
						<DropdownItem>PDF (.pdf)</DropdownItem>
						<DropdownItem>CSV (.csv)</DropdownItem>
					</Dropdown>
				</div>
			</div>
		</div>

		<div
			class="mt-[var(--size-6)] mb-[var(--size-8)] grid grid-cols-1 gap-[var(--size-3)] md:grid-cols-3 xl:grid-cols-5"
		>
			<InfoCard
				data-variant="Up"
				title="Lotes registrados"
				description="Total de lotes no banco de dados"
				value={dashboard.total_lotes}
			/>
			<InfoCard
				data-variant="Up"
				title={sensorStore.onlineCount === 1 ? 'Sensor Ativo' : 'Sensores Ativos'}
				description="Sensores online no momento"
				value={sensorStore.onlineCount}
			/>
			<InfoCard
				data-variant="Up"
				title={dashboard.total_camaras === 1 ? 'Câmara monitorada' : 'Câmaras monitoradas'}
				description="Câmaras monitoradas"
				value={dashboard.total_camaras}
			/>
			<InfoCard
				data-variant="Up"
				title={movimentacoesCardTitle}
				description={movimentacoesCardDescription}
				value={totalMovimentacoes ?? '—'}
			/>
			{#if data.previsaoResumo?.execucao}
				<a href="/previsao" class="block rounded-xl hover:ring-2 hover:ring-orange-300">
					<InfoCard
						class="h-full"
						title="Reposição sugerida"
						description={`Nº de produtos abaixo do ponto de reposição · semana ${formatSemanaPrevista(data.previsaoResumo.execucao)}`}
						value={`${formatUnidades(data.previsaoResumo.produtos_repor)} produtos`}
					/>
				</a>
			{/if}
		</div>

		<div class="mb-4 flex items-center justify-between">
			<h2 class="h1 text-gray-900 dark:text-white">Últimas movimentações</h2>
		</div>

		<TableSearch
			{@attach colunasRedimensionaveis()}
			placeholder="Buscar por produto, câmara, movimentação ou data..."
			hoverable={true}
			bind:inputValue={searchTerm}
			divClass="overflow-x-auto rounded-xl bg-white dark:bg-gray-800 shadow-none border border-gray-300 dark:border-gray-300"
			innerDivClass="flex flex-col md:flex-row items-center justify-between p-4 gap-4"
			searchClass="w-full md:w-1/2"
		>
			{#snippet header()}
				{#if lastDashboardUpdate}
					<div
						class="mb-2 rounded-md bg-gray-200 px-2.5 py-1 text-right text-xs font-medium text-gray-500 dark:bg-gray-700 dark:text-gray-300"
					>
						Última atualização: {lastDashboardUpdate.toLocaleTimeString('pt-BR')}
					</div>
				{/if}
			{/snippet}
			<TableHead>
				<TableHeadCell>Produto</TableHeadCell>
				<TableHeadCell>Câmara</TableHeadCell>
				<TableHeadCell>Movimentação</TableHeadCell>
				<TableHeadCell>Data/Hora</TableHeadCell>
				<TableHeadCell>Previsão (semana)</TableHeadCell>
			</TableHead>
			<TableBody>
				{#each filteredMovimentacoes as movimentacao}
					<TableBodyRow>
						<TableBodyCell>{movimentacao.produto}</TableBodyCell>
						<TableBodyCell>{movimentacao.camara}</TableBodyCell>
						<TableBodyCell>{movimentacao.movimentacao}</TableBodyCell>
						<TableBodyCell>{movimentacao.data}</TableBodyCell>
						<TableBodyCell><PrevisaoCell previsao={movimentacao.previsao} /></TableBodyCell>
					</TableBodyRow>
				{:else}
					<TableBodyRow>
						<TableBodyCell colspan={5} class="text-center py-4 text-gray-500">
							Nenhuma movimentação encontrada para "{searchTerm}".
						</TableBodyCell>
					</TableBodyRow>
				{/each}
			</TableBody>
		</TableSearch>
	{/if}
</div>

<style>
	.dashboard-filter-row {
		display: flex;
		width: 100%;
		align-items: flex-end;
		gap: 0.5rem;
		flex-wrap: nowrap;
		overflow: visible;
	}

	.dashboard-filter-row :global(.inline-flex),
	.dashboard-filter-row :global(button) {
		flex-shrink: 0;
		white-space: nowrap;
	}

	.dashboard-filter-row :global(.dashboard-datepicker button svg),
	.dashboard-filter-row :global(.dashboard-datepicker button svg.text-gray-500),
	.dashboard-filter-row :global(.dashboard-datepicker button svg.dark\:text-gray-400) {
		color: var(--color-gray-400) !important;
	}

	:global(.dark) .dashboard-filter-row :global(.dashboard-datepicker button svg),
	:global(.dark) .dashboard-filter-row :global(.dashboard-datepicker button svg.text-gray-500),
	:global(.dark)
		.dashboard-filter-row
		:global(.dashboard-datepicker button svg.dark\:text-gray-400) {
		color: rgb(209 213 219) !important;
		fill: currentColor;
	}
</style>
