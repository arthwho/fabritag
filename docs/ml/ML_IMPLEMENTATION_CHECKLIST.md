# Checklist de implementação — previsão de demanda

Este arquivo é o ponto de controle do trabalho de machine learning do Fabritag. Ele deve ser atualizado no início e no fim de cada etapa. Apenas uma etapa pode estar marcada como **EM VALIDAÇÃO** ou **EM ANDAMENTO**.

## Estado atual

- Etapa atual: **6 — fechar avaliação do TCC 2**
- Estado: **EM VALIDAÇÃO — texto do TCC atualizado em `output/tcc2/TCC_preenchido.zip`; falta compilar o LaTeX (não há LaTeX nesta máquina) e revisar com o orientador**
- Etapa 5: concluída. Previsão importada, rotina semanal a partir do banco, API e telas implementadas e conferidas no navegador. Falta definir o critério de retreinamento.
- Etapa 4: concluída. A carga foi feita no PostgreSQL nativo (localhost:5432/fabritag) e reconciliada com a origem.
- Etapa 3: concluída, com o `random_forest_calibrated` confirmado. No teste a política atendeu 89,5%, abaixo da meta de 95%.
- Última atualização: **2026-11-08**
- Decisão do usuário (2026-11-04): variante **proporcional** adotada, aceitando ≈6 semanas de cobertura.
- Próxima decisão: compilar o TCC e revisar o texto; definir o gatilho de retreinamento.
- Escopo do TCC 2: a proposta foi ajustada para usar dados reais adaptados (Online Retail II) no lugar do gerador sintético por Poisson.

## Ambiente de processamento

Todo o pipeline roda localmente em CPU no `.venv` (pandas + scikit-learn); não há dependência de GPU nem de nuvem. O Ollama/Qwen instalado não participa da previsão: um LLM não é adequado para regressão em séries tabulares de 4.755 SKUs, e o modelo seria menos preciso, mais lento e não reprodutível. Uso possível e opcional, fora do escopo atual: gerar textos explicativos no dashboard a partir de números já calculados pelo modelo.

Reprodutibilidade: a divergência de versões encontrada na Etapa 2 foi resolvida na Etapa 1b. O notebook foi reexecutado no `.venv` (Python 3.11.0, pandas 2.3.3, scikit-learn 1.9.1, as mesmas versões do `requirements.txt`) em cerca de 19 minutos, sem modo rápido.

Legenda: `[x]` concluído · `[>]` em validação/andamento · `[ ]` não iniciado

## Etapa 0 — preparar a base histórica

- [x] Analisar e limpar o Online Retail II.
- [x] Mapear os dados para produtos, lotes, associações e movimentações do Fabritag.
- [x] Gerar `demanda_diaria_sku.csv.gz` e os arquivos de carga PostgreSQL.
- [x] Gerar e validar `manifest.json`.
- [x] Manter entradas sintéticas fora do alvo de demanda.

Critério de saída: arquivos transformados reproduzíveis e aprovados pelo validador do carregador.

## Etapa 1 — criar o notebook de modelagem semanal

- [x] Fixar o horizonte em **uma semana completa, de segunda-feira a domingo**.
- [x] Definir o alvo como unidades de saída da semana por SKU; SKU é a entidade prevista, não o alvo numérico.
- [x] Excluir a semana final incompleta do treinamento e da avaliação.
- [x] Densificar o calendário semanal por SKU e preencher semanas sem venda com zero.
- [x] Separar treino, validação e teste cronologicamente.
- [x] Criar lags, médias móveis, sazonalidade e histórico acumulado sem usar o futuro.
- [x] Classificar demanda com dados de treino para análise por segmento.
- [x] Comparar último valor, média móvel, sazonal ingênuo, Croston-SBA, Poisson, Random Forest e Gradient Boosting.
- [x] Calcular MAE, RMSE, sMAPE e WAPE.
- [x] Incluir backtest semanal com origem móvel.
- [x] Exportar métricas, previsões, esquema de features, manifesto e modelo selecionado.
- [x] Separar a modelagem do notebook de ETL.
- [x] Configurar o `.venv` e o interpretador padrão do VS Code.
- [x] Executar todas as células localmente com os 4.755 SKUs elegíveis e backtest ativado.
- [x] Registrar o SKU sem semana histórica completa em artefato separado.
- [x] Validar hashes, cobertura, métricas, previsões não negativas e recarga do modelo salvo.

