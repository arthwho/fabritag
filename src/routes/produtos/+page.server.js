import { fail } from '@sveltejs/kit';
import { backendUrl } from '$lib/server/backend-api';

const PRODUTOS_API_URL = backendUrl('/api/produtos');
const LOTES_API_URL = backendUrl('/api/lotes');
const ITENS_POR_PAGINA = 50;

/**
 * Lê a página (1 em diante) e a busca de uma aba na URL, como `${prefixo}Pagina`
 * e `${prefixo}Busca`.
 *
 * @param {URL} url - URL da requisição.
 * @param {'produtos'|'lotes'} prefixo - Aba da página.
 * @returns {{pagina: number, busca: string}} Página e busca normalizadas.
 */
function readPageQuery(url, prefixo) {
	const pagina = Number.parseInt(url.searchParams.get(`${prefixo}Pagina`) ?? '1', 10);
	return {
		pagina: Number.isFinite(pagina) && pagina > 0 ? pagina : 1,
		busca: toStringValue(url.searchParams.get(`${prefixo}Busca`))
	};
}

/**
 * Monta a query string de paginação aceita pela API Flask.
 *
 * @param {{pagina: number, busca: string}} query - Página e busca da aba.
 * @returns {URLSearchParams} limit, offset e busca opcional.
 */
function toApiPageParams({ pagina, busca }) {
	const params = new URLSearchParams({
		limit: String(ITENS_POR_PAGINA),
		offset: String((pagina - 1) * ITENS_POR_PAGINA)
	});
	if (busca) params.set('busca', busca);
	return params;
}

/**
 * Dados vazios da página, usados quando a API falha.
 *
 * @param {object} paginacao - Página e busca atuais das duas abas.
 * @param {string} error - Mensagem exibida ao usuário.
 * @returns {object} Dados da página sem registros.
 */
function emptyPageData(paginacao, error) {
	return {
		pageTitle: 'Produtos',
		pageDescription: 'Visão geral dos produtos e lotes cadastrados.',
		produtos: [],
		produtosTotal: 0,
		produtosTotalGeral: 0,
		produtoOptions: [],
		lotes: [],
		lotesTotal: 0,
		lotesTotalGeral: 0,
		...paginacao,
		lotesSemProduto: [],
		clientes: [],
		camaras: [],
		error
	};
}

/**
 * Converte valores de formulário em string aparada.
 *
 * @param {unknown} value - Valor recebido de FormData ou API.
 * @returns {string} Texto sem espaços nas extremidades.
 */
const toStringValue = (value) => String(value ?? '').trim();

/**
 * Lê um inteiro positivo opcional.
 *
 * @param {unknown} rawValue - Valor bruto do formulário.
 * @returns {number|null} Inteiro positivo ou null quando vazio.
 * @throws {Error} Quando o valor não é inteiro positivo.
 */
function parseOptionalId(rawValue) {
	const value = toStringValue(rawValue);
	if (!value) return null;
	return value;
}

/**
 * Lê um inteiro positivo obrigatório.
 *
 * @param {unknown} rawValue - Valor bruto do formulário.
 * @param {string} errorMessage - Mensagem usada em caso de validação.
 * @returns {number} Inteiro positivo validado.
 */
function parseRequiredId(rawValue, errorMessage) {
	const value = toStringValue(rawValue);
	if (!value) {
		throw new Error(errorMessage);
	}

	return value;
}

/**
 * Converte o JSON de associação de produtos do lote.
 *
 * @param {unknown} rawValue - JSON serializado pelo formulário.
 * @returns {Array<{produto_tipo_id: string, quantidade: number}>} Associações normalizadas.
 * @throws {Error} Quando o JSON, produto ou quantidade são inválidos.
 */
function parseProdutoAssoc(rawValue) {
	let parsed = [];
	try {
		parsed = JSON.parse(String(rawValue ?? '[]'));
	} catch {
		throw new Error('Dados de produtos do lote inválidos.');
	}

	if (!Array.isArray(parsed) || parsed.length === 0) {
		throw new Error('Selecione ao menos um produto.');
	}

	return parsed.map((item) => {
		const produtoTipoId = toStringValue(item?.produto_tipo_id);
		const quantidade = Number(item?.quantidade);

		if (!produtoTipoId) {
			throw new Error('Produto associado inválido.');
		}

		if (!Number.isFinite(quantidade) || quantidade <= 0) {
			throw new Error('Informe uma quantidade válida para os produtos selecionados.');
		}

		return {
			produto_tipo_id: produtoTipoId,
			quantidade
		};
	});
}

/**
 * Extrai mensagem de erro de uma resposta HTTP.
 *
 * @param {Response} response - Resposta da API.
 * @param {string} fallbackError - Mensagem padrão.
 * @returns {Promise<string>} Mensagem final de erro.
 */
