# Integração do Online Retail II com o Fabritag

## Resultado

O dataset pode popular o histórico de estoque do Fabritag sem transformar o projeto em um sistema de vendas e sem alterar o schema atual. A série real aproveitada é a de demanda de saída por SKU. Entradas de fornecedor não existem na fonte e, por isso, são simuladas e marcadas de forma explícita.

Artefatos preparados:

- `online_retail_fabritag.ipynb`: EDA, limpeza, transformação, treinamento diagnóstico, validações e exportação para Google Colab;
- `populate_online_retail.py`: valida e carrega os arquivos gerados no PostgreSQL;
- este documento: mapa de equivalências, decisões, limitações e variáveis futuras.

Nenhuma migration ou alteração de tabela foi feita.

## Diagnóstico do dataset

O arquivo possui duas planilhas com o mesmo contrato:

| Planilha | Linhas | Início | Fim |
|---|---:|---|---|
| Year 2009-2010 | 525.461 | 2009-12-01 07:45 | 2010-12-09 20:01 |
| Year 2010-2011 | 541.910 | 2010-12-01 08:26 | 2011-12-09 12:50 |
| Total | 1.067.371 | 2009-12-01 | 2011-12-09 |

Principais problemas encontrados no conjunto bruto:

- 34.335 linhas duplicadas exatamente;
- 4.382 descrições ausentes;
- 243.007 compradores (`Customer ID`) ausentes;
- 19.494 linhas em invoices iniciadas por `C`;
- 22.950 quantidades negativas;
- 5 preços negativos, todos associados a ajuste de dívida (`StockCode = B`);
- 6.202 preços iguais a zero;
- códigos administrativos misturados a produtos, como postagem, desconto, tarifa bancária, ajuste manual, comissão e vale-presente;
- quantidades extremas de até 80.995 unidades, mantidas no histórico e registradas como risco para o treinamento.

Após deduplicação e limpeza, permaneceram:

| Métrica | Resultado |
|---|---:|
| Linhas válidas | 1.022.994 |
| Linhas de venda/saída | 1.004.319 |
| Linhas de devolução/entrada | 18.675 |
| SKUs físicos | 4.756 |
| Unidades de saída | 11.257.445 |
| Unidades devolvidas | 781.473 |

Há sazonalidade clara: outubro e novembro concentram os maiores volumes nos dois anos completos. Novembro de 2011 atingiu 762.416 unidades e novembro de 2010, 725.212. Sábado tem volume quase nulo, enquanto quinta-feira é o dia de maior volume agregado. O notebook inclui gráficos de ausentes, evolução mensal, média móvel, ranking de SKUs e distribuição semanal.

## Regras de limpeza

As regras foram mantidas simples e auditáveis:

1. remover duplicatas exatas considerando as oito colunas de origem;
2. normalizar espaços, invoice, SKU, descrição e país;
3. remover linhas sem invoice, SKU, descrição, data ou quantidade;
4. remover quantidade zero;
5. remover códigos sem movimentação física: `ADJUST`, `ADJUST2`, `AMAZONFEE`, `B`, `BANK CHARGES`, `C2`, `CRUK`, `D`, `DOT`, `M`, `POST`, `S`, `SP1002`, `TEST001`, `TEST002` e códigos iniciados por `GIFT_`;
6. manter preço zero, porque preço não determina existência física no estoque;
7. classificar invoice iniciada por `C` ou quantidade negativa como devolução;
8. usar o valor absoluto da quantidade nas tabelas de estoque.

`Customer ID` ausente não elimina uma linha. Esse campo representa o comprador da loja e não é necessário para reconstruir a demanda física.

Os valores extremos não foram excluídos automaticamente. Uma venda atacadista real e um erro de digitação podem ter a mesma aparência estatística. O treinamento deverá comparar tratamento robusto, limite por quantis calculado somente no treino ou transformação logarítmica.

## Mapa de equivalências