Critério de saída: notebook executado integralmente em ambiente reproduzível local ou Colab, artefatos gerados e modelo escolhido somente pela validação temporal; o teste permanece como avaliação final bloqueada.

Resultado registrado: o Random Forest foi selecionado por WAPE na validação. No teste, ele obteve o menor MAE e WAPE, mas não o menor RMSE nem sMAPE. Esse resultado valida o pipeline, mas não autoriza a promoção do modelo sem a Etapa 2.

## Etapa 2 — revisar o experimento e escolher o modelo

- [x] Conferir cobertura de SKUs e períodos.
- [x] Comparar métricas globais e por padrão de demanda.
- [x] Verificar vieses, outliers e estabilidade no backtest.
- [x] Registrar o modelo promovido e as limitações. **Nenhum modelo promovido** (ver decisão abaixo).
- [x] Decidir se itens com pouco histórico exigem política/modelo separado. **Não exigem modelo separado.**
- [x] Tratar SKUs sem demanda no teste e o conflito entre WAPE e sMAPE antes de promover um modelo. **Regras definidas; aplicação na Etapa 1b.**
- [x] Decidir se o gerador sintético de pedidos por Poisson será implementado como módulo separado ou se a proposta será ajustada para justificar o uso do Online Retail II com reposições artificiais. **A proposta foi ajustada; o gerador não será implementado.**

Critério de saída: modelo aprovado ou decisão documentada de repetir a Etapa 1.

Script reproduzível: `docs/ml/03_revisao_experimento.py`. Ele só lê os artefatos da Etapa 1, não re-treina nada e grava tabelas em `model_output/weekly/revisao/`.

Resultado registrado (teste: 12 semanas, de 2011-09-12 a 2011-12-04):

| Modelo | WAPE | MAE | RMSE | Viés (soma prevista vs. real) | sMAPE só em semanas com demanda |
|---|---|---|---|---|---|
| Random Forest (log1p) | 61,2% | 20,2 | 103,2 | **−40,0%** | 78,6% |
| Média móvel 4 semanas | 66,1% | 21,8 | **98,2** | −8,4% | 79,1% |
| Última semana | 76,7% | 25,3 | 124,1 | −2,5% | 94,8% |
| Gradient Boosting Poisson | 78,4% | 25,9 | 177,5 | +10,5% | 73,6% |
| Poisson | 79,6% | 26,3 | 113,6 | −20,8% | 86,6% |

1. **Cobertura:** os 4.755 SKUs modelados estão no teste e todas as 12 semanas estão presentes. 189 SKUs começaram durante o teste. 1 SKU ficou de fora por aparecer só na semana final incompleta. 1.613 SKUs (34%) não tiveram nenhuma saída no teste, e 53% das linhas do teste têm demanda zero.
2. **Viés sistemático do Random Forest:** ele subprevê em todas as 12 semanas do teste (viés médio de −38,9%), em todos os segmentos (de −29% a −58%) e em todas as origens do backtest (−24%, −44%, −46%). Em todos os decis a razão real/previsto fica entre 1,5 e 4,5. A causa é treinar em `log1p` e voltar com `expm1`, o que estima algo próximo da mediana condicional e não da média. Medido pelo WAPE ele é o melhor modelo, mas usado como está ele geraria rupturas na política de estoque da Etapa 3.
3. **Conflito WAPE × sMAPE:** é um artefato da métrica. Em semanas com demanda zero, qualquer previsão positiva vale 200% no sMAPE. Considerando só as semanas com demanda, RF e média móvel ficam empatados (78,6% vs. 79,1%). Regra adotada: WAPE e viés como critérios principais; sMAPE reportado apenas em semanas com demanda positiva.
4. **Estabilidade:** o desvio do WAPE semanal é de 3,3 p.p. no RF e 6,8 p.p. na média móvel. O backtest do RF ficou entre 64% e 65%, ou seja, o modelo é estável, mas consistentemente enviesado.
5. **Outliers:** 1% das linhas concentra de 26% a 36% do erro absoluto em todos os modelos. Sem o 1% de maior demanda, o RF chega a 58,2% de WAPE e mantém viés de −29,7%. Ainda não há evidência de que os outliers sejam erros de dado.
6. **Pouco histórico:** o RF teve WAPE de 57,6% em SKUs com menos de 26 semanas de histórico, melhor que nas demais faixas. Na faixa de 26 a 51 semanas, a média móvel ficou só 2,2 p.p. melhor. Isso não justifica um modelo separado: o mesmo modelo global continua valendo, com a regra de inatividade abaixo.
7. **SKUs sem demanda:** um SKU sem saída há 13 semanas ou mais na origem da previsão passa a ser **inativo**, recebe previsão 0 e fica fora da reposição. A regra só usa o passado. No teste, ela classificaria 1.522 SKUs como inativos, captaria 85,6% dos SKUs zerados e perderia 8.783 unidades (0,47% da demanda). O sazonal ingênuo e o Croston preveem de 162 mil a 404 mil unidades para SKUs que não venderam nada.

