"""Funções compartilhadas da previsão semanal de demanda de saída.

A engenharia de atributos reproduz literalmente as células 7 (painel semanal) e
12 (features) do notebook 02_modelagem_demanda_semanal.ipynb. Qualquer mudança
no notebook precisa ser repetida aqui; o script teste_paridade_previsao.py
confirma que as duas versões geram a mesma previsão.
"""
import numpy as np
import pandas as pd
from scipy.stats import norm

LAGS = [1, 2, 4, 8, 13, 26, 52]
ROLLING_WINDOWS = [4, 8, 13, 26]
FEATURE_COLUMNS = (
    [f"lag_{lag}" for lag in LAGS]
    + [f"rolling_mean_{window}" for window in ROLLING_WINDOWS]
    + [f"rolling_std_{window}" for window in ROLLING_WINDOWS]
    + [f"zero_rate_{window}" for window in ROLLING_WINDOWS]
    + [
        "expanding_mean",
        "expanding_std",
        "weeks_observed",
        "weeks_since_demand",
        "week_sin",
        "week_cos",
        "month_sin",
        "month_cos",
        "quarter",
    ]
)
SEGMENTO_SEM_HISTORICO = "cold_start"


def ultimo_domingo_completo(data_referencia: pd.Timestamp) -> pd.Timestamp:
    """Último domingo estritamente anterior à data de referência.

    Rodando na segunda-feira, a semana anterior inteira entra no histórico; o
    próprio dia de referência nunca conta, porque ainda pode receber leituras.
    """
    data = pd.Timestamp(data_referencia).normalize()
    return data - pd.Timedelta(days=data.weekday() + 1)


def montar_painel_semanal(diario: pd.DataFrame, ultimo_domingo: pd.Timestamp) -> pd.DataFrame:
    """Painel denso série × semana (segunda a domingo) até ``ultimo_domingo``.

    ``diario`` tem as colunas event_date, sku e demanda_saida. Cada série começa
    na sua primeira semana com saída; semanas sem saída recebem zero.
    """
    ultima_semana = ultimo_domingo - pd.Timedelta(days=6)
    completo = diario.loc[diario["event_date"].le(ultimo_domingo)].copy()
    completo["week_start"] = completo["event_date"] - pd.to_timedelta(
        completo["event_date"].dt.dayofweek, unit="D"
    )
    semanal = (
        completo.groupby(["sku", "week_start"], as_index=False, observed=True)["demanda_saida"]
        .sum()
        .rename(columns={"demanda_saida": "demanda_semanal"})
    )
    primeira = semanal.groupby("sku", observed=True)["week_start"].min().rename("first_week")
    semanas = pd.date_range(semanal["week_start"].min(), ultima_semana, freq="W-MON", name="week_start")
    indice = pd.MultiIndex.from_product(
        [primeira.index.sort_values(), semanas], names=["sku", "week_start"]
    ).to_frame(index=False)
    painel = indice.merge(primeira.reset_index(), on="sku", how="left", validate="many_to_one")
    painel = painel.loc[painel["week_start"].ge(painel["first_week"])].copy()
    painel = painel.merge(semanal, on=["sku", "week_start"], how="left", validate="one_to_one")
    painel["demanda_semanal"] = painel["demanda_semanal"].fillna(0.0).astype("float64")
    return painel.sort_values(["sku", "week_start"]).reset_index(drop=True)


def weeks_since_previous_demand(values: pd.Series) -> pd.Series:
    raw = values.to_numpy(dtype="float64")
    result = np.full(len(raw), np.nan, dtype="float64")
    last_positive = None
    for index, value in enumerate(raw):
        if last_positive is not None:
            result[index] = index - last_positive
        if np.isfinite(value) and value > 0:
            last_positive = index
    return pd.Series(result, index=values.index)


