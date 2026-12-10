"""Etapa 2 — revisão do experimento semanal.

Lê somente os artefatos exportados pelo notebook 02 (nenhum modelo é re-treinado)
e grava tabelas de diagnóstico em model_output/weekly/revisao/.

Uso: .venv\\Scripts\\python.exe docs/ml/03_revisao_experimento.py
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd

WEEKLY = Path(__file__).resolve().parent / "model_output" / "weekly"
OUT = WEEKLY / "revisao"
OUT.mkdir(exist_ok=True)

META = {"sku", "week_start", "demanda_semanal", "demand_segment", "turnover_segment", "history_bucket"}

pred = pd.read_csv(WEEKLY / "previsoes_teste.csv.gz", parse_dates=["week_start"])
MODELS = [c for c in pred.columns if c not in META]
manifest = json.loads((WEEKLY / "manifest_modelagem.json").read_text(encoding="utf-8"))
backtest = pd.read_csv(WEEKLY / "backtest_origem_movel.csv")


def metrics(y, p):
    y = np.asarray(y, dtype="float64")
    p = np.clip(np.asarray(p, dtype="float64"), 0, None)
    err = y - p
    den = np.abs(y) + np.abs(p)
    smape = np.divide(2 * np.abs(err), den, out=np.zeros_like(err), where=den != 0)
    total = y.sum()
    return {
        "rows": len(y),
        "actual_total": total,
        "MAE": np.abs(err).mean(),
        "RMSE": np.sqrt((err**2).mean()),
        "sMAPE_pct": 100 * smape.mean(),
        "WAPE_pct": 100 * np.abs(err).sum() / total if total else np.nan,
        "bias_pct": 100 * (p.sum() - total) / total if total else np.nan,
    }


def by(frame, keys):
    rows = []
    for key, g in frame.groupby(keys, observed=True):
        for m in MODELS:
            rows.append({**dict(zip(keys, key if isinstance(key, tuple) else (key,))),
                         "model": m, **metrics(g["demanda_semanal"], g[m])})
    return pd.DataFrame(rows)


# 1. Cobertura de SKUs e períodos
sku_total = pred.groupby("sku")["demanda_semanal"].sum()
weeks_per_sku = pred.groupby("sku")["week_start"].nunique()
coverage = pd.Series({
    "skus_fonte": manifest["source_sku_count"],
    "skus_modelados": manifest["sku_count"],
    "skus_excluidos_semana_incompleta": manifest["excluded_sku_count"],
    "skus_no_teste": pred["sku"].nunique(),
    "skus_sem_linha_no_teste": manifest["sku_count"] - pred["sku"].nunique(),
    "semanas_teste": pred["week_start"].nunique(),
    "inicio_teste": pred["week_start"].min().date(),
    "fim_teste": (pred["week_start"].max() + pd.Timedelta(days=6)).date(),
    "skus_com_menos_de_12_semanas_no_teste": int((weeks_per_sku < 12).sum()),
    "skus_com_demanda_zero_no_teste": int((sku_total == 0).sum()),
    "linhas_teste": len(pred),
    "linhas_demanda_zero_pct": round(100 * pred["demanda_semanal"].eq(0).mean(), 2),
})
coverage.to_frame("valor").to_csv(OUT / "cobertura.csv")

# 2. Métricas globais com viés relativo e taxa de "falso positivo" em semanas zeradas
zero = pred["demanda_semanal"].eq(0)
global_rows = []
for m in MODELS:
    row = {"model": m, **metrics(pred["demanda_semanal"], pred[m])}
    row["pred_pos_em_semana_zero_pct"] = 100 * (pred.loc[zero, m] > 0.5).mean()
    row["sMAPE_somente_demanda_pos_pct"] = metrics(pred.loc[~zero, "demanda_semanal"], pred.loc[~zero, m])["sMAPE_pct"]
    global_rows.append(row)
global_metrics = pd.DataFrame(global_rows).sort_values("WAPE_pct")
global_metrics.to_csv(OUT / "metricas_globais_com_vies.csv", index=False)

# 3. Métricas por padrão de demanda, giro e histórico — todos os modelos
segments = pd.concat(
    [by(pred, [dim]).rename(columns={dim: "group_value"}).assign(group_dimension=dim)
     for dim in ["demand_segment", "turnover_segment", "history_bucket"]],
    ignore_index=True,
)
segments.to_csv(OUT / "metricas_segmentos_todos_modelos.csv", index=False)
best_by_segment = (
    segments.sort_values("WAPE_pct")
    .groupby(["group_dimension", "group_value"], as_index=False)
    .first()[["group_dimension", "group_value", "model", "WAPE_pct", "bias_pct"]]
)
best_by_segment.to_csv(OUT / "melhor_modelo_por_segmento.csv", index=False)

# 4. Estabilidade semanal no teste e no backtest
weekly = by(pred, ["week_start"])
weekly.to_csv(OUT / "metricas_semanais_teste.csv", index=False)
stability = (
    weekly.groupby("model")
    .agg(WAPE_media=("WAPE_pct", "mean"), WAPE_desvio=("WAPE_pct", "std"),
         WAPE_min=("WAPE_pct", "min"), WAPE_max=("WAPE_pct", "max"),
         bias_pct_media=("bias_pct", "mean"),
         semanas_subprevistas=("bias_pct", lambda s: int((s < 0).sum())))
    .sort_values("WAPE_media")
)
stability.to_csv(OUT / "estabilidade_semanal_teste.csv")
if "bias_pct" not in backtest:
    backtest["bias_pct"] = 100 * backtest["bias"] / (backtest["MAE"] * backtest["rows"] / (backtest["WAPE_pct"] / 100))

# 5. Outliers: concentração do erro absoluto
conc_rows = []
for m in MODELS:
    abs_err = (pred["demanda_semanal"] - pred[m].clip(lower=0)).abs()
    sku_err = abs_err.groupby(pred["sku"]).sum().sort_values(ascending=False)
    conc_rows.append({
        "model": m,
        "erro_top1pct_linhas_pct": 100 * abs_err.nlargest(int(len(abs_err) * 0.01)).sum() / abs_err.sum(),
        "erro_top1pct_skus_pct": 100 * sku_err.head(int(len(sku_err) * 0.01)).sum() / sku_err.sum(),
        "erro_top10_skus_pct": 100 * sku_err.head(10).sum() / sku_err.sum(),
    })
concentration = pd.DataFrame(conc_rows)
concentration.to_csv(OUT / "concentracao_erro.csv", index=False)
q99 = pred["demanda_semanal"].quantile(0.99)
robust = pd.DataFrame([{"model": m, **metrics(pred.loc[pred["demanda_semanal"] <= q99, "demanda_semanal"],
                                               pred.loc[pred["demanda_semanal"] <= q99, m])} for m in MODELS])
robust.sort_values("WAPE_pct").to_csv(OUT / "metricas_sem_top1pct_demanda.csv", index=False)

# 6. Calibração do modelo selecionado por decil de previsão
selected = manifest["selected_model"] if manifest["selected_model"] in MODELS else "random_forest"
rf_dec = pred.assign(decil=pd.qcut(pred[selected].rank(method="first"), 10, labels=False) + 1)
calibration = rf_dec.groupby("decil").agg(
    previsto_medio=(selected, "mean"), real_medio=("demanda_semanal", "mean"))
calibration["razao_real_previsto"] = calibration["real_medio"] / calibration["previsto_medio"]
calibration.to_csv(OUT / "calibracao_modelo_selecionado.csv")

# 7. SKUs sem demanda no teste
zero_skus = sku_total[sku_total == 0].index
zero_sku_pred = pred.loc[pred["sku"].isin(zero_skus), MODELS].clip(lower=0).sum()
zero_sku_pred.to_frame("unidades_previstas_para_skus_sem_demanda").to_csv(OUT / "skus_sem_demanda_teste.csv")

pd.set_option("display.width", 200, "display.max_columns", 20, "display.float_format", "{:.2f}".format)
for title, table in [
    ("COBERTURA", coverage.to_frame("valor")),
    ("GLOBAL", global_metrics),
    ("MELHOR POR SEGMENTO", best_by_segment),
    ("ESTABILIDADE SEMANAL", stability),
    (f"BACKTEST {manifest['selected_model']}", backtest[["forecast_week_start", "WAPE_pct", "sMAPE_pct", "bias_pct"]]),
    ("CONCENTRACAO", concentration),
    ("SEM TOP 1% DEMANDA", robust.sort_values("WAPE_pct")),
    (f"CALIBRACAO {selected}", calibration),
    ("SKUS SEM DEMANDA", zero_sku_pred.to_frame("unidades")),
]:
    print(f"\n=== {title}\n{table}")