Decisão: **nenhum modelo é promovido.** O RF com `log1p` é rejeitado pelo viés. A média móvel de 4 semanas fica como referência provisória e como fallback operacional. A Etapa 1b é necessária antes da Etapa 3.

Limitações registradas: o teste cobre o pico sazonal de fim de ano (setembro a dezembro de 2011), e não existe outro ano completo para confirmar a sazonalidade. A base não tem rupturas, então a demanda observada é a demanda atendida. As reposições continuam artificiais e fora do alvo.

## Etapa 1b — correções exigidas pela revisão

- [x] Reexecutar no `.venv` atual e alinhar `requirements.txt`, manifesto e `joblib`.
- [x] Aplicar a regra de inatividade (13 semanas sem saída → previsão 0) sem usar dados futuros. A regra vale para todos os modelos.
- [x] Corrigir o viés do RF: foram testados os dois caminhos, `random_forest_raw` (alvo original) e `random_forest_calibrated` (`log1p` × fator **1,6289** estimado só na validação).
- [x] Regra de seleção: menor WAPE na validação entre os modelos com |viés| ≤ 10%; média móvel de 4 semanas como fallback.
- [x] Reportar sMAPE só em semanas com demanda positiva (`sMAPE_pos_pct`), mantendo MAE, RMSE, WAPE e viés (`bias_pct`).
- [x] Rodar `03_revisao_experimento.py` de novo e registrar o modelo promovido.

Critério de saída: modelo com WAPE de validação menor que o da média móvel de 4 semanas e |viés| ≤ 10%, ou média móvel promovida com justificativa. **Atendido.**

Alterações no notebook `02`: as constantes `INACTIVE_WEEKS`, `MAX_ABS_BIAS_PCT` e `FALLBACK_MODEL`; os candidatos `random_forest_raw` e `random_forest_calibrated`; a função `apply_inactivity_rule`; as colunas `sMAPE_pos_pct` e `bias_pct`; o novo artefato `previsoes_validacao.csv.gz`; e a coluna `inactive_rule_applied` na previsão da próxima semana. O `joblib` agora guarda um dicionário com `estimator`, `calibration_factor`, `inactive_weeks` e `feature_columns`, e a Etapa 5 deve aplicar o fator e a regra na inferência. Os artefatos da Etapa 1 estão em `model_output/weekly_etapa1_backup/`.

Resultado registrado:

| Modelo | WAPE validação | Viés validação | WAPE teste | Viés teste | RMSE teste | sMAPE (demanda > 0) teste |
|---|---|---|---|---|---|---|
| RF `log1p` (sem calibração) | 65,7% | −38,6% ✗ | 61,2% | −40,0% | 103,2 | 78,8% |
| **RF calibrado (promovido)** | **74,4%** | **0,0%** | **65,9%** | **−2,3%** | 98,9 | 74,7% |
| GB Poisson | 77,0% | +3,8% | 71,9% | +4,6% | 147,1 | 73,9% |
| Média móvel 4 semanas | 77,7% | +0,4% | 66,1% | −8,4% | **98,2** | 79,1% |
| RF no alvo original | 84,4% | +18,9% ✗ | 69,1% | +4,0% | 98,4 | 73,9% |

Validação dos artefatos: o notebook não teve nenhum erro; nenhuma previsão é negativa ou vazia; os 4.755 SKUs estão no teste e na previsão da próxima semana (1.571 marcados como inativos, 146.061 unidades no total); o hash da entrada confere com o manifesto; e o `joblib` recarrega corretamente.

