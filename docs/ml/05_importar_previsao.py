"""Etapa 5 — importa a previsão do notebook e os parâmetros de estoque para o PostgreSQL.

Lê os artefatos já gerados (notebook 02 e 04_politica_estoque.py) e grava uma
nova execução em PREVISAO_EXECUCAO / PREVISAO_DEMANDA_PRODUTO em uma única
transação. Nenhum modelo é carregado ou treinado. Reimportar a mesma execução
(mesmo modelo, semana e data de geração) não duplica nada. Para gerar uma
previsão nova a partir das saídas do banco, use 06_previsao_semanal.py.

Uso: .venv\\Scripts\\python.exe docs/ml/05_importar_previsao.py
Conexão: variáveis DB_HOST, DB_PORT, DB_NAME, DB_USER e DB_PASS (as mesmas da API).
"""
import json
import sys
from pathlib import Path

import pandas as pd

from demanda_semanal import metricas_do_modelo

ML = Path(__file__).resolve().parent
WEEKLY = ML / "model_output" / "weekly"
sys.path.insert(0, str(ML.parents[1] / "src" / "lib" / "server"))

from database_manager import get_db_connection, release_db_connection  # noqa: E402
from previsao_db import gravar_execucao  # noqa: E402

PARAMETROS_CSV = WEEKLY / "politica" / "parametros_estoque_proxima_semana.csv"
POLITICA_JSON = WEEKLY / "politica" / "politica_adotada.json"
MANIFESTO_DADOS = ML / "online_retail_output" / "manifest.json"
MANIFESTO_MODELO = WEEKLY / "manifest_modelagem.json"


def main():
    parametros = pd.read_csv(PARAMETROS_CSV, dtype={"sku": "string"})
    execucao = build_execucao(parametros)
    produto_por_sku = fetch_produto_ids(cpf_cnpj_dataset())
    linhas, sem_produto = build_linhas(parametros, produto_por_sku)

    execucao_id = gravar_execucao(execucao, linhas)
    if execucao_id is None:
        print("Execução já importada; nada a fazer.")
        return
    print(f"Execução {execucao_id} importada: {len(linhas)} produtos, semana "
          f"{execucao['semana_inicio']} a {execucao['semana_fim']}.")
    if sem_produto:
        print(f"Aviso: {len(sem_produto)} SKUs sem produto cadastrado foram ignorados: {sem_produto[:10]}")


def build_execucao(parametros):
    """Reúne os metadados da execução: modelo, semana, política e métricas de teste."""
    unicos = parametros[["model", "forecast_week_start", "forecast_week_end", "generated_at_utc",
                         "nivel_servico_alvo", "lead_time_semanas"]].drop_duplicates()
    if len(unicos) != 1:
        raise ValueError("O arquivo de parâmetros mistura mais de uma execução")
    meta = unicos.iloc[0]
    politica = read_json(POLITICA_JSON)
    return {
        "modelo": meta["model"],
        "semana_inicio": meta["forecast_week_start"],
        "semana_fim": meta["forecast_week_end"],
        "gerado_em": meta["generated_at_utc"],
        "nivel_servico": float(meta["nivel_servico_alvo"]),
        "lead_time_semanas": int(meta["lead_time_semanas"]),
        "manifesto_sha256": read_json(MANIFESTO_MODELO)["input_sha256"],
        "metricas": metricas_do_modelo(WEEKLY, meta["model"], float(meta["nivel_servico_alvo"]),
                                       politica["sigma"]),
    }


def cpf_cnpj_dataset():
    """Identificador do cliente que agrupa os produtos do Online Retail II no banco."""
    return read_json(MANIFESTO_DADOS)["reference_entities"]["cliente"]["cpf_cnpj"]


def fetch_produto_ids(cpf_cnpj_cliente):
    """Mapa SKU → produto_tipo_id dos produtos do cliente informado."""
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT pt.sku, pt.id FROM PRODUTO_TIPO pt JOIN CLIENTE c ON c.id = pt.cliente_id "
                "WHERE c.cpf_cnpj = %s",
                (cpf_cnpj_cliente,),
            )
            return {sku: str(produto_id) for sku, produto_id in cur.fetchall()}
    finally:
        release_db_connection(conn)


def build_linhas(parametros, produto_por_sku):
    linhas, sem_produto = [], []
    for item in parametros.itertuples(index=False):
        produto_id = produto_por_sku.get(item.sku)
        if produto_id is None:
            sem_produto.append(item.sku)
            continue
        linhas.append((
            produto_id, float(item.predicted_demand), float(item.estoque_seguranca),
            float(item.ponto_reposicao), float(item.nivel_alvo), bool(item.inactive_rule_applied),
            item.demand_segment,
        ))
    return linhas, sem_produto


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
