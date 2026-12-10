import { backendUrl } from '$lib/server/backend-api';

/**
 * Normaliza texto para busca sem acentos e sem diferenciar maiúsculas.
 *
 * @param {unknown} str - Texto de origem.
 * @returns {string} Texto normalizado.
 */
const normalizeText = (str) =>
	String(str || '')
		.toLowerCase()
		.normalize('NFD')
		.replace(/[\u0300-\u036f]/g, '');

/**
 * Converte timestamp textual do backend em Date local.
 *
 * @param {unknown} value - Data no formato "YYYY-MM-DD HH:mm:ss".
 * @returns {Date|null} Data convertida ou null quando inválida.
 */
const parseMovimentacaoDate = (value) => {
	if (!value) return null;
	const [datePart, timePart = '00:00:00'] = String(value).split(' ');
	const [year, month, day] = datePart.split('-').map(Number);
	const [hour, minute, second] = timePart.split(':').map(Number);

	if (!year || !month || !day) return null;
	return new Date(year, month - 1, day, hour || 0, minute || 0, second || 0);
};

/**
 * Enriquece movimentações do dashboard com campos auxiliares de UI.
 *
 * @param {object|null} dashboardData - Payload retornado pela API Flask.
 * @returns {object} Payload com date_timestamp e search_index nas movimentações.
 */
function enrichMovimentacoes(dashboardData) {
	const baseMovimentacoes = Array.isArray(dashboardData?.ultimas_movimentacoes)
		? dashboardData.ultimas_movimentacoes
		: [];

	const ultimasMovimentacoes = baseMovimentacoes.map((item) => {
		const date = parseMovimentacaoDate(item?.data);
		const searchIndex = normalizeText(
			[item?.produto, item?.camara, item?.movimentacao, item?.data].filter(Boolean).join(' ')
		);

		return {
			...item,
			date_timestamp: date ? date.getTime() : null,
			search_index: searchIndex
		};
	});

	return {
		...dashboardData,
		ultimas_movimentacoes: ultimasMovimentacoes
	};
}

/**
 * Carrega os dados do dashboard e o resumo da previsão de demanda.
 *
 * @type {import('./$types').PageServerLoad}
 */
export async function load({ fetch }) {
	const [dashboardData, previsaoResumo] = await Promise.all([
		loadDashboard(fetch),
		fetchPrevisaoResumo(fetch)
	]);
	return { ...dashboardData, previsaoResumo };
}

/**
 * Busca o resumo da previsão; uma falha não impede o dashboard de carregar.
 *
 * @param {typeof fetch} fetch - Fetch server-side do SvelteKit.
 * @returns {Promise<object|null>} Resumo da execução mais recente ou null.
 */
async function fetchPrevisaoResumo(fetch) {
	try {
		const response = await fetch(backendUrl('/api/previsoes/resumo'));
		return response.ok ? await response.json() : null;
	} catch (error) {
		console.error('Error fetching previsao resumo:', error);
		return null;
	}
}

/**
 * Carrega os indicadores e as últimas movimentações do dashboard.
 *
 * @param {typeof fetch} fetch - Fetch server-side do SvelteKit.
 */
async function loadDashboard(fetch) {
	try {
		const response = await fetch(backendUrl('/api/dashboard'));
		if (response.ok) {
			const dashboardData = await response.json();
			return {
				pageTitle: 'Monitoramento de Produção',
				pageDescription: 'Visão em tempo real do fluxo de itens e análise de eficiência da linha.',
				dashboard: enrichMovimentacoes(dashboardData),
				error: null
			};
		}
		// Se a resposta não for OK, repassa o erro para a página
		const errorText = await response.text();
		console.error(
			'Failed to fetch dashboard data:',
			response.status,
			response.statusText,
			errorText
		);
		return {
			pageTitle: 'Monitoramento de Produção',
			pageDescription: 'Visão em tempo real do fluxo de itens e análise de eficiência da linha.',
			dashboard: null,
			error: `Falha ao carregar os dados do dashboard: ${response.statusText}`
		};
	} catch (error) {
		console.error('Error fetching dashboard data:', error);
		return {
			pageTitle: 'Monitoramento de Produção',
			pageDescription: 'Visão em tempo real do fluxo de itens e análise de eficiência da linha.',
			dashboard: null,
			error: 'Não foi possível conectar ao backend. Verifique se o servidor está rodando.'
		};
	}
}