Ressalvas do modelo promovido (a Etapa 3 deve tratá-las):

1. **No teste, o ganho sobre a média móvel é marginal:** 0,2 p.p. de WAPE, com RMSE praticamente igual. O ganho real está no viés (−2,3% contra −8,4%) e no sMAPE das semanas com demanda (74,7% contra 79,1%).
2. **A calibração é global, não por nível de volume.** A razão real/previsto fica em 0,90 no decil de maior previsão e entre 2,1 e 2,7 nos decis intermediários. Ou seja, o modelo superestima um pouco os SKUs de maior volume e ainda subprevê os de volume médio. Na política de estoque, o estoque de segurança precisa vir do erro observado por segmento ou por SKU, e não só da previsão pontual.
3. **A estabilidade piorou:** o desvio do WAPE semanal subiu de 3,3 p.p. para 10,1 p.p. (pior semana com 88,5%). No backtest, o viés oscilou entre +23,9%, −8,9% e −11,4%. Esse backtest usa o fator estimado na validação inteira, que contém as origens do backtest, o que é otimista para o fold de junho.
4. A Etapa 3 deve simular a política com o RF calibrado **e** com a média móvel de 4 semanas, e só confirmar o modelo depois de comparar ruptura, nível de serviço e estoque médio.

## Etapa 3 — converter previsão em política de estoque
- [x] Definir nível de serviço e lead time assumido/observado. **Revisão semanal, lead time de 1 semana (o mesmo `receipt_lead_time_days = 7` das reposições sintéticas), nível de serviço de ciclo de 95% (testados 90%, 95% e 98%).**
- [x] Calcular estoque de segurança, ponto de reposição e estoque recomendado.
- [x] Simular ruptura, nível de serviço e estoque médio.
- [x] Separar claramente previsão de demanda de decisão de reposição. **A previsão vem do notebook 02; a política fica em `04_politica_estoque.py`; a quantidade a pedir depende do saldo real e será calculada na Etapa 5.**

Critério de saída: regra de estoque validada e limitações operacionais registradas.

Script reproduzível: `docs/ml/04_politica_estoque.py`, que roda em cerca de 20 segundos, não re-treina nada e grava os resultados em `model_output/weekly/politica/`.

Política (revisão periódica com nível-alvo):

- Previsão `f` = demanda prevista para a semana. Período de proteção = revisão + lead time = 2 semanas.
- Estoque de segurança: `SS = z · σ · √2`, com `z = 1,645` para 95%.
- Ponto de reposição: `PR = f + SS`.
- Nível-alvo: `S = 2f + SS`.
- Pedido semanal: `max(0, S − saldo)`, que chega na semana seguinte. A demanda não atendida é perdida.
- `σ` vem do erro do próprio modelo em cada SKU, medido só na validação (RMSE, que inclui o viés do SKU). Isso trata a calibração desigual por faixa de volume apontada na Etapa 1b.
  - **absoluto:** `σ` é o RMSE do SKU.
  - **proporcional:** `σ = max(RMSE, RMSE ÷ previsão média × previsão atual)`. A validação cai na baixa temporada: o erro absoluto cresce cerca de 45% no teste, enquanto a razão erro/previsão fica estável (1,05 na validação e 0,96 no teste).
- SKU inativo (13 semanas ou mais sem saída) tem `S = 0`.
- O estoque começa no nível-alvo da primeira semana. SKUs novos começam com estoque zero.

Resultado no teste (12 semanas, de 12/09 a 04/12/2011, nível de serviço de 95%):

| Modelo | σ | Atendimento (fill rate) | Semanas sem ruptura | Estoque médio (unid.) | Cobertura (semanas) |
|---|---|---|---|---|---|
| **RF calibrado** | proporcional | **89,5%** | **89,5%** | 922 mil | 6,0 |
| Média móvel de 4 semanas | proporcional | 88,1% | 87,8% | 1.033 mil | 6,7 |
| RF sem calibração | proporcional | 85,8% | 85,1% | 807 mil | 5,2 |
| **RF calibrado** | absoluto | 82,6% | 83,4% | 383 mil | 2,5 |
| Média móvel de 4 semanas | absoluto | 82,1% | 81,9% | 366 mil | 2,4 |
| RF sem calibração | absoluto | 74,9% | 75,5% | 266 mil | 1,7 |