async function getApiError(response, fallbackError) {
	const errorData = await response.json().catch(() => null);
	if (errorData?.error) return errorData.error;

	const errorText = await response.text().catch(() => '');
	return errorText || fallbackError;
}

/**
 * Carrega uma página de produtos, uma página de lotes, as opções de produto do
 * modal de lotes, clientes e câmaras.
 *
 * @param {object} input - Contexto da rota.
 * @param {typeof fetch} input.fetch - Fetch server-side do SvelteKit.
 * @param {URL} input.url - URL com produtosPagina/produtosBusca e lotesPagina/lotesBusca opcionais.
 * @returns {Promise<object>} Dados agregados para renderização.
 * @type {import('./$types').PageServerLoad}
 */
export async function load({ fetch, url }) {
	const produtosQuery = readPageQuery(url, 'produtos');
	const lotesQuery = readPageQuery(url, 'lotes');
	const paginacao = {
		produtosPagina: produtosQuery.pagina,
		produtosBusca: produtosQuery.busca,
		lotesPagina: lotesQuery.pagina,
		lotesBusca: lotesQuery.busca,
		itensPorPagina: ITENS_POR_PAGINA
	};

	try {
		const requests = {
			produtos: `${PRODUTOS_API_URL}?${toApiPageParams(produtosQuery)}`,
			lotes: `${LOTES_API_URL}?${toApiPageParams(lotesQuery)}`,
			produtoOptions: backendUrl('/api/produto-tipos'),
			clientes: backendUrl('/api/clientes'),
			camaras: backendUrl('/api/camaras')
		};
		const names = Object.keys(requests);
		const responses = await Promise.all(Object.values(requests).map((target) => fetch(target)));

		const failed = responses
			.map((response, index) => ({ name: names[index], response }))
			.filter(({ response }) => !response.ok);
		if (failed.length > 0) {
			console.error(
				'Failed to fetch produtos page data:',
				await Promise.all(
					failed.map(async ({ name, response }) => ({
						name,
						status: response.status,
						text: await response.text()
					}))
				)
			);
			return emptyPageData(paginacao, 'Falha ao carregar os dados de produtos e lotes.');
		}

		const [produtosData, lotesData, produtoOptions, clientesData, camarasData] = await Promise.all(
			responses.map((response) => response.json())
		);

		return {
			pageTitle: 'Produtos',
			pageDescription: 'Visão geral dos produtos e lotes cadastrados.',
			produtos: produtosData.produtos || [],
			produtosTotal: produtosData.total ?? 0,
			produtosTotalGeral: produtosData.total_geral ?? 0,
			produtoOptions: produtoOptions || [],
			lotes: lotesData.lotes || [],
			lotesTotal: lotesData.total ?? 0,
			lotesTotalGeral: lotesData.total_geral ?? 0,
			...paginacao,
			lotesSemProduto: produtosData.lotes_sem_produto || [],
			clientes: clientesData || [],
			camaras: camarasData || [],
			error: null
		};
	} catch (error) {
		console.error('Error fetching produtos page data:', error);
		return emptyPageData(
			paginacao,
			'Não foi possível conectar ao backend. Verifique se o servidor está rodando.'
		);
	}
}

