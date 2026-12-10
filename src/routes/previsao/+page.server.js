import { backendUrl } from '$lib/server/backend-api';

const ITENS_POR_PAGINA = 50;
const STATUS_FILTRAVEIS = new Set(['REPOR', 'OK', 'INATIVO']);
const PAGE_META = {
	pageTitle: 'Previsão de demanda',
	pageDescription: 'Demanda semanal prevista por produto e sugestão de reposição.'
};

/**
 * Lê página, busca e status da URL.
 *
 * @param {URL} url - URL da requisição.
 * @returns {{pagina: number, busca: string, status: string}} Filtros normalizados.
 */
function readFiltros(url) {
	const pagina = Number.parseInt(url.searchParams.get('pagina') ?? '1', 10);
	const status = String(url.searchParams.get('status') ?? '').toUpperCase();
	return {
		pagina: Number.isFinite(pagina) && pagina > 0 ? pagina : 1,
		busca: String(url.searchParams.get('busca') ?? '').trim(),
		status: STATUS_FILTRAVEIS.has(status) ? status : ''
	};
}

/**
 * Monta a query string aceita por GET /api/previsoes.
 *
 * @param {{pagina: number, busca: string, status: string}} filtros - Filtros da página.
 * @returns {URLSearchParams} limit, offset, busca e status opcionais.
 */
function toApiParams({ pagina, busca, status }) {
	const params = new URLSearchParams({
		limit: String(ITENS_POR_PAGINA),
		offset: String((pagina - 1) * ITENS_POR_PAGINA)
	});
	if (busca) params.set('busca', busca);
	if (status) params.set('status', status);
	return params;
}

/**
 * Carrega o resumo da execução mais recente e uma página de previsões por produto.
 *
 * @type {import('./$types').PageServerLoad}
 */
export async function load({ fetch, url }) {
	const filtros = readFiltros(url);
	const vazio = { ...PAGE_META, ...filtros, itensPorPagina: ITENS_POR_PAGINA, resumo: null, itens: [], total: 0 };

	try {
		const [resumoResponse, listaResponse] = await Promise.all([
			fetch(backendUrl('/api/previsoes/resumo')),
			fetch(backendUrl(`/api/previsoes?${toApiParams(filtros)}`))
		]);
		if (!resumoResponse.ok || !listaResponse.ok) {
			console.error('Failed to fetch previsoes:', resumoResponse.status, listaResponse.status);
			return { ...vazio, error: 'Falha ao carregar a previsão de demanda.' };
		}
		const [resumo, lista] = await Promise.all([resumoResponse.json(), listaResponse.json()]);
		return { ...vazio, resumo, itens: lista.itens ?? [], total: lista.total ?? 0, error: null };
	} catch (error) {
		console.error('Error fetching previsoes:', error);
		return {
			...vazio,
			error: 'Não foi possível conectar ao backend. Verifique se o servidor está rodando.'
		};
	}
}