Os resultados completos de 90%, 95% e 98% estão em `politica/resultado_politica.csv`, e os resultados por segmento em `politica/resultado_politica_segmentos.csv`.

Achados:

1. **O RF calibrado fica confirmado como modelo de previsão.** Na variante proporcional ele atende mais (89,5% contra 88,1%) com 11% menos estoque que a média móvel. Na variante absoluta os dois ficam praticamente empatados. A calibração vale a pena: o RF sem calibração perde de 4 a 8 pontos de atendimento.
2. **Nenhuma configuração atinge 95% no teste.** Cerca de metade das perdas (49%) vem de picos em que a demanda passa de 2 vezes o nível-alvo. Esses picos são 1,5% das linhas SKU-semana e parecem compras de atacado. Sem eles, o RF calibrado na variante proporcional atende **94,3%**, perto da meta. O restante da diferença vem do pico de fim de ano no teste.
3. **O custo de estoque é alto na variante proporcional,** com cerca de 6 semanas de cobertura contra 2,5 na absoluta. O custo se concentra nos SKUs `lumpy` e `intermittent`, com 10 a 12 semanas de cobertura, nos quais o erro relativo é maior que a própria previsão.
4. Por segmento, o RF calibrado atinge a meta só nos SKUs `smooth` (95,6% das semanas sem ruptura). Os SKUs `cold_start` e os de giro baixo ficam abaixo de 85%.

Decisão: a variante **proporcional a 95%** foi adotada para os parâmetros da próxima semana (`politica/parametros_estoque_proxima_semana.csv`): estoque de segurança, ponto de reposição e nível-alvo por SKU. A escolha entre as variantes é uma troca entre custo de estoque e atendimento. Por decisão de negócio, o usuário confirmou a variante proporcional em 2026-11-04.

Limitações:

- O lead time é assumido, porque as reposições são sintéticas.
- A base não tem rupturas: a demanda observada é a demanda atendida.
- Não há custo de falta nem de armazenagem para otimizar o nível de serviço.
- O estoque inicial é hipotético.
- A hipótese normal subestima a demanda intermitente e os picos. Para os SKUs `lumpy` e `intermittent`, uma regra de estoque mínimo ou de atendimento sob pedido seria mais adequada, mas isso não foi implementado.

## Etapa 4 — popular o PostgreSQL com o histórico transformado

- [x] Fazer backup do banco de destino. **`pg_dump -Fc` em `tmp/db_backup/fabritag_antes_etapa4_20261104_153434.dump`.**
- [x] Executar o carregador sem `--apply` e revisar o relatório. **Os 5 arquivos são válidos, com cabeçalhos e contagens iguais ao manifesto. Nenhum ID, EPC ou entidade de referência colide com os dados de teste que já estavam no banco.**
- [x] Executar a carga transacional com `--apply`. **Em uma única transação, em cerca de 11 minutos.**
- [x] Conferir contagens, duplicidades e saldos após a carga.
- [x] Registrar a versão do `manifest.json` carregada.

Critério de saída: histórico visível no Fabritag e reconciliado com os arquivos de origem.

Destino da carga:

- O banco é o PostgreSQL 18.3 **nativo do Windows**: serviço `postgresql-x64-18`, `localhost:5432`, banco `fabritag`.
- O Docker do `compose.yaml` (porta 5433) estava parado e **não** recebeu a carga nesse momento. A carga no Docker foi feita depois (ver abaixo).
- O carregador foi rodado com `DB_HOST=localhost DB_PORT=5432 DB_NAME=fabritag DB_USER=postgres DB_PASS=<senha local>`.

Carga no banco do Docker (10/12/2026):

- **Destino:** serviço `database` do `compose.yaml`, imagem `postgres:18-alpine`, volume `postgres_data_v18`. O schema era igual ao nativo nas 51 colunas e nos índices das 8 tabelas da carga.
- **Backup:** `tmp/db_backup/fabritag_docker_antes_carga_20261210_125318.dump`.
- **Como rodar:** pela porta 5433 do host, a conexão foi recusada. O carregador foi então executado num container temporário do backend, na rede interna do compose, com `docs/ml` montado só para leitura:
  `docker compose run --rm --no-deps -v "<repo>/docs/ml:/work:ro" --entrypoint python backend /work/populate_online_retail.py /work/online_retail_output --apply`.
  Foi uma única transação de cerca de 3 minutos.
