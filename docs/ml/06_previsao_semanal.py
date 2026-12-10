"""Etapa 5 — previsão semanal a partir das saídas registradas no banco.

Rotina para rodar toda segunda-feira (manualmente, Agendador de Tarefas ou cron):

1. Soma as saídas por produto e dia direto do banco: vendas históricas do
   Online Retail II (online_retail_sale) e saídas lidas pelos sensores (RFID).
   Ajustes, transferências manuais e entradas sintéticas ficam de fora.
2. Monta o painel semanal até o último domingo completo e calcula as mesmas
   features do notebook 02 (ver demanda_semanal.py e teste_paridade_previsao.py).
3. Aplica o modelo salvo (fator de calibração + regra de inatividade), sem treinar.
4. Recalcula estoque de segurança, ponto de reposição e nível-alvo com a política
   adotada na Etapa 3 e grava uma nova execução em PREVISAO_EXECUCAO.

Uso:
    .venv\\Scripts\\python.exe docs/ml/06_previsao_semanal.py [--data-referencia AAAA-MM-DD] [--simular]

--data-referencia: dia em que a rotina "roda" (padrão: hoje). A semana prevista
    é a que começa na segunda-feira seguinte ao último domingo completo.
--simular: calcula e mostra o resumo sem gravar no banco.
"""
import argparse
import json
import sys
from pathlib import Path

import joblib
import pandas as pd

import demanda_semanal as ds

ML = Path(__file__).resolve().parent
WEEKLY = ML / "model_output" / "weekly"
sys.path.insert(0, str(ML.parents[1] / "src" / "lib" / "server"))

from database_manager import get_db_connection, release_db_connection  # noqa: E402
from previsao_db import gravar_execucao  # noqa: E402

ORIGENS_DE_DEMANDA = ("online_retail_sale", "RFID")
# Entradas reais marcam que o produto já existia naquele dia (demanda zero), como as
# devoluções no arquivo diário do notebook. As entradas sintéticas ficam de fora.
ORIGENS_DE_PRESENCA = ("online_retail_return", "RFID")


def main():
    args = parse_args()
    ultimo_domingo = ds.ultimo_domingo_completo(args.data_referencia)
    politica = read_json(WEEKLY / "politica" / "politica_adotada.json")
    artefato = joblib.load(WEEKLY / "modelo_selecionado.joblib")

    diario = fetch_saidas_diarias(ultimo_domingo)
    if diario.empty:
        raise SystemExit(f"Nenhuma saída registrada até {ultimo_domingo.date()}.")
    painel = ds.montar_painel_semanal(diario, ultimo_domingo)
    previsao = ds.prever_proxima_semana(painel, artefato)
    previsao = previsao.join(calcular_parametros(previsao, politica))

    execucao = build_execucao(previsao, politica)
    resumir(previsao, execucao)
    if args.simular:
        print("Simulação: nada foi gravado.")
        return
    execucao_id = gravar_execucao(execucao, build_linhas(previsao))
    print(f"Execução {execucao_id} gravada." if execucao_id else "Execução já existia; nada a fazer.")


def parse_args():
    parser = argparse.ArgumentParser(description="Gera a previsão semanal a partir das saídas do banco.")
    parser.add_argument("--data-referencia", type=pd.Timestamp, default=pd.Timestamp.today().normalize(),
                        help="Dia de execução simulado (AAAA-MM-DD); padrão: hoje.")
    parser.add_argument("--simular", action="store_true", help="Não grava no banco.")
    return parser.parse_args()


