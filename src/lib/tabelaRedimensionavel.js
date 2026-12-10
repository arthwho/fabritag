/**
 * Colunas redimensionáveis, como em planilhas, para qualquer <table>.
 *
 * Uso com o attachment do Svelte 5 (passa pelos componentes do Flowbite, que
 * repassam as props restantes ao <table>):
 *
 *     <TableSearch {@attach colunasRedimensionaveis()} ...>
 *
 * Ao montar, as colunas recebem a largura natural limitada a [min, max] e as
 * mais largas são estreitadas até a tabela caber no container. O texto que não
 * cabe termina em "…" (estilo `.tabela-redimensionavel` em app.css) e o valor
 * completo aparece no tooltip. Arrastar a borda direita de um cabeçalho altera
 * a largura da coluna; a tabela cresce e o container rola na horizontal.
 */

export const LARGURA_MINIMA_COLUNA = 80;
export const LARGURA_MAXIMA_COLUNA = 480;

/**
 * @param {{min?: number, max?: number}} [limites] - Largura mínima e máxima de cada coluna, em px.
 * @returns {(table: HTMLTableElement) => () => void} Attachment do Svelte.
 */
export function colunasRedimensionaveis({
	min = LARGURA_MINIMA_COLUNA,
	max = LARGURA_MAXIMA_COLUNA
} = {}) {
	return (table) => {
		table.classList.add('tabela-redimensionavel');
		table.addEventListener('mouseover', mostrarTextoCortado);

		// Uma tabela montada escondida (aba inativa) tem largura 0: espera ficar visível.
		const observer = new ResizeObserver(() => {
			if (table.offsetWidth === 0) return;
			observer.disconnect();
			fixarLarguras(table, min, max);
			adicionarAlcas(table, min, max);
		});
		observer.observe(table);

		return () => {
			observer.disconnect();
			table.removeEventListener('mouseover', mostrarTextoCortado);
		};
	};
}

/**
 * Troca o layout automático pelo fixo, partindo das larguras naturais.
 *
 * @param {HTMLTableElement} table
 * @param {number} min
 * @param {number} max
 */
function fixarLarguras(table, min, max) {
	const cabecalhos = cabecalhosDe(table);
	const disponivel = table.parentElement?.clientWidth ?? table.offsetWidth;
	const naturais = cabecalhos.map((th) => limitar(th.offsetWidth, min, max));
	const teto = tetoParaCaber(naturais, disponivel);

	cabecalhos.forEach((th, i) => {
		th.style.width = `${Math.max(min, Math.min(naturais[i], teto))}px`;
	});
	table.style.tableLayout = 'fixed';
	atualizarLarguraTabela(table);
}

/**
 * Maior largura comum que, aplicada só às colunas mais largas, faz a soma caber
 * em `disponivel`. Assim os IDs longos encolhem antes das colunas curtas.
 *
 * @param {number[]} larguras
 * @param {number} disponivel
 * @returns {number} Teto de largura; Infinity quando tudo já cabe.
 */
function tetoParaCaber(larguras, disponivel) {
	const total = larguras.reduce((soma, largura) => soma + largura, 0);
	if (total <= disponivel) return Infinity;

	const crescentes = [...larguras].sort((a, b) => a - b);
	let somaMenores = 0;
	for (let i = 0; i < crescentes.length; i++) {
		const colunasRestantes = crescentes.length - i;
		const teto = (disponivel - somaMenores) / colunasRestantes;
		if (teto <= crescentes[i]) return teto;
		somaMenores += crescentes[i];
	}
	return Infinity;
}

/**
 * @param {HTMLTableElement} table
 * @param {number} min
 * @param {number} max
 */
function adicionarAlcas(table, min, max) {
	for (const th of cabecalhosDe(table)) {
		const alca = document.createElement('span');
		alca.className = 'alca-redimensionar';
		alca.setAttribute('aria-hidden', 'true');
		alca.addEventListener('pointerdown', (evento) => arrastarAlca(evento, table, th, min, max));
		alca.addEventListener('click', (evento) => evento.stopPropagation());
		th.append(alca);
	}
}

/**
 * @param {PointerEvent} evento
 * @param {HTMLTableElement} table
 * @param {HTMLTableCellElement} th
 * @param {number} min
 * @param {number} max
 */
function arrastarAlca(evento, table, th, min, max) {
	evento.preventDefault();
	const alca = /** @type {HTMLElement} */ (evento.currentTarget);
	const inicioX = evento.clientX;
	const larguraInicial = th.offsetWidth;

	/** @param {PointerEvent} movimento */
	const redimensionar = (movimento) => {
		th.style.width = `${limitar(larguraInicial + movimento.clientX - inicioX, min, max)}px`;
		atualizarLarguraTabela(table);
	};
	const soltar = () => {
		alca.removeEventListener('pointermove', redimensionar);
		document.body.classList.remove('redimensionando-coluna');
	};

	alca.setPointerCapture(evento.pointerId);
	alca.addEventListener('pointermove', redimensionar);
	alca.addEventListener('lostpointercapture', soltar, { once: true });
	document.body.classList.add('redimensionando-coluna');
}

/** @param {HTMLTableElement} table */
function atualizarLarguraTabela(table) {
	const total = cabecalhosDe(table).reduce((soma, th) => soma + parseFloat(th.style.width), 0);
	table.style.width = `${total}px`;
}

/**
 * Mostra o valor completo de uma célula cortada no tooltip nativo.
 *
 * @param {MouseEvent} evento
 */
function mostrarTextoCortado(evento) {
	const celula = /** @type {HTMLElement} */ (evento.target)?.closest?.('td, th');
	if (!celula) return;
	const cortada = celula.scrollWidth > celula.clientWidth;
	if (cortada) celula.title = celula.textContent?.trim() ?? '';
	else celula.removeAttribute('title');
}

/**
 * @param {HTMLTableElement} table
 * @returns {HTMLTableCellElement[]}
 */
function cabecalhosDe(table) {
	return Array.from(table.tHead?.rows[0]?.cells ?? []);
}

/**
 * @param {number} valor
 * @param {number} min
 * @param {number} max
 */
function limitar(valor, min, max) {
	return Math.min(max, Math.max(min, valor));
}