- **Previsões:** as tabelas `PREVISAO_EXECUCAO` (2 execuções) e `PREVISAO_DEMANDA_PRODUTO` (9.510 linhas) foram copiadas do banco nativo com `pg_dump -t` e `pg_restore`, sem retreinar o modelo.
- **Conferência:** 19 indicadores idênticos ao banco nativo. Entre eles, contagens de todas as tabelas, lotes por status, saldo ativo (781.473), movimentações por tipo, soma das quantidades, órfãos e previsões.

Manifesto carregado: `online_retail_output/manifest.json`, com SHA-256 `a3c5bce191feb43db2131e64d545a296071faf3b49f69aa11eca9f40275bf81a`. O SHA-256 da planilha de origem é `bcbe73b3…df2e980`.

Conferência após a carga:

| Verificação | Banco | Origem |
|---|---|---|
| `produto_tipo` do cliente `ML-ONLINE-RETAIL-II` | 4.756 | 4.756 |
| Lotes (`SAIU` 530.281 + `ATIVO` 17.197) | 547.478 | 547.478 |
| `lote_produto_assoc` | 547.478 | 547.478 |
| `movimentacao_lote` / `movimentacao_lote_produto` | 1.077.759 / 1.077.759 | 1.077.759 / 1.077.759 |
| Unidades de saída (`online_retail_sale`) | 11.257.445 em 4.728 SKUs | 11.257.445 em 4.728 SKUs (`demanda_diaria_sku`) |
| Unidades devolvidas (`online_retail_return`) | 781.473 | 781.473 |
| Entradas sintéticas (`online_retail_synthetic`) | 11.257.445 | igual às saídas (reposição 7 dias antes) |
| Saldo em câmara (lotes `ATIVO`) | 781.473 | igual às devoluções |

Duplicidades e integridade:

- Nenhuma ocorrência de:
  - SKU duplicado no cliente;
  - movimentação sem item ou com mais de um item;
  - lote sem associação;
  - quantidade negativa.
- Os dados de teste anteriores ficaram intactos: 2 clientes, 4 produtos, 3 lotes e 26 movimentações.

Observação para a Etapa 5: os lotes `SAIU` não têm câmara, mas mantêm `quantidade_atual` igual à quantidade de saída, e isso vem do notebook de transformação. Por isso o saldo em estoque deve ser calculado só sobre os lotes `ATIVO`. O saldo atual, de 781.473 unidades, vem apenas das devoluções. Como as reposições sintéticas igualam as saídas, o saldo do banco **não** serve como estoque inicial para a política da Etapa 3. A simulação deve usar o nível-alvo ou um estoque inicial definido explicitamente.

Para desfazer a carga, restaure o backup com `pg_restore --clean -d fabritag <dump>`.

## Etapa 5 — integrar inferência ao Fabritag

- [x] Definir contrato/versionamento dos artefatos de modelo. **Cada importação gera uma linha em `PREVISAO_EXECUCAO` com modelo, semana prevista, data de geração, nível de serviço, lead time, SHA-256 da base e métricas de teste e da política. A chave única é (modelo, semana, data de geração), então reimportar não duplica.**
- [x] Criar rotina separada de inferência semanal. **Há duas rotinas:**
  - **`05_importar_previsao.py`** importa a previsão gerada pelo notebook.
  - **`06_previsao_semanal.py`** gera a previsão a partir das saídas do banco (ver abaixo).
- [x] Persistir previsões sem acoplar treinamento à API transacional. **Tabelas `PREVISAO_EXECUCAO` e `PREVISAO_DEMANDA_PRODUTO` (em `schema.sql` e criadas sob demanda por `previsao_db.py`). A API não carrega o scikit-learn.**
- [x] Expor previsões e data de geração para a aplicação.
- [ ] Definir monitoramento e gatilho de retreinamento. **Parcial: o sino avisa quando a previsão tem mais de 7 dias. O critério de retreinamento ainda não foi definido.**

Critério de saída: previsões versionadas consumidas pela aplicação sem treinar durante requisições.

Implementação:

