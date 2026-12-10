"""Confere que demanda_semanal.py reproduz a previsão e os parâmetros do notebook 02.

Recalcula a previsão da semana de 05/12/2011 a partir do mesmo arquivo diário
usado no notebook, com o modelo salvo, e compara com previsoes_proxima_semana.csv
e parametros_estoque_proxima_semana.csv. Deve ser rodado sempre que o notebook
ou demanda_semanal.py mudarem.

Uso: .venv\\Scripts\\python.exe docs/ml/teste_paridade_previsao.py
"""
import json
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

import demanda_semanal as ds

ML = Path(__file__).resolve().parent
WEEKLY = ML / "model_output" / "weekly"
DATA_REFERENCIA = "2011-12-05"
TOLERANCIA = 1e-6


def main():
    diario = pd.read_csv(ML / "online_retail_output" / "demanda_diaria_sku.csv.gz",
                         usecols=["event_date", "sku", "demanda_saida"])
    diario["event_date"] = pd.to_datetime(diario["event_date"]).dt.normalize()
    diario["sku"] = diario["sku"].astype("string").str.strip()
    diario = diario.groupby(["event_date", "sku"], as_index=False)["demanda_saida"].sum()

    painel = ds.montar_painel_semanal(diario, ds.ultimo_domingo_completo(pd.Timestamp(DATA_REFERENCIA)))
    artefato = joblib.load(WEEKLY / "modelo_selecionado.joblib")
    previsao = ds.prever_proxima_semana(painel, artefato)

    esperado = pd.read_csv(WEEKLY / "previsoes_proxima_semana.csv", dtype={"sku": "string"})
    comparado = esperado.merge(previsao, on="sku", how="outer", indicator=True)
    falhas = []
    if not comparado["_merge"].eq("both").all():
        falhas.append(f"séries diferentes: {comparado['_merge'].value_counts().to_dict()}")
    if not comparado["week_start"].dt.strftime("%Y-%m-%d").eq(comparado["forecast_week_start"]).all():
        falhas.append("semana prevista diferente")
    if not comparado["inativo"].eq(comparado["inactive_rule_applied"]).all():
        falhas.append("regra de inatividade diferente")
    diff_previsao = (comparado["predicted_demand"] - comparado["previsto"]).abs().max()
    if diff_previsao > TOLERANCIA:
        falhas.append(f"previsão difere em até {diff_previsao}")

    politica = json.loads((WEEKLY / "politica" / "politica_adotada.json").read_text(encoding="utf-8"))
    erro = pd.read_csv(WEEKLY / "politica" / "erro_previsao_sku.csv", dtype={"sku": "string"})
    alvo = comparado[["sku"]].merge(erro[["sku", "demand_segment"]], on="sku", how="left")
    sigma = ds.sigma_seguranca(erro, alvo, comparado["previsto"], politica["sigma"])
    parametros = ds.parametros_estoque(
        comparado["previsto"].to_numpy(), sigma.to_numpy(), comparado["inactive_rule_applied"].to_numpy(),
        politica["nivel_servico"], politica["lead_time_semanas"], politica["revisao_semanas"],
    )
    esperado_param = pd.read_csv(WEEKLY / "politica" / "parametros_estoque_proxima_semana.csv",
                                 dtype={"sku": "string"}).set_index("sku").loc[comparado["sku"]]
    diff_param = np.abs(esperado_param[parametros.columns].to_numpy() - parametros.to_numpy()).max()
    if diff_param > TOLERANCIA:
        falhas.append(f"parâmetros de estoque diferem em até {diff_param}")

    print(f"Séries: {len(comparado)} | maior diferença na previsão: {diff_previsao:.2e} "
          f"| nos parâmetros: {diff_param:.2e}")
    if falhas:
        print("FALHOU: " + "; ".join(falhas))
        sys.exit(1)
    print("OK: a rotina semanal reproduz o notebook.")


if __name__ == "__main__":
    main()