| Coluna de origem | Destino no Fabritag | Modificação | Motivo |
|---|---|---|---|
| `Invoice` | `MOVIMENTACAO_LOTE.epc_tag` de forma indireta | Compõe a chave diária determinística do lote | Preserva rastreabilidade sem criar pedido ou venda |
| `StockCode` | `PRODUTO_TIPO.sku` | Trim, caixa alta e UUID v5 derivado do SKU | Identificador natural do produto e carga idempotente |
| `Description` | `PRODUTO_TIPO.nome` | Descrição modal por SKU e espaços normalizados | Evita trocar o nome por pequenas variações da fonte |
| `Description` | `MOVIMENTACAO_LOTE_PRODUTO.produto_nome_snapshot` | Copiada do catálogo limpo | Preserva o nome no momento histórico |
| `StockCode` | `MOVIMENTACAO_LOTE_PRODUTO.sku_snapshot` | Copiado do SKU normalizado | Preserva o SKU no fato histórico |
| `Quantity` | `quantidade_total_snapshot`, `quantidade_snapshot`, `quantidade_atual` | Valor absoluto | As tabelas guardam quantidade física positiva |
| sinal de `Quantity` e prefixo `C` | `tipo_movimentacao` | venda positiva → `Saída`; devolução/cancelamento → `Entrada` | Separa demanda e retorno |
| `InvoiceDate` | `MOVIMENTACAO_LOTE.data_hora` | Último horário observado no agrupamento diário | Mantém a ordem dos eventos no dia |
| `Price` | sem equivalente | Usado apenas na EDA | Fabritag não é sistema financeiro ou de vendas |
| `Customer ID` | sem equivalente | Mantido apenas durante a análise | Comprador final não é `CLIENTE`/tenant |
| `Country` | sem equivalente | Mantido apenas durante a análise | Destino comercial não é prédio ou câmara |

## Campos e entidades adicionados na transformação

Os campos abaixo são gerados nos arquivos de carga, sem criar colunas novas no banco:

| Campo/entidade | Como é criado | Por quê |
|---|---|---|
| `PRODUTO_TIPO.id` | UUID v5 de `StockCode` | Reexecução idempotente |
| `MOVIMENTACAO_LOTE.id` | UUID v5 da chave de evento | Evita duplicação na recarga |
| `MOVIMENTACAO_LOTE_PRODUTO.id` | UUID v5 do movimento + produto | Evita duplicação do snapshot |
| `epc_tag` | prefixo `ORI2-` + SHA-1 truncado da chave do lote | Cabe em `VARCHAR(50)` e é estável |
| `origem_evento` | `online_retail_sale`, `online_retail_return` ou `online_retail_synthetic` | Impede misturar demanda real e recebimento artificial |
| `unidade_medida` | `un` | A fonte informa contagem de unidades |
| entrada sintética | mesma quantidade da saída, sete dias antes | Garante estoque não negativo sem inventar vendas |
| `CLIENTE` | tenant artificial `ML-ONLINE-RETAIL-II` | `PRODUTO_TIPO` admite proprietário, mas o comprador da fonte não é o proprietário |
| `PREDIO` e `CAMARA` | localização artificial única | Atende às FKs e não confunde país com armazém |
| ocupação | soma cumulativa de entradas menos saídas | Preenche os snapshots analíticos existentes |
| capacidade | pico simulado acrescido de 10%, arredondado a mil | Mantém a ocupação abaixo da capacidade |
| `status` do lote | `SAIU` para venda concluída e `ATIVO` para devolução ainda armazenada | Representa o estado final no recorte |

O resultado completo contém:

| Arquivo/tabela | Linhas |
|---|---:|
| `produto_tipo.csv.gz` | 4.756 |
| `lote_taggeado.csv.gz` | 547.478 |
| `lote_produto_assoc.csv.gz` | 547.478 |
| `movimentacao_lote.csv.gz` | 1.077.759 |
| `movimentacao_lote_produto.csv.gz` | 1.077.759 |
| `demanda_diaria_sku.csv.gz` | 536.052 |

São 530.281 lotes diários de venda. Cada um recebe uma entrada sintética e uma saída real. Outros 17.197 lotes diários representam devoluções. A ocupação simulada varia de 8 a 976.167 unidades, termina em 781.473 unidades e gera capacidade artificial de 1.074.000.

## Como executar no Google Colab

1. Envie `online_retail_II.xlsx` para `/content/online_retail_II.xlsx` ou defina `FABRITAG_ML_DATASET`.
2. Abra `online_retail_fabritag.ipynb` no Colab.
3. Execute todas as células, na ordem.
4. Baixe a pasta `/content/fabritag_online_retail_output`.
5. Para modelagem, envie essa pasta como `/content/online_retail_output` e execute `02_modelagem_demanda_semanal.ipynb`.
6. Para popular a aplicação em uma etapa posterior, transfira a pasta para uma máquina que alcance o PostgreSQL do Fabritag.

O notebook também aceita:

- `FABRITAG_ML_OUTPUT_DIR`: diretório de saída;
- `FABRITAG_ML_MAX_ROWS`: limite por planilha para teste rápido; deixe `0` para o conjunto completo.

O primeiro notebook termina na preparação dos dados. O segundo cria o painel semanal, compara baselines, Croston-SBA, Poisson, Random Forest e Gradient Boosting, seleciona pela validação temporal e mantém o teste final bloqueado. Os artefatos de modelagem são gravados em `/content/fabritag_weekly_model_output`.