- **Leitura (`src/lib/server/previsao_db.py`):**
  - lê a execução mais recente;
  - calcula o saldo de cada produto como a soma de `LOTE_PRODUTO_ASSOC.quantidade` dos lotes `ATIVO`;
  - define o status:
    - `INATIVO` se o produto está inativo;
    - `REPOR` se o saldo está abaixo do ponto de reposição;
    - `OK` nos demais casos;
  - calcula o pedido sugerido como nível-alvo − saldo, só quando o status é `REPOR`.
  - Desempenho: o resumo leva cerca de 0,1 s e a listagem cerca de 0,6 s. Calcular o saldo com LATERAL sobre todos os produtos levava 6,7 s e foi descartado.
- **API:**
  - `GET /api/previsoes/resumo`;
  - `GET /api/previsoes` (paginada, com `busca` e `status`);
  - `/api/dashboard` (últimas movimentações) e `/api/produtos` (só a listagem paginada) passam a trazer o campo `previsao`.
- **Telas:**
  - página **Previsão** (`/previsao`), também na barra lateral: semana prevista, modelo, métricas, 4 cards, filtros por status, busca e a tabela por produto. A página avisa que o saldo vem da base adaptada;
  - **dashboard**: card "Reposição sugerida" (nº de produtos abaixo do ponto de reposição), que leva à página Previsão, e coluna "Previsão (semana)" nas últimas movimentações;
  - **Produtos**: coluna "Previsão (semana)";
  - **sino**: um aviso agregado "N produtos abaixo do ponto de reposição" e outro de previsão desatualizada.
  - Os textos da interface usam "produto" no lugar de SKU.
- **Primeira importação (2026-11-08):** 4.755 produtos, semana de 05 a 11/12/2011, 2.577 produtos a repor, 1.571 inativos, 146.061 unidades previstas e 595.274 unidades sugeridas.
- **Observação:** a maioria dos produtos aparece como "Repor" porque o saldo da base adaptada vem só das devoluções (ver a Etapa 4).
- **Conferência no navegador (2026-11-08):**
  - página Previsão: cards, filtro por status, busca e tabela;
  - dashboard: card "Reposição sugerida: 2.577 produtos" e coluna de previsão;
  - Produtos: coluna com unidades e status;
  - sino: "2.577 produtos abaixo do ponto de reposição".
  
  As últimas movimentações do dashboard são de produtos de teste sem previsão, então a coluna mostra "—" nelas. A previsão por movimentação foi conferida pela API com o período de 2011.

Rotina semanal a partir do banco (2026-11-08):

- **`06_previsao_semanal.py [--data-referencia AAAA-MM-DD] [--simular]`** roda toda segunda-feira e não treina nada:
  1. soma por produto e dia as **saídas** de venda (`online_retail_sale`) e as lidas pelos sensores (`RFID`);
  2. inclui as entradas reais (`online_retail_return` e `RFID`) como dias de demanda zero, para a série de cada produto começar na primeira movimentação, como no arquivo diário do notebook;
  3. deixa de fora os ajustes, as transferências manuais e as entradas sintéticas;
  4. monta o painel até o último domingo completo, calcula as features, aplica o `modelo_selecionado.joblib` (fator de calibração e regra de inatividade) e recalcula estoque de segurança, ponto de reposição e nível-alvo;
  5. grava uma nova execução.
- **`demanda_semanal.py`** é o módulo compartilhado:
  - painel semanal e features, copiados literalmente das células 7 e 12 do notebook;
  - aplicação do modelo;
  - σ e parâmetros de estoque, que agora também são usados pelo `04_politica_estoque.py`. Os resultados do 04 ficaram idênticos, com diferença de 0,0.
  
  Se o notebook mudar, este módulo precisa mudar junto.
