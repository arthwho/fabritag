<script lang="ts">
	import { untrack } from 'svelte';
	import { enhance } from '$app/forms';
	import { goto } from '$app/navigation';
	import {
		Button,
		Input,
		Label,
		Modal,
		Select,
		TableSearch,
		TableBody,
		TableBodyCell,
		TableBodyRow,
		TableHead,
		TableHeadCell,
		Alert,
		InfoCircleSolid,
		PlusOutline
	} from '$lib/uicomponents.js';
	import { colunasRedimensionaveis } from '$lib/tabelaRedimensionavel.js';
	import InfoCard from '$lib/components/InfoCard.svelte';
	import TableActions from '$lib/components/TableActions.svelte';
	import RowActionsMenu from '$lib/components/RowActionsMenu.svelte';
	import PaginationFooter from '$lib/components/PaginationFooter.svelte';
	import PrevisaoCell from '$lib/components/PrevisaoCell.svelte';
	import LoteEditModal from './LoteEditModal.svelte';
	import type { SubmitFunction } from '@sveltejs/kit';

	let { data, form } = $props();

	type ProdutoRow = {
		id: string;
		cliente_id: string | null;
		cliente_nome?: string;
		nome: string;
		sku: string | null;
		unidade_medida: string | null;
		total_lotes: number;
		previsao?: { demanda_prevista: number; status: 'REPOR' | 'OK' | 'INATIVO'; pedido_sugerido: number } | null;
	};

	type ProdutoOption = Pick<ProdutoRow, 'id' | 'nome' | 'sku' | 'unidade_medida'>;

	type ClienteOption = {
		id: string;
		nome: string;
		cpf_cnpj?: string | null;
	};

	type CamaraOption = {
		id: string;
		nome: string;
	};

	type LoteRow = {
		id?: string;
		epc_tag: string;
		produto_tipo_id: string | null;
		produto_tipo_ids?: string[] | string;
		produto_nome: string | null;
		produto_nomes?: string[] | string;
		produto_assoc?: Array<{
			produto_tipo_id: string;
			produto_nome: string;
			quantidade: number;
		}>;
		nome?: string;
		quantidade_atual: number | null;
		local_atual: string | null;
		local_desde: string | null;
	};

	type ActionResultPayload = {
		action?: 'createProduto' | 'updateProduto' | 'deleteProduto' | 'updateLote' | 'moveLote';
		success?: boolean;
		error?: string;
		fieldValues?: {
			clienteId?: string;
			nome?: string;
			sku?: string;
			unidadeMedida?: string;
			loteProdutoTipoIds?: string[];
			loteQuantidades?: Record<string, string>;
		};
	};

	// Produtos e lotes vêm paginados e filtrados pelo servidor; produtoOptions traz
	// todos os produtos (só id, nome, SKU e unidade) para o seletor do modal de lotes.
	let produtos = $derived((data.produtos || []) as ProdutoRow[]);
	let produtoOptions = $derived((data.produtoOptions || []) as ProdutoOption[]);
	let clientes = $derived((data.clientes || []) as ClienteOption[]);
	let camaras = $derived((data.camaras || []) as CamaraOption[]);
	let lotes = $derived((data.lotes || []) as LoteRow[]);
	let activeSection = $state<'produtos' | 'lotes'>(
		untrack(() => (data.lotesBusca || data.lotesPagina > 1 ? 'lotes' : 'produtos'))
	);
	let searchProdutos = $state(untrack(() => data.produtosBusca));
	let searchLotes = $state(untrack(() => data.lotesBusca));
	let isProdutoModalOpen = $state(false);
	let isLoteModalOpen = $state(false);
	let isMoveLoteModalOpen = $state(false);
	let editingProdutoId = $state<string | null>(null);
	let editingLoteEpcTag = $state('');
	let movingLoteEpcTag = $state('');
	let moveDestinoCamaraId = $state('');
	let isSubmitting = $state(false);
	let formError = $state('');
	let produtoClienteId = $state('');
	let produtoNome = $state('');
	let produtoSku = $state('');
	let produtoUnidadeMedida = $state('');
	let loteProdutoTipoIds = $state<string[]>([]);
	let loteProdutoSearch = $state('');
	let loteQuantidades = $state<Record<string, string>>({});
	let deleteProdutoForms = $state<Record<string, HTMLFormElement | undefined>>({});

	let actionResult = $derived((form || null) as ActionResultPayload | null);

	let produtoModalTitle = $derived(editingProdutoId ? 'Editar Produto' : 'Adicionar Produto');
	let produtoSubmitLabel = $derived(editingProdutoId ? 'Salvar alterações' : 'Salvar');
	let loteModalTitle = $derived('Editar Lote');
	let loteSubmitLabel = $derived('Salvar alterações');
	let moveLoteModalTitle = $derived('Movimentar lote');

	const unidadeMedidaOptions = [
		{ value: 'un', label: 'Unidade (un)' },
		{ value: 'm', label: 'Comprimento: Metro (m)' },
		{ value: 'km', label: 'Comprimento: Quilometro (km)' },
		{ value: 'cm', label: 'Comprimento: Centimetro (cm)' },
		{ value: 'mm', label: 'Comprimento: Milimetro (mm)' },
		{ value: 'kg', label: 'Massa: Quilograma (kg)' },
		{ value: 'g', label: 'Massa: Grama (g)' },
		{ value: 'mg', label: 'Massa: Miligrama (mg)' },
		{ value: 't', label: 'Massa: Tonelada (t)' },
		{ value: 'l', label: 'Capacidade/Volume: Litro (L)' },
		{ value: 'ml', label: 'Capacidade/Volume: Mililitro (mL)' },
		{ value: 'm3', label: 'Capacidade/Volume: Metro cubico (m3)' },
		{ value: 'm2', label: 'Area: Metro quadrado (m2)' },
		{ value: 'cm2', label: 'Area: Centimetro quadrado (cm2)' },
		{ value: 'ha', label: 'Area: Hectare (ha)' }
	];

	function toArray<T>(value: T[] | T | null | undefined) {
		if (Array.isArray(value)) return value;
		if (value == null || value === '' || value === '{}') return [];
		return [value];
	}

	function getLoteProdutoTipoIds(lote: LoteRow) {
		return toArray(lote.produto_tipo_ids).map((id) => String(id));
	}

	function getLoteProdutoNomes(lote: LoteRow) {
		return toArray(lote.produto_nomes).map((nome) => String(nome));
	}

	type PageQuery = {
		produtosPagina: number;
		produtosBusca: string;
		lotesPagina: number;
		lotesBusca: string;
	};

	const SEARCH_DEBOUNCE_MS = 400;

	/**
	 * Recarrega a página com outra paginação/busca na URL, mantendo a da outra aba,
	 * sem rolar nem perder o foco do campo de busca.
	 */
	function goToPage(changes: Partial<PageQuery>) {
		const query: PageQuery = {
			produtosPagina: data.produtosPagina,
			produtosBusca: data.produtosBusca,
			lotesPagina: data.lotesPagina,
			lotesBusca: data.lotesBusca,
			...changes
		};
		const params = new URLSearchParams();
		for (const [key, value] of Object.entries(query)) {
			const isDefault = key.endsWith('Pagina') ? value === 1 : value === '';
			if (!isDefault) params.set(key, String(value));
		}
		const search = params.toString();
		goto(search ? `?${search}` : '?', { keepFocus: true, noScroll: true, replaceState: true });
	}

	/** Agenda a busca no servidor após o usuário parar de digitar; volta para a página 1. */
	function scheduleSearch(typed: string, current: string, toChanges: (busca: string) => Partial<PageQuery>) {
		const busca = typed.trim();
		if (busca === current) return;
		const timer = setTimeout(() => goToPage(toChanges(busca)), SEARCH_DEBOUNCE_MS);
		return () => clearTimeout(timer);
	}

	$effect(() =>
		scheduleSearch(searchProdutos, untrack(() => data.produtosBusca), (busca) => ({
			produtosBusca: busca,
			produtosPagina: 1
		}))
	);

	$effect(() =>
		scheduleSearch(searchLotes, untrack(() => data.lotesBusca), (busca) => ({
			lotesBusca: busca,
			lotesPagina: 1
		}))
	);

	/** Limpa mensagens de erro dos formulários de produtos e lotes. */
	function resetProdutoForm() {
		formError = '';
	}

	/** Abre o modal para criação de produto. */
	function openProdutoModal() {
		resetProdutoForm();
		editingProdutoId = null;
		produtoClienteId = '';
		produtoNome = '';
		produtoSku = '';
		produtoUnidadeMedida = 'un';
		isProdutoModalOpen = true;
	}

	/** Preenche o modal com dados do produto selecionado para edição. */
	function handleEditProduto(produtoId: string) {
		const produto = produtos.find((item) => item.id === produtoId);
		if (!produto) return;

		resetProdutoForm();
		editingProdutoId = produtoId;
		produtoClienteId = produto.cliente_id == null ? '' : String(produto.cliente_id);
		produtoNome = produto.nome || '';
		produtoSku = produto.sku || '';
		produtoUnidadeMedida = produto.unidade_medida || 'un';
		isProdutoModalOpen = true;
	}

	/** Confirma e envia a exclusão do produto selecionado. */
	function handleDeleteProduto(produtoId: string) {
		if (!window.confirm('Tem certeza que deseja excluir este produto?')) return;

		deleteProdutoForms[produtoId]?.requestSubmit();
	}

	/** Abre o modal de lote com produtos e quantidades atuais do EPC informado. */
	function handleEditLote(epcTag: string) {
		const lote = lotes.find((item) => item.epc_tag === epcTag);
		if (!lote) return;

		resetProdutoForm();
		editingLoteEpcTag = lote.epc_tag;
		const ids =
			lote.produto_assoc && lote.produto_assoc.length > 0
				? lote.produto_assoc.map((assoc) => assoc.produto_tipo_id)
				: getLoteProdutoTipoIds(lote).length > 0
					? getLoteProdutoTipoIds(lote)
					: lote.produto_tipo_id == null
						? []
						: [lote.produto_tipo_id];
		loteProdutoTipoIds = ids.map((id) => String(id));
		const quantitiesById: Record<string, string> = {};
		if (lote.produto_assoc && lote.produto_assoc.length > 0) {
			for (const assoc of lote.produto_assoc) {
				quantitiesById[String(assoc.produto_tipo_id)] = String(assoc.quantidade);
			}
		} else {
			for (const id of ids) {
				quantitiesById[String(id)] = String(lote.quantidade_atual ?? 1);
			}
		}
		loteQuantidades = quantitiesById;
		loteProdutoSearch = '';
		isLoteModalOpen = true;
	}

	/** Abre o modal para mover o lote atualmente em edição para outra câmara. */
	function openMoveLoteModal() {
		if (!editingLoteEpcTag) return;
		resetProdutoForm();

		if (camaras.length === 0) {
			formError = 'Nenhuma câmara disponível para movimentação.';
			return;
		}

		movingLoteEpcTag = editingLoteEpcTag;
		moveDestinoCamaraId = '';
		isMoveLoteModalOpen = true;
	}

	const handleProdutoSubmit: SubmitFunction = () => {
		isSubmitting = true;
		resetProdutoForm();

		return async ({ result, update }) => {
			isSubmitting = false;
			await update({ invalidateAll: result.type === 'success' });
			if (result.type === 'error') {
				formError = 'Não foi possível salvar o produto.';
			}
		};
	};

	const handleDeleteProdutoSubmit: SubmitFunction = () => {
		isSubmitting = true;
		resetProdutoForm();

		return async ({ result, update }) => {
			isSubmitting = false;
			await update({ invalidateAll: result.type === 'success' });
			if (result.type === 'error') {
				formError = 'Não foi possível excluir o produto.';
			}
		};
	};

	const handleLoteSubmit: SubmitFunction = () => {
		isSubmitting = true;
		resetProdutoForm();

		return async ({ result, update }) => {
			isSubmitting = false;
			await update({ invalidateAll: result.type === 'success' });
			if (result.type === 'error') {
				formError = 'Não foi possível atualizar o lote.';
			}
		};
	};

	const handleMoveLoteSubmit: SubmitFunction = () => {
		isSubmitting = true;
		resetProdutoForm();

		return async ({ result, update }) => {
			isSubmitting = false;
			await update({ invalidateAll: result.type === 'success' });
			if (result.type === 'error') {
				formError = 'Não foi possível movimentar o lote.';
			}
		};
	};

	$effect(() => {
		if (!actionResult) return;

		if (actionResult.action === 'createProduto' || actionResult.action === 'updateProduto') {
			if (actionResult.success) {
				isProdutoModalOpen = false;
				editingProdutoId = null;
				produtoClienteId = '';
				produtoNome = '';
				produtoSku = '';
				produtoUnidadeMedida = 'un';
				formError = '';
				return;
			}

			if (actionResult.error) {
				formError = actionResult.error;
			}

			const fieldValues = actionResult.fieldValues;
			if (fieldValues) {
				if (typeof fieldValues.clienteId === 'string') produtoClienteId = fieldValues.clienteId;
				if (typeof fieldValues.nome === 'string') produtoNome = fieldValues.nome;
				if (typeof fieldValues.sku === 'string') produtoSku = fieldValues.sku;
				if (typeof fieldValues.unidadeMedida === 'string') {
					produtoUnidadeMedida = fieldValues.unidadeMedida;
				}
			}

			isProdutoModalOpen = true;
			return;
		}

		if (actionResult.action === 'updateLote') {
			if (actionResult.success) {
				isLoteModalOpen = false;
				editingLoteEpcTag = '';
				formError = '';
				return;
			}

			if (actionResult.error) {
				formError = actionResult.error;
			}

			const fieldValues = actionResult.fieldValues;
			if (fieldValues?.loteProdutoTipoIds) {
				loteProdutoTipoIds = fieldValues.loteProdutoTipoIds;
			}
			if (fieldValues?.loteQuantidades) {
				loteQuantidades = fieldValues.loteQuantidades;
			}

			isLoteModalOpen = true;
			return;
		}

		if (actionResult.action === 'moveLote') {
			if (actionResult.success) {
				isMoveLoteModalOpen = false;
				isLoteModalOpen = false;
				movingLoteEpcTag = '';
				editingLoteEpcTag = '';
				moveDestinoCamaraId = '';
				formError = '';
				return;
			}

			if (actionResult.error) {
				formError = actionResult.error;
			}
		}

		if (actionResult.action === 'deleteProduto' && actionResult.error) {
			formError = actionResult.error;
		}
	});