/** @type {import('./$types').Actions} */
export const actions = {
	createProduto: async ({ request, fetch }) => {
		const formData = await request.formData();
		const nome = toStringValue(formData.get('nome'));
		const sku = toStringValue(formData.get('sku'));
		const unidadeMedida = toStringValue(formData.get('unidadeMedida'));
		const clienteIdRaw = formData.get('clienteId');

		if (!nome) {
			return fail(400, {
				action: 'createProduto',
				error: 'O nome do produto é obrigatório.',
				fieldValues: { nome, sku, unidadeMedida, clienteId: toStringValue(clienteIdRaw) }
			});
		}

		let clienteId = null;
		try {
			clienteId = parseOptionalId(clienteIdRaw);
		} catch {
			return fail(400, {
				action: 'createProduto',
				error: 'Informe um cliente válido.',
				fieldValues: { nome, sku, unidadeMedida, clienteId: toStringValue(clienteIdRaw) }
			});
		}

		const response = await fetch(PRODUTOS_API_URL, {
			method: 'POST',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({
				cliente_id: clienteId,
				nome,
				sku: sku || null,
				unidade_medida: unidadeMedida || null
			})
		});

		if (!response.ok) {
			return fail(response.status, {
				action: 'createProduto',
				error: await getApiError(response, 'Não foi possível criar o produto.'),
				fieldValues: { nome, sku, unidadeMedida, clienteId: toStringValue(clienteIdRaw) }
			});
		}

		return { success: true, action: 'createProduto' };
	},

	updateProduto: async ({ request, fetch }) => {
		const formData = await request.formData();
		const produtoIdRaw = formData.get('produtoId');
		const nome = toStringValue(formData.get('nome'));
		const sku = toStringValue(formData.get('sku'));
		const unidadeMedida = toStringValue(formData.get('unidadeMedida'));
		const clienteIdRaw = formData.get('clienteId');

		let produtoId = '';
		try {
			produtoId = parseRequiredId(produtoIdRaw, 'Produto inválido para atualização.');
		} catch (error) {
			return fail(400, {
				action: 'updateProduto',
				error: error instanceof Error ? error.message : 'Produto inválido para atualização.',
				fieldValues: { nome, sku, unidadeMedida, clienteId: toStringValue(clienteIdRaw) }
			});
		}

		if (!nome) {
			return fail(400, {
				action: 'updateProduto',
				error: 'O nome do produto é obrigatório.',
				fieldValues: { nome, sku, unidadeMedida, clienteId: toStringValue(clienteIdRaw) }
			});
		}

		let clienteId = null;
		try {
			clienteId = parseOptionalId(clienteIdRaw);
		} catch {
			return fail(400, {
				action: 'updateProduto',
				error: 'Informe um cliente válido.',
				fieldValues: { nome, sku, unidadeMedida, clienteId: toStringValue(clienteIdRaw) }
			});
		}

		const response = await fetch(`${PRODUTOS_API_URL}/${produtoId}`, {
			method: 'PUT',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({
				cliente_id: clienteId,
				nome,
				sku: sku || null,
				unidade_medida: unidadeMedida || null
			})
		});

		if (!response.ok) {
			return fail(response.status, {
				action: 'updateProduto',
				error: await getApiError(response, 'Não foi possível atualizar o produto.'),
				fieldValues: { nome, sku, unidadeMedida, clienteId: toStringValue(clienteIdRaw) }
			});
		}

		return { success: true, action: 'updateProduto' };
	},

	deleteProduto: async ({ request, fetch }) => {
		const formData = await request.formData();
		const produtoIdRaw = formData.get('produtoId');

		let produtoId = '';
		try {
			produtoId = parseRequiredId(produtoIdRaw, 'Produto inválido para exclusão.');
		} catch (error) {
			return fail(400, {
				action: 'deleteProduto',
				error: error instanceof Error ? error.message : 'Produto inválido para exclusão.'
			});
		}

		const response = await fetch(`${PRODUTOS_API_URL}/${produtoId}`, {
			method: 'DELETE'
		});

		if (!response.ok) {
			return fail(response.status, {
				action: 'deleteProduto',
				error: await getApiError(response, 'Não foi possível excluir o produto.')
			});
		}

		return { success: true, action: 'deleteProduto' };
	},

	updateLote: async ({ request, fetch }) => {
		const formData = await request.formData();
		const epcTag = toStringValue(formData.get('epcTag'));
		const produtoAssocRaw = formData.get('produtoAssocJson');

		if (!epcTag) {
			return fail(400, {
				action: 'updateLote',
				error: 'Lote inválido para atualização.'
			});
		}

		let produtoAssoc = [];
		try {
			produtoAssoc = parseProdutoAssoc(produtoAssocRaw);
		} catch (error) {
			return fail(400, {
				action: 'updateLote',
				error: error instanceof Error ? error.message : 'Dados de produtos do lote inválidos.',
				fieldValues: {
					loteProdutoTipoIds: produtoAssocRaw,
					editingLoteEpcTag: epcTag
				}
			});
		}

		const response = await fetch(`${LOTES_API_URL}/${epcTag}`, {
			method: 'PUT',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({
				produto_assoc: produtoAssoc
			})
		});

		if (!response.ok) {
			return fail(response.status, {
				action: 'updateLote',
				error: await getApiError(response, 'Não foi possível atualizar o lote.')
			});
		}

		return { success: true, action: 'updateLote' };
	},

	moveLote: async ({ request, fetch }) => {
		const formData = await request.formData();
		const epcTag = toStringValue(formData.get('epcTag'));
		const camaraIdRaw = formData.get('camaraId');

		if (!epcTag) {
			return fail(400, {
				action: 'moveLote',
				error: 'Lote inválido para movimentação.'
			});
		}

		let camaraId = '';
		try {
			camaraId = parseRequiredId(camaraIdRaw, 'Selecione uma câmara de destino válida.');
		} catch (error) {
			return fail(400, {
				action: 'moveLote',
				error: error instanceof Error ? error.message : 'Selecione uma câmara de destino válida.'
			});
		}

		const response = await fetch(`${LOTES_API_URL}/${epcTag}/movimentar`, {
			method: 'POST',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({
				camara_id: camaraId
			})
		});

		if (!response.ok) {
			return fail(response.status, {
				action: 'moveLote',
				error: await getApiError(response, 'Não foi possível movimentar o lote.')
			});
		}

		return { success: true, action: 'moveLote' };
	}
};