def fetch_saidas_diarias(ultimo_domingo):
    """Saídas por produto e dia até ``ultimo_domingo``, no formato do notebook (sku = produto_tipo_id).

    Dias com só entradas reais aparecem com demanda zero, para a série começar
    na primeira movimentação do produto, como no arquivo diário do notebook.
    """
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT m.data_hora::date, mlp.produto_tipo_id::text,
                       SUM(CASE WHEN m.tipo_movimentacao = 'Saída' THEN mlp.quantidade_snapshot ELSE 0 END)
                FROM MOVIMENTACAO_LOTE m
                JOIN MOVIMENTACAO_LOTE_PRODUTO mlp ON mlp.movimentacao_id = m.id
                WHERE ((m.tipo_movimentacao = 'Saída' AND m.origem_evento = ANY(%s))
                       OR (m.tipo_movimentacao = 'Entrada' AND m.origem_evento = ANY(%s)))
                  AND mlp.produto_tipo_id IS NOT NULL
                  AND m.data_hora < %s::date + 1
                GROUP BY 1, 2
                """,
                (list(ORIGENS_DE_DEMANDA), list(ORIGENS_DE_PRESENCA), ultimo_domingo.date()),
            )
            linhas = cur.fetchall()
    finally:
        release_db_connection(conn)
    diario = pd.DataFrame(linhas, columns=["event_date", "sku", "demanda_saida"])
    diario["event_date"] = pd.to_datetime(diario["event_date"])
    diario["sku"] = diario["sku"].astype("string")
    diario["demanda_saida"] = diario["demanda_saida"].astype("float64")
    return diario


def calcular_parametros(previsao, politica):
    """Estoque de segurança, ponto de reposição e nível-alvo com o erro medido na Etapa 3."""
    erro = erro_por_produto()
    alvo = previsao[["sku"]].merge(erro[["sku", "demand_segment"]], on="sku", how="left")
    alvo["demand_segment"] = alvo["demand_segment"].fillna(ds.SEGMENTO_SEM_HISTORICO)
    sigma = ds.sigma_seguranca(erro, alvo, previsao["previsto"], politica["sigma"])
    parametros = ds.parametros_estoque(
        previsao["previsto"].to_numpy(), sigma.to_numpy(), previsao["inativo"].to_numpy(),
        politica["nivel_servico"], politica["lead_time_semanas"], politica["revisao_semanas"],
    )
    parametros["segmento_demanda"] = alvo["demand_segment"].to_numpy()
    return parametros


def erro_por_produto():
    """Erro por SKU da Etapa 3 com o SKU trocado pelo produto_tipo_id do cliente do dataset.

    Produtos fora do dataset (por exemplo, cadastrados pelo RFID) não têm erro
    medido e caem na mediana do segmento cold_start.
    """
    erro = pd.read_csv(WEEKLY / "politica" / "erro_previsao_sku.csv", dtype={"sku": "string"})
    cpf_cnpj = read_json(ML / "online_retail_output" / "manifest.json")["reference_entities"]["cliente"]["cpf_cnpj"]
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT pt.sku, pt.id::text FROM PRODUTO_TIPO pt JOIN CLIENTE c ON c.id = pt.cliente_id "
                "WHERE c.cpf_cnpj = %s",
                (cpf_cnpj,),
            )
            produto_por_sku = dict(cur.fetchall())
    finally:
        release_db_connection(conn)
    erro["sku"] = erro["sku"].map(produto_por_sku)
    return erro.dropna(subset=["sku"])


def build_execucao(previsao, politica):
    semana_inicio = previsao["week_start"].iloc[0]
    return {
        "modelo": politica["modelo"],
        "semana_inicio": semana_inicio.date().isoformat(),
        "semana_fim": (semana_inicio + pd.Timedelta(days=6)).date().isoformat(),
        "gerado_em": pd.Timestamp.now(tz="UTC").isoformat(),
        "nivel_servico": politica["nivel_servico"],
        "lead_time_semanas": politica["lead_time_semanas"],
        "manifesto_sha256": read_json(WEEKLY / "manifest_modelagem.json")["input_sha256"],
        "metricas": {
            **ds.metricas_do_modelo(WEEKLY, politica["modelo"], politica["nivel_servico"], politica["sigma"]),
            "fonte": "banco (" + ", ".join(ORIGENS_DE_DEMANDA) + ")",
        },
    }


def build_linhas(previsao):
    return [
        (row.sku, float(row.previsto), float(row.estoque_seguranca), float(row.ponto_reposicao),
         float(row.nivel_alvo), bool(row.inativo), row.segmento_demanda)
        for row in previsao.itertuples(index=False)
    ]


def resumir(previsao, execucao):
    print(f"Semana prevista: {execucao['semana_inicio']} a {execucao['semana_fim']}")
    print(f"Produtos: {len(previsao)} | inativos: {int(previsao['inativo'].sum())} | "
          f"unidades previstas: {previsao['previsto'].sum():,.0f}")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