</script>

<div class="main-content p-8">
	{#if data.error}
		<Alert class="mt-8">
			{#snippet icon()}<InfoCircleSolid class="h-4 w-4" />{/snippet}
			{data.error}
		</Alert>
	{/if}

	{#if formError && !isProdutoModalOpen && !isLoteModalOpen && !isMoveLoteModalOpen}
		<Alert class="mt-4">
			{#snippet icon()}<InfoCircleSolid class="h-4 w-4" />{/snippet}
			{formError}
		</Alert>
	{/if}

	<div class="mt-8 mb-8 grid grid-cols-1 gap-8 md:grid-cols-2">
		<InfoCard
			data-variant="Up"
			title="Total de produtos"
			description="Total de produtos no banco de dados"
			value={data.produtosTotalGeral}
		/>
		<InfoCard
			data-variant="Up"
			title="Total de lotes"
			description="Total de lotes no banco de dados"
			value={data.lotesTotalGeral}
		/>
	</div>

	<div class="mb-6 border-b border-gray-200" role="tablist" aria-label="Seções de produtos">
		<div class="-mb-px flex flex-wrap gap-6">
			<button
				type="button"
				role="tab"
				aria-selected={activeSection === 'produtos'}
				class={`border-b-2 px-1 pb-2 text-sm font-medium ${activeSection === 'produtos' ? 'border-orange-700 text-orange-700' : 'border-transparent text-gray-500 hover:border-gray-300 hover:text-gray-700'}`}
				onclick={() => (activeSection = 'produtos')}
			>
				Produtos
			</button>
			<button
				type="button"
				role="tab"
				aria-selected={activeSection === 'lotes'}
				class={`border-b-2 px-1 pb-2 text-sm font-medium ${activeSection === 'lotes' ? 'border-orange-700 text-orange-700' : 'border-transparent text-gray-500 hover:border-gray-300 hover:text-gray-700'}`}
				onclick={() => (activeSection = 'lotes')}
			>
				Lotes
			</button>
		</div>
	</div>

	{#if activeSection === 'produtos'}
		<div class="mb-4 flex items-center justify-between">
			<h2 class="h1 text-gray-900 dark:text-white">Produtos Cadastrados</h2>
			<Button color="orange" onclick={openProdutoModal}
				><PlusOutline class="mr-2 w-4" />Adicionar Produto</Button
			>
		</div>

		<TableSearch
			{@attach colunasRedimensionaveis()}
			placeholder="Buscar por ID, cliente, nome, SKU ou unidade..."
			hoverable={true}
			bind:inputValue={searchProdutos}
			divClass="overflow-x-auto rounded-xl bg-white dark:bg-gray-800 shadow-none border border-gray-300 dark:border-gray-300"
			innerDivClass="flex flex-col md:flex-row md:flex-wrap items-start justify-between p-4 gap-4"
			searchClass="w-full md:w-1/2"
		>
			{#snippet header()}
				<TableActions idPrefix="produtos" />
			{/snippet}
			<TableHead>
				<TableHeadCell>ID</TableHeadCell>
				<TableHeadCell>Cliente ID</TableHeadCell>
				<TableHeadCell>Nome</TableHeadCell>
				<TableHeadCell>SKU</TableHeadCell>
				<TableHeadCell>Unidade</TableHeadCell>
				<TableHeadCell>Total de Lotes</TableHeadCell>
				<TableHeadCell>Previsão (semana)</TableHeadCell>
				<TableHeadCell class="text-right">Ações</TableHeadCell>
			</TableHead>
			<TableBody>
				{#each produtos as produto}
					<TableBodyRow>
						<form
							method="POST"
							action="?/deleteProduto"
							class="hidden"
							bind:this={deleteProdutoForms[produto.id]}
							use:enhance={handleDeleteProdutoSubmit}
						>
							<input type="hidden" name="produtoId" value={produto.id} />
						</form>
						<TableBodyCell>{produto.id}</TableBodyCell>
						<TableBodyCell>{produto.cliente_id ?? '-'}</TableBodyCell>
						<TableBodyCell>{produto.nome}</TableBodyCell>
						<TableBodyCell>{produto.sku || '-'}</TableBodyCell>
						<TableBodyCell>{produto.unidade_medida || '-'}</TableBodyCell>
						<TableBodyCell>{produto.total_lotes ?? 0}</TableBodyCell>
						<TableBodyCell><PrevisaoCell previsao={produto.previsao} /></TableBodyCell>
						<TableBodyCell class="text-right">
							<RowActionsMenu
								menuId={`produto-actions-button-${produto.id}`}
								headerLabel="Ações do produto"
								onEdit={() => handleEditProduto(produto.id)}
								onDelete={() => handleDeleteProduto(produto.id)}
							/>
						</TableBodyCell>
					</TableBodyRow>
				{:else}
					<TableBodyRow>
						<TableBodyCell colspan={8} class="py-4 text-center text-gray-500">
							Nenhum produto encontrado para "{searchProdutos}".
						</TableBodyCell>
					</TableBodyRow>
				{/each}
			</TableBody>
		</TableSearch>
		<PaginationFooter
			pagina={data.produtosPagina}
			itensPorPagina={data.itensPorPagina}
			itensNaPagina={produtos.length}
			total={data.produtosTotal}
			rotulo="produtos"
			onPageChange={(pagina) => goToPage({ produtosPagina: pagina })}
		/>
	{:else}
		<TableSearch
			{@attach colunasRedimensionaveis()}
			placeholder="Buscar por EPC tag, produto, status ou quantidade..."
			hoverable={true}
			bind:inputValue={searchLotes}
			divClass="overflow-x-auto rounded-xl bg-white dark:bg-gray-800 shadow-none border border-gray-300 dark:border-gray-300"
			innerDivClass="flex flex-col md:flex-row md:flex-wrap items-start justify-between p-4 gap-4"
			searchClass="w-full md:w-1/2"
		>
			{#snippet header()}
				<TableActions idPrefix="lotes" />
			{/snippet}
			<TableHead>
				<TableHeadCell>EPC Tag</TableHeadCell>
				<TableHeadCell>Produto Tipo ID</TableHeadCell>
				<TableHeadCell>Produtos</TableHeadCell>
				<TableHeadCell>Quantidade</TableHeadCell>
				<TableHeadCell>Local atual</TableHeadCell>
				<TableHeadCell>Desde</TableHeadCell>
				<TableHeadCell class="text-right">Ações</TableHeadCell>
			</TableHead>
			<TableBody>
				{#each lotes as lote}
					<TableBodyRow>
						<TableBodyCell>{lote.epc_tag || lote.id}</TableBodyCell>
						<TableBodyCell
							>{getLoteProdutoTipoIds(lote).length > 0
								? getLoteProdutoTipoIds(lote).join(', ')
								: (lote.produto_tipo_id ?? '-')}</TableBodyCell
						>
						<TableBodyCell>
							{#if lote.produto_assoc && lote.produto_assoc.length > 0}
								{#each lote.produto_assoc as assoc, idx}
									{assoc.produto_nome} ({assoc.quantidade}){idx < lote.produto_assoc.length - 1
										? ', '
										: ''}
								{/each}
							{:else}
								{getLoteProdutoNomes(lote).length > 0
									? getLoteProdutoNomes(lote).join(', ')
									: lote.produto_nome || lote.nome || '-'}
							{/if}
						</TableBodyCell>
						<TableBodyCell>{lote.quantidade_atual ?? '-'}</TableBodyCell>
						<TableBodyCell>{lote.local_atual || '-'}</TableBodyCell>
						<TableBodyCell>{lote.local_desde || '-'}</TableBodyCell>
						<TableBodyCell class="text-right">
							<RowActionsMenu
								menuId={`lote-actions-button-${lote.epc_tag}`}
								headerLabel="Ações do lote"
								onEdit={() => handleEditLote(lote.epc_tag)}
								showDelete={false}
							/>
						</TableBodyCell>
					</TableBodyRow>
				{:else}
					<TableBodyRow>
						<TableBodyCell colspan={7} class="py-4 text-center text-gray-500">
							Nenhum lote encontrado para "{searchLotes}".
						</TableBodyCell>
					</TableBodyRow>
				{/each}
			</TableBody>
		</TableSearch>
		<PaginationFooter
			pagina={data.lotesPagina}
			itensPorPagina={data.itensPorPagina}
			itensNaPagina={lotes.length}
			total={data.lotesTotal}
			rotulo="lotes"
			onPageChange={(pagina) => goToPage({ lotesPagina: pagina })}
		/>
	{/if}

	<Modal bind:open={isProdutoModalOpen} title={produtoModalTitle} size="md">
		<form
			class="space-y-4"
			method="POST"
			action={editingProdutoId ? '?/updateProduto' : '?/createProduto'}
			use:enhance={handleProdutoSubmit}
		>
			{#if editingProdutoId}
				<input type="hidden" name="produtoId" value={editingProdutoId} />
			{/if}
			<div>
				<Label for="produto-cliente-id">Cliente</Label>
				<Select id="produto-cliente-id" name="clienteId" bind:value={produtoClienteId}>
					<option value="">Sem cliente</option>
					{#each clientes as cliente}
						<option value={cliente.id.toString()}>
							{cliente.id} - {cliente.nome}
						</option>
					{/each}
				</Select>
			</div>
			<div>
				<Label for="produto-nome">Nome</Label>
				<Input id="produto-nome" name="nome" bind:value={produtoNome} required />
			</div>
			<div>
				<Label for="produto-sku">SKU</Label>
				<Input id="produto-sku" name="sku" bind:value={produtoSku} />
			</div>
			<div>
				<Label for="produto-unidade-medida">Unidade de medida</Label>
				<Select
					id="produto-unidade-medida"
					name="unidadeMedida"
					bind:value={produtoUnidadeMedida}
					required
				>
					{#each unidadeMedidaOptions as option}
						<option value={option.value}>{option.label}</option>
					{/each}
				</Select>
			</div>
			{#if formError}
				<p class="text-sm text-red-600">{formError}</p>
			{/if}
			<div class="flex justify-end gap-2">
				<Button type="button" color="light" onclick={() => (isProdutoModalOpen = false)}>
					Cancelar
				</Button>
				<Button type="submit" color="orange" disabled={isSubmitting}>{produtoSubmitLabel}</Button>
			</div>
		</form>
	</Modal>

	<LoteEditModal
		bind:open={isLoteModalOpen}
		title={loteModalTitle}
		submitLabel={loteSubmitLabel}
		{editingLoteEpcTag}
		bind:loteProdutoTipoIds
		bind:loteProdutoSearch
		bind:loteQuantidades
		{formError}
		{isSubmitting}
		produtos={produtoOptions}
		onSubmit={handleLoteSubmit}
		onNovoProduto={openProdutoModal}
		onMoveLote={openMoveLoteModal}
	/>

	<Modal bind:open={isMoveLoteModalOpen} title={moveLoteModalTitle} size="md">
		<form class="space-y-4" method="POST" action="?/moveLote" use:enhance={handleMoveLoteSubmit}>
			<input type="hidden" name="epcTag" value={movingLoteEpcTag} />
			<div>
				<Label for="move-lote-epc">EPC Tag</Label>
				<Input id="move-lote-epc" value={movingLoteEpcTag} disabled />
			</div>
			<div>
				<Label for="move-lote-camara">Destino (Câmara)</Label>
				<Select id="move-lote-camara" name="camaraId" bind:value={moveDestinoCamaraId} required>
					<option value="">Selecione uma câmara</option>
					{#each camaras as camara}
						<option value={camara.id.toString()}>
							{camara.id} - {camara.nome}
						</option>
					{/each}
				</Select>
			</div>
			{#if formError}
				<p class="text-sm text-red-600">{formError}</p>
			{/if}
			<div class="flex justify-end gap-2">
				<Button type="button" color="light" onclick={() => (isMoveLoteModalOpen = false)}>
					Cancelar
				</Button>
				<Button type="submit" color="orange" disabled={isSubmitting}>Movimentar lote</Button>
			</div>
		</form>
	</Modal>
</div>