- **Novos artefatos da política:** `politica/erro_previsao_sku.csv` (RMSE e razão erro/previsão por SKU, usados no σ) e `politica/politica_adotada.json` (modelo, nível de serviço, lead time, revisão e variante de σ).
- **Otimização:** séries inativas recebem zero sem calcular features. O resultado é o mesmo, porque as features de uma série só dependem dela, e o tempo cai de minutos para cerca de 10 s, mesmo com o painel indo de 2009 a 2026.
- **Paridade:**
  - **`teste_paridade_previsao.py`** recalcula pelo arquivo diário a previsão da semana de 05/12/2011 e compara com o notebook: 4.755 séries, diferença máxima de 3×10⁻¹² na previsão e de 2×10⁻¹¹ nos parâmetros, com a mesma regra de inatividade.
  - **Lendo do banco**, com `--data-referencia 2011-12-05`, a rotina reproduz o notebook nos 4.755 produtos (diferença de 3×10⁻¹², total de 146.061 unidades). Antes de incluir as devoluções como dias de demanda zero, a diferença chegava a 3 unidades e faltavam 28 produtos que só tinham devoluções.
  - A execução `5b681e0e…`, gerada pelo banco, foi gravada e é servida pela API com os mesmos totais.
- **Data de hoje:** com `--data-referencia` atual, 4.730 de 4.758 produtos ficam inativos e a previsão total é zero. Isso é correto, porque as vendas do Online Retail terminam em 2011 e as leituras RFID de teste são de julho de 2026. Essa execução não foi gravada, para manter a demonstração.
- **Ainda manual:**
  - agendar a rotina, por exemplo no Agendador de Tarefas do Windows toda segunda-feira;
  - definir quando retreinar o modelo, porque a rotina usa sempre o modelo treinado no notebook.

## Etapa 6 — fechar avaliação do TCC 2

- [x] Consolidar metodologia, resultados e limitações. **A sessão da monografia já tinha preenchido as Etapas 0 a 4. Em 2026-11-08 entrou a Etapa 5:**
  - Metodologia: nova seção "Integração à plataforma e verificação" (critério de paridade).
  - Desenvolvimento:
    - arquitetura e fluxo de implementação deixaram de ser "planejados";
    - novo requisito RF07 (exibição na interface);
    - Tabela de `PREVISAO_EXECUCAO` e `PREVISAO_DEMANDA_PRODUTO`;
    - subseção de integração reescrita (rotina de importação, rotina semanal, módulo compartilhado, API e telas).
  - Resultados: nova seção "Integração das previsões ao FabriTag" (paridade, telas, números da execução, execução com a data atual, tempos de resposta).
  - Conclusão: objetivo do dashboard dado como cumprido, novas limitações (saldo demonstrativo e modelo estático) e trabalhos futuros atualizados.
  - Resumo e abstract: uma frase sobre a integração.
- [x] Comparar modelos e política de estoque com os baselines. **Já estava no texto: Tabelas de comparação dos modelos e da política, com média móvel, Croston, sazonal ingênuo etc.**
- [x] Documentar reprodutibilidade e ameaças à validade. **Novas seções "Reprodutibilidade" e "Ameaças à validade" (interna, de construto, de conclusão e externa) no capítulo de resultados.**
- [x] Preparar tabelas e figuras finais. **Novas:**
  - Tabela de paridade;
  - Tabela das tabelas de previsão;
  - Figura da página Previsão (`img/fig_tela_previsao.jpg`);
  - Figura do card do dashboard (`img/fig_dashboard_reposicao.jpg`, recortada; o modal do detector de lotes foi escondido só na captura).

Critério de saída: evidências experimentais e documentação prontas para o texto do TCC 2.

Pendências:

- **Compilar o projeto LaTeX** (por exemplo, no Overleaf). Aqui só foi possível verificar a sintaxe: os ambientes estão balanceados, não há rótulos repetidos nem referências quebradas novas, e o texto novo não tem travessões.
- **Zip:**
  - O zip anterior foi guardado como `TCC_preenchido_2026-11-07.zip`.
  - O novo `TCC_preenchido.zip` foi gerado com caminhos em barra normal. O anterior usava barra invertida, o que atrapalha a extração no Overleaf e no Linux.
- **Arquivos fora do texto:** a Proposta de Orientação (`.docx`) e o `TCC2_proposta_ajustada.zip` não foram alterados.

## Regra sobre banco e treinamento

O treinamento desta primeira versão usa diretamente o snapshot analítico versionado `demanda_diaria_sku.csv.gz`. A carga PostgreSQL não é pré-requisito e não será feita na Etapa 1. O banco receberá depois o mesmo histórico transformado para popular a aplicação e dar suporte à inferência e à demonstração operacional. Um treinamento futuro a partir do banco só deve ser adotado com consulta versionada, corte temporal reproduzível e separação explícita entre movimentos reais e sintéticos.
