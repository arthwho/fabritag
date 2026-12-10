/**
 * Rótulos e formatação compartilhados pelas telas que exibem a previsão de demanda.
 */

/** @typedef {'REPOR'|'OK'|'INATIVO'} StatusReposicao */

/**
 * Status de reposição devolvidos pela API, com rótulo e cor do Badge.
 *
 * @type {Record<StatusReposicao, {label: string, color: 'red'|'green'|'gray'}>}
 */
export const STATUS_REPOSICAO = {
	REPOR: { label: 'Repor', color: 'red' },
	OK: { label: 'Em dia', color: 'green' },
	INATIVO: { label: 'Inativo', color: 'gray' }
};

const formatadorUnidades = new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 0 });
const formatadorPercentual = new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 1 });

/**
 * Formata uma quantidade de unidades sem casas decimais.
 *
 * @param {number|null|undefined} valor - Quantidade prevista ou sugerida.
 * @returns {string} Quantidade formatada ou "—" quando ausente.
 */
export function formatUnidades(valor) {
	return valor == null ? '—' : formatadorUnidades.format(valor);
}

/**
 * Formata um percentual com até uma casa decimal.
 *
 * @param {number|null|undefined} valor - Percentual já em escala 0–100.
 * @returns {string} Percentual formatado ou "—" quando ausente.
 */
export function formatPercentual(valor) {
	return valor == null ? '—' : `${formatadorPercentual.format(valor)}%`;
}

/**
 * Converte "YYYY-MM-DD" em "DD/MM/YYYY" sem passar por fuso horário.
 *
 * @param {string} isoDate - Data ISO.
 * @returns {string} Data no formato brasileiro.
 */
export function formatData(isoDate) {
	const [ano, mes, dia] = String(isoDate).slice(0, 10).split('-');
	return `${dia}/${mes}/${ano}`;
}

/**
 * Descreve a semana prevista de uma execução, como "05/12/2011 a 11/12/2011".
 *
 * @param {{semana_inicio: string, semana_fim: string}} execucao - Execução da previsão.
 * @returns {string} Intervalo da semana prevista.
 */
export function formatSemanaPrevista(execucao) {
	return `${formatData(execucao.semana_inicio)} a ${formatData(execucao.semana_fim)}`;
}