def add_features(frame: pd.DataFrame) -> pd.DataFrame:
    result = frame.sort_values(["sku", "week_start"]).copy()
    demand_group = result.groupby("sku", observed=True)["demanda_semanal"]
    shifted = demand_group.shift(1)

    for lag in LAGS:
        result[f"lag_{lag}"] = demand_group.shift(lag)
    for window in ROLLING_WINDOWS:
        result[f"rolling_mean_{window}"] = shifted.groupby(result["sku"], observed=True).transform(
            lambda values: values.rolling(window, min_periods=1).mean()
        )
        result[f"rolling_std_{window}"] = shifted.groupby(result["sku"], observed=True).transform(
            lambda values: values.rolling(window, min_periods=1).std(ddof=0)
        )
        zero_indicator = shifted.eq(0).where(shifted.notna())
        result[f"zero_rate_{window}"] = zero_indicator.groupby(
            result["sku"], observed=True
        ).transform(lambda values: values.rolling(window, min_periods=1).mean())

    result["expanding_mean"] = shifted.groupby(result["sku"], observed=True).transform(
        lambda values: values.expanding(min_periods=1).mean()
    )
    result["expanding_std"] = shifted.groupby(result["sku"], observed=True).transform(
        lambda values: values.expanding(min_periods=2).std(ddof=0)
    )
    result["weeks_observed"] = result.groupby("sku", observed=True).cumcount().astype("float64")
    result["weeks_since_demand"] = demand_group.transform(weeks_since_previous_demand)

    iso_week = result["week_start"].dt.isocalendar().week.astype("int64")
    result["week_sin"] = np.sin(2 * np.pi * iso_week / 52.18)
    result["week_cos"] = np.cos(2 * np.pi * iso_week / 52.18)
    result["month_sin"] = np.sin(2 * np.pi * result["week_start"].dt.month / 12)
    result["month_cos"] = np.cos(2 * np.pi * result["week_start"].dt.month / 12)
    result["quarter"] = result["week_start"].dt.quarter.astype("float64")
    return result


def atributos_proxima_semana(painel: pd.DataFrame) -> pd.DataFrame:
    """Uma linha por série com as features da semana seguinte à última do painel."""
    proxima = painel["week_start"].max() + pd.Timedelta(weeks=1)
    futuro = painel.groupby("sku", observed=True, as_index=False).tail(1)[["sku", "first_week"]].copy()
    futuro["week_start"] = proxima
    futuro["demanda_semanal"] = np.nan
    historico = painel[["sku", "week_start", "first_week", "demanda_semanal"]]
    com_atributos = add_features(pd.concat([historico, futuro], ignore_index=True))
    return com_atributos.loc[com_atributos["week_start"].eq(proxima)].reset_index(drop=True)


def inativo(atributos: pd.DataFrame, semanas_inativo: int) -> np.ndarray:
    """Série sem saída em ``semanas_inativo`` semanas completas antes da origem (regra da Etapa 1b)."""
    return atributos["weeks_since_demand"].to_numpy(dtype="float64") - 1 >= semanas_inativo


def prever(artefato: dict, atributos: pd.DataFrame) -> np.ndarray:
    """Aplica o modelo salvo: estimador × fator de calibração, zero para séries inativas."""
    previsao = artefato["estimator"].predict(atributos[artefato["feature_columns"]])
    previsao = np.clip(previsao * artefato["calibration_factor"], 0, None)
    return np.where(inativo(atributos, artefato["inactive_weeks"]), 0.0, previsao)