## Como executar localmente no VS Code

1. Abra a raiz do projeto no VS Code.
2. Instale as dependências no ambiente virtual do projeto:

```powershell
.venv\Scripts\python.exe -m pip install -r docs/ml/requirements.txt
```

3. Abra `docs/ml/02_modelagem_demanda_semanal.ipynb`.
4. Selecione o kernel `.venv\Scripts\python.exe`, exibido como `Python (.venv Fabritag)` quando o kernelspec local estiver registrado.
5. Execute todas as células. Sem variáveis adicionais, os artefatos são gravados em `docs/ml/model_output/weekly`.

O arquivo `.vscode/settings.json` aponta o interpretador Python padrão para o `.venv`. O notebook continua compatível com o Colab.

## Carga no PostgreSQL

Esta carga é uma etapa posterior e independente do treinamento inicial. Ela popula o histórico operacional exibido pelo Fabritag; não é necessário carregá-la antes de executar o notebook semanal.

Primeiro valide os arquivos, sem escrever no banco:

```powershell
python docs/ml/populate_online_retail.py C:\caminho\fabritag_online_retail_output
```

Depois configure `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER` e `DB_PASS` ou `DB_PASSWORD`, faça backup do banco e aplique:

```powershell
python docs/ml/populate_online_retail.py C:\caminho\fabritag_online_retail_output --apply
```

O carregador:

- exige o schema atual do Fabritag;
- valida cabeçalhos e contagens contra `manifest.json`;
- usa tabelas temporárias e `COPY` para o volume grande;
- executa tudo em uma transação;
- não apaga dados existentes;
- atualiza catálogo/lotes de mesmos IDs e ignora movimentos históricos já carregados.

## Uso correto na previsão

O alvo recomendado é a soma semanal de `quantidade_snapshot` por SKU, considerando semanas completas de segunda-feira a domingo e filtrando:

```sql
WHERE ml.tipo_movimentacao = 'Saída'
  AND ml.origem_evento = 'online_retail_sale'
```

`demanda_diaria_sku.csv.gz` permanece como o snapshot analítico de entrada. O notebook semanal agrega esse arquivo, cria um calendário completo por SKU a partir da primeira semana observada e preenche semanas sem saída com zero. A última semana parcial é descartada. A divisão de treino, validação e teste é temporal, e todas as features móveis usam apenas valores anteriores à semana prevista.

O SKU identifica a série que será prevista; ele não é o alvo numérico. O alvo é `demanda_semanal`. Nesta primeira versão, o treinamento lê o arquivo versionado em vez do PostgreSQL para manter o experimento reproduzível e isolado do estado mutável da aplicação.

Não use `online_retail_synthetic` como alvo de recebimento: essa série é a demanda deslocada sete dias e causaria vazamento de informação.

## Variáveis ainda necessárias para uma previsão operacional

O conjunto é suficiente para experimentar previsão de demanda de saída, mas não para prever integralmente a operação de um armazém. Recomenda-se registrar futuramente, sem mudança aplicada agora:

- estoque inicial confiável e inventários de conferência;
- ruptura e demanda censurada;
- pedido de compra, fornecedor, data prometida, data recebida e lead time real;
- peso, volume, dimensões, validade, lote de fabricação e exigência de temperatura;
- capacidade física por volume/peso, além de vagas;
- posição real e histórico de transferências entre câmaras;
- campanhas, promoções, preço vigente e canal;
- calendário de feriados e eventos comerciais;
- custo de falta, estoque de segurança e nível de serviço;
- identificador real do tenant/cliente proprietário;
- motivo de devolução, avaria, descarte e reentrada vendável.

Sem essas variáveis, o modelo pode estimar unidades expedidas por SKU, mas não deve prometer compras, ocupação física, mão de obra, validade ou risco de ruptura em produção.

## Limitações e decisões conscientes

- A fonte é de varejo online do Reino Unido; a transferência para o domínio do Fabritag exige validação de negócio.
- A hora é tratada como timestamp local sem timezone, como no arquivo.
- A agregação diária perde sequência entre invoices do mesmo SKU no mesmo dia, mas preserva uma fonte reutilizável; a modelagem posterior a agrega em semanas completas para o horizonte definido no TCC 2.
- A posição de vaga fica nula. Inventar posições não acrescentaria sinal de demanda.
- Não são criadas leituras RFID falsas em `LEITURA_BRUTA`; a carga usa as tabelas históricas analíticas.
- A capacidade simulada está em unidades porque o código atual converte quantidade em vagas. Peso e volume permanecem desconhecidos.
- Devoluções ficam como estoque ativo ao final. Uma regra real de inspeção, reentrada ou descarte não existe na fonte.
