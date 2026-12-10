"""Etapa 3 — converter previsão semanal em política de estoque e simular no teste.

Política de revisão periódica (order-up-to), avaliada separadamente da previsão:
  - revisão semanal (R = 1 semana) e lead time L = 1 semana (receipt_lead_time_days = 7 no manifest da base);
  - nível-alvo S_t = (R + L) * previsão_t + estoque de segurança;
  - estoque de segurança SS = z * sigma * sqrt(R + L), com sigma vindo do RMSE do modelo no SKU
    medido só na validação (inclui o viés do modelo naquele SKU). Variante "absoluto" usa o RMSE;
    "proporcional" escala o erro relativo do SKU pela previsão atual (ver sigma_for);
  - SKU inativo (>= 13 semanas sem saída antes da origem) tem S = 0 e fica fora da reposição;
  - pedido q_t = max(0, S_t - posição de estoque); chega no início da semana t + 1;
  - demanda não atendida é perdida (sem backorder).

Lê só artefatos do notebook 02 (nada é re-treinado) e grava em model_output/weekly/politica/.
Uso: .venv\\Scripts\\python.exe docs/ml/04_politica_estoque.py
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import norm

from demanda_semanal import erro_por_sku, parametros_estoque, sigma_seguranca

ML = Path(__file__).resolve().parent
WEEKLY = ML / "model_output" / "weekly"
OUT = WEEKLY / "politica"
OUT.mkdir(exist_ok=True)

REVIEW_WEEKS = 1
LEAD_TIME_WEEKS = 1
PROTECTION = REVIEW_WEEKS + LEAD_TIME_WEEKS
INACTIVE_WEEKS = 13
SERVICE_LEVELS = [0.90, 0.95, 0.98]
MAIN_SERVICE_LEVEL = 0.95
SIGMA_MODES = ["absoluto", "proporcional"]
MAIN_SIGMA_MODE = "proporcional"
MODELS = ["random_forest_calibrated", "moving_average_4", "random_forest"]

val = pd.read_csv(WEEKLY / "previsoes_validacao.csv.gz", parse_dates=["week_start"])
test = pd.read_csv(WEEKLY / "previsoes_teste.csv.gz", parse_dates=["week_start"])
test = test.sort_values(["sku", "week_start"]).reset_index(drop=True)
weeks = np.sort(test["week_start"].unique())

# Inatividade na origem de cada semana de teste (mesma regra do notebook 02).
daily = pd.read_csv(ML / "online_retail_output" / "demanda_diaria_sku.csv.gz",
                    usecols=["event_date", "sku", "demanda_saida"], parse_dates=["event_date"],
                    dtype={"sku": "string"})
daily = daily.loc[daily["demanda_saida"] > 0]
daily["week_start"] = daily["event_date"] - pd.to_timedelta(daily["event_date"].dt.dayofweek, unit="D")
sale_weeks = daily[["sku", "week_start"]].drop_duplicates()
test["sku"] = test["sku"].astype("string")
val["sku"] = val["sku"].astype("string")
recent = sale_weeks.merge(test[["sku", "week_start"]].rename(columns={"week_start": "origin"}), on="sku")
recent = recent.loc[(recent["week_start"] < recent["origin"])
                    & (recent["week_start"] >= recent["origin"] - pd.Timedelta(weeks=INACTIVE_WEEKS))]
active_keys = set(zip(recent["sku"], recent["origin"]))
test["inactive"] = [(s, w) not in active_keys for s, w in zip(test["sku"], test["week_start"])]


def sigma_for(history: pd.DataFrame, target: pd.DataFrame, model: str, forecast: pd.Series, mode: str) -> pd.Series:
    """Desvio do erro por SKU medido em `history` (ver demanda_semanal.sigma_seguranca).

    A validação é baixa temporada e o erro cresce com o nível da demanda, por isso a
    variante proporcional escala o erro relativo do SKU pela previsão atual.
    """
    return sigma_seguranca(erro_por_sku(history, model), target, forecast, mode)


def simulate(model: str, service_level: float, sigma_mode: str) -> pd.DataFrame:
    z = norm.ppf(service_level)
    sigma = sigma_for(val, test, model, test[model].clip(lower=0), sigma_mode)
    frame = test[["sku", "week_start", "demanda_semanal", "demand_segment", "turnover_segment", "inactive"]].copy()
    frame["forecast"] = test[model].clip(lower=0)
    frame["safety_stock"] = np.where(frame["inactive"], 0.0, z * sigma * np.sqrt(PROTECTION))
    frame["target_level"] = np.where(frame["inactive"], 0.0,
                                     PROTECTION * frame["forecast"] + frame["safety_stock"])
    frame["reorder_point"] = np.where(frame["inactive"], 0.0,
                                      LEAD_TIME_WEEKS * frame["forecast"] + frame["safety_stock"])

    # SKUs novos entram no meio do teste: semanas antes da primeira aparição ficam com nível e demanda 0.
    level = frame.pivot(index="sku", columns="week_start", values="target_level").reindex(columns=weeks).fillna(0.0)
    demand = frame.pivot(index="sku", columns="week_start", values="demanda_semanal").reindex(columns=weeks)
    present = demand.notna().to_numpy()
    skus = level.index
    level, demand = level.to_numpy(), demand.fillna(0.0).to_numpy(dtype="float64")
    n_sku = len(skus)
    on_hand = np.zeros_like(level)
    served = np.zeros_like(level)
    end = np.zeros_like(level)
    orders = np.zeros_like(level)
    stock = level[:, 0].copy()  # partida: estoque no nível-alvo da primeira semana
    arriving = np.zeros(n_sku)
    for t in range(len(weeks)):
        stock = stock + arriving
        on_hand[:, t] = stock
        orders[:, t] = np.maximum(0.0, level[:, t] - stock)  # sem pedido em trânsito na revisão (L = R)
        served[:, t] = np.minimum(stock, demand[:, t])
        stock = stock - served[:, t]
        end[:, t] = stock
        arriving = orders[:, t]
    grid = pd.DataFrame({
        "sku": np.repeat(skus.to_numpy(), len(weeks)),
        "week_start": np.tile(weeks, n_sku),
        "on_hand_start": on_hand.ravel(),
        "served": served.ravel(),
        "lost_sales": (demand - served).ravel(),
        "on_hand_end": end.ravel(),
        "order_qty": orders.ravel(),
    })[present.ravel()]
    frame = frame.merge(grid, on=["sku", "week_start"], how="left", validate="one_to_one")
    frame["avg_stock"] = (frame["on_hand_start"] + frame["on_hand_end"]) / 2
    frame["model"] = model
    frame["service_level_target"] = service_level
    frame["sigma_mode"] = sigma_mode
    return frame


def summary(frame: pd.DataFrame) -> dict:
    demand_weeks = frame["demanda_semanal"] > 0
    total = frame["demanda_semanal"].sum()
    return {
        "demanda_total": total,
        "atendida": frame["served"].sum(),
        "vendas_perdidas": frame["lost_sales"].sum(),
        "fill_rate_pct": 100 * frame["served"].sum() / total,
        "semanas_sem_ruptura_pct": 100 * (frame.loc[demand_weeks, "lost_sales"] <= 1e-9).mean(),
        "estoque_medio_unid": frame.groupby("week_start")["avg_stock"].sum().mean(),
        "cobertura_semanas": frame["avg_stock"].sum() / total,
        "estoque_seguranca_medio": frame.groupby("week_start")["safety_stock"].sum().mean(),
        "pedidos": int((frame["order_qty"] > 0).sum()),
        "unidades_pedidas": frame["order_qty"].sum(),
    }


runs = {(m, s, k): simulate(m, s, k) for m in MODELS for s in SERVICE_LEVELS for k in SIGMA_MODES}

results = pd.DataFrame([{"model": m, "nivel_servico_alvo": s, "sigma": k, **summary(f)}
                        for (m, s, k), f in runs.items()])
results.to_csv(OUT / "resultado_politica.csv", index=False)

main = pd.concat([runs[(m, MAIN_SERVICE_LEVEL, k)] for m in MODELS for k in SIGMA_MODES], ignore_index=True)
by_segment = pd.DataFrame([
    {"dimensao": dim, "grupo": g, "model": m, "sigma": k, **summary(f)}
    for dim in ["demand_segment", "turnover_segment"]
    for (g, m, k), f in main.groupby([dim, "model", "sigma_mode"])
])
# Quanto da perda vem de picos (demanda > 2x o nível-alvo), que nenhuma política normal cobre.
spikes = pd.DataFrame([
    {"model": m, "sigma": k,
     "linhas_pico_pct": 100 * (f["demanda_semanal"] > 2 * f["target_level"]).mean(),
     "perdas_em_picos_pct": 100 * f.loc[f["demanda_semanal"] > 2 * f["target_level"], "lost_sales"].sum()
     / f["lost_sales"].sum(),
     "perdas_top1pct_linhas_pct": 100 * f["lost_sales"].nlargest(len(f) // 100).sum() / f["lost_sales"].sum(),
     "fill_rate_sem_picos_pct": 100 * f.loc[f["demanda_semanal"] <= 2 * f["target_level"], "served"].sum()
     / f.loc[f["demanda_semanal"] <= 2 * f["target_level"], "demanda_semanal"].sum()}
    for (m, k), f in main.groupby(["model", "sigma_mode"])
])
spikes.to_csv(OUT / "perdas_em_picos.csv", index=False)
by_segment.to_csv(OUT / "resultado_politica_segmentos.csv", index=False)
main.to_csv(OUT / "simulacao_sku_semana.csv.gz", index=False, compression="gzip")

# Parâmetros recomendados para a próxima semana (modelo promovido). O pedido depende
# do saldo real no Fabritag e é calculado na integração (Etapa 5), não aqui.
nxt = pd.read_csv(WEEKLY / "previsoes_proxima_semana.csv", dtype={"sku": "string"})
model = nxt["model"].iloc[0]
both = pd.concat([val, test], ignore_index=True)
erro_sku = erro_por_sku(both, model)
sigma = sigma_seguranca(erro_sku, nxt, nxt["predicted_demand"], MAIN_SIGMA_MODE)
nxt["sigma_erro"] = sigma
nxt[["estoque_seguranca", "ponto_reposicao", "nivel_alvo"]] = parametros_estoque(
    nxt["predicted_demand"].to_numpy(), sigma.to_numpy(), nxt["inactive_rule_applied"].astype(bool).to_numpy(),
    MAIN_SERVICE_LEVEL, LEAD_TIME_WEEKS, REVIEW_WEEKS,
).to_numpy()
nxt["nivel_servico_alvo"] = MAIN_SERVICE_LEVEL
nxt["lead_time_semanas"] = LEAD_TIME_WEEKS
nxt.to_csv(OUT / "parametros_estoque_proxima_semana.csv", index=False)

# Erro por SKU e segmento: usados pela rotina semanal (06_previsao_semanal.py) para
# recalcular o estoque de segurança sem reabrir os artefatos de validação e teste.
politica_semanal = erro_sku.merge(nxt[["sku", "demand_segment"]], on="sku", how="right")
politica_semanal.to_csv(OUT / "erro_previsao_sku.csv", index=False)
(OUT / "politica_adotada.json").write_text(json.dumps({
    "modelo": model,
    "nivel_servico": MAIN_SERVICE_LEVEL,
    "lead_time_semanas": LEAD_TIME_WEEKS,
    "revisao_semanas": REVIEW_WEEKS,
    "sigma": MAIN_SIGMA_MODE,
}, indent=2), encoding="utf-8")

pd.set_option("display.width", 220, "display.max_columns", 20, "display.float_format", "{:,.1f}".format)
print(f"SKU-semanas inativas no teste: {test['inactive'].sum()} de {len(test)}")
print("\n=== POLÍTICA (teste, 12 semanas)\n",
      results[["model", "nivel_servico_alvo", "sigma", "fill_rate_pct", "semanas_sem_ruptura_pct",
               "estoque_medio_unid", "cobertura_semanas", "vendas_perdidas", "pedidos"]])
print(f"\n=== POR SEGMENTO (nível {MAIN_SERVICE_LEVEL}, sigma {MAIN_SIGMA_MODE})\n",
      by_segment.loc[by_segment["sigma"].eq(MAIN_SIGMA_MODE),
                     ["dimensao", "grupo", "model", "fill_rate_pct", "semanas_sem_ruptura_pct",
                      "cobertura_semanas", "vendas_perdidas"]])
print("\n=== PERDAS EM PICOS\n", spikes)
print("\n=== PRÓXIMA SEMANA\n", nxt[["estoque_seguranca", "ponto_reposicao", "nivel_alvo"]].sum())