def prever_proxima_semana(painel: pd.DataFrame, artefato: dict) -> pd.DataFrame:
    """Previsão da semana seguinte ao painel para todas as séries.

    Séries inativas recebem zero sem calcular features: o modelo as zera de
    qualquer forma, e as features de uma série dependem só dela mesma. Isso
    evita processar anos de semanas zeradas de produtos parados.
    Retorna sku, week_start, previsto e inativo.
    """
    proxima = painel["week_start"].max() + pd.Timedelta(weeks=1)
    series = pd.Series(painel["sku"].unique(), name="sku")
    ultima_saida = painel.loc[painel["demanda_semanal"].gt(0)].groupby("sku", observed=True)["week_start"].max()
    semanas_sem_saida = (proxima - series.map(ultima_saida)).dt.days / 7
    # Mesma regra de inativo(): série sem nenhuma saída positiva (NaN) não é inativa.
    inativos = (semanas_sem_saida - 1).ge(artefato["inactive_weeks"]).to_numpy()

    resultado = pd.DataFrame({"sku": series, "week_start": proxima, "previsto": 0.0, "inativo": inativos})
    ativos = set(series[~inativos])
    if ativos:
        atributos = atributos_proxima_semana(painel.loc[painel["sku"].isin(ativos)])
        previsto = pd.Series(prever(artefato, atributos), index=atributos["sku"])
        resultado.loc[~inativos, "previsto"] = resultado.loc[~inativos, "sku"].map(previsto).to_numpy()
    return resultado


def erro_por_sku(historico: pd.DataFrame, modelo: str) -> pd.DataFrame:
    """RMSE do modelo por série e razão RMSE / previsão média (base do estoque de segurança)."""
    erro2 = (historico["demanda_semanal"] - historico[modelo]) ** 2
    rmse = np.sqrt(erro2.groupby(historico["sku"]).mean())
    razao = (rmse / historico.groupby("sku")[modelo].mean()).replace(np.inf, np.nan)
    return pd.DataFrame({"rmse": rmse, "razao_erro": razao}).rename_axis("sku").reset_index()


def sigma_seguranca(erro: pd.DataFrame, alvo: pd.DataFrame, previsao: pd.Series, modo: str) -> pd.Series:
    """Desvio do erro usado no estoque de segurança de cada série de ``alvo``.

    absoluto: RMSE da série. proporcional: max(RMSE, razão × previsão atual),
    porque o erro cresce com o nível da demanda. Séries sem histórico de erro
    usam a mediana do seu segmento de demanda.
    """
    por_sku = erro.set_index("sku")
    sigma = alvo["sku"].map(por_sku["rmse"])
    if modo == "proporcional":
        sigma = np.fmax(sigma, alvo["sku"].map(por_sku["razao_erro"]) * previsao)
    return sigma.fillna(sigma.groupby(alvo["demand_segment"]).transform("median")).fillna(0.0)


def metricas_do_modelo(weekly_dir, modelo: str, nivel_servico: float, sigma: str) -> dict:
    """Métricas de teste do modelo e da política simulada, gravadas junto de cada execução."""
    metricas = pd.read_csv(weekly_dir / "metricas_modelos.csv")
    teste = metricas.loc[metricas["split"].eq("test") & metricas["model"].eq(modelo)].iloc[0]
    politica = pd.read_csv(weekly_dir / "politica" / "resultado_politica.csv")
    simulada = politica.loc[
        politica["model"].eq(modelo)
        & politica["nivel_servico_alvo"].round(2).eq(round(nivel_servico, 2))
        & politica["sigma"].eq(sigma)
    ].iloc[0]
    return {
        "teste_wape_pct": round(float(teste["WAPE_pct"]), 2),
        "teste_vies_pct": round(float(teste["bias_pct"]), 2),
        "politica_atendimento_pct": round(float(simulada["fill_rate_pct"]), 2),
        "politica_cobertura_semanas": round(float(simulada["cobertura_semanas"]), 2),
        "politica_sigma": sigma,
    }


def parametros_estoque(previsao, sigma, inativos, nivel_servico, lead_time, revisao) -> pd.DataFrame:
    """Estoque de segurança, ponto de reposição e nível-alvo (revisão periódica)."""
    protecao = revisao + lead_time
    estoque_seguranca = np.where(inativos, 0.0, norm.ppf(nivel_servico) * sigma * np.sqrt(protecao))
    return pd.DataFrame({
        "estoque_seguranca": estoque_seguranca,
        "ponto_reposicao": np.where(inativos, 0.0, lead_time * previsao + estoque_seguranca),
        "nivel_alvo": np.where(inativos, 0.0, protecao * previsao + estoque_seguranca),
    })
