"""Previsões de demanda semanais versionadas em PREVISAO_EXECUCAO.

As previsões são geradas fora da API (docs/ml/05_importar_previsao.py e
docs/ml/06_previsao_semanal.py), que gravam com gravar_execucao(). Nenhuma
requisição carrega ou treina modelo: a API só lê a execução mais recente e
calcula o status de reposição comparando o ponto de reposição com o saldo dos
lotes ativos.
"""

import threading

from psycopg2.extras import Json, execute_values

from database_manager import get_db_connection, release_db_connection

STATUS_REPOR = "REPOR"
STATUS_OK = "OK"
STATUS_INATIVO = "INATIVO"
STATUS_VALIDOS = {STATUS_REPOR, STATUS_OK, STATUS_INATIVO}

PREVISAO_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS PREVISAO_EXECUCAO (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    modelo VARCHAR(60) NOT NULL,
    semana_inicio DATE NOT NULL,
    semana_fim DATE NOT NULL,
    gerado_em TIMESTAMPTZ NOT NULL,
    importado_em TIMESTAMPTZ NOT NULL DEFAULT now(),
    nivel_servico FLOAT NOT NULL,
    lead_time_semanas INT NOT NULL,
    manifesto_sha256 VARCHAR(64),
    metricas JSONB NOT NULL DEFAULT '{}'::jsonb,
    UNIQUE (modelo, semana_inicio, gerado_em)
);

CREATE TABLE IF NOT EXISTS PREVISAO_DEMANDA_PRODUTO (
    execucao_id UUID REFERENCES PREVISAO_EXECUCAO(id) ON DELETE CASCADE,
    produto_tipo_id UUID REFERENCES PRODUTO_TIPO(id) ON DELETE CASCADE,
    demanda_prevista FLOAT NOT NULL,
    estoque_seguranca FLOAT NOT NULL,
    ponto_reposicao FLOAT NOT NULL,
    nivel_alvo FLOAT NOT NULL,
    inativo BOOLEAN NOT NULL,
    segmento_demanda VARCHAR(30),
    PRIMARY KEY (execucao_id, produto_tipo_id)
);

CREATE INDEX IF NOT EXISTS idx_previsao_demanda_produto_produto
    ON PREVISAO_DEMANDA_PRODUTO(produto_tipo_id);
"""

def previsao_atual_sql(filtrar_produtos=False):
    """SQL com uma linha por produto da execução mais recente.

    Cada linha traz o saldo dos lotes ativos, o status de reposição e o pedido
    sugerido (nível-alvo - saldo, só para quem está abaixo do ponto de
    reposição). Com ``filtrar_produtos`` o SQL espera dois parâmetros, ambos a
    lista de IDs, e soma só os lotes desses produtos.
    """
    filtro_saldo = "AND lpa.produto_tipo_id = ANY(%s::uuid[])" if filtrar_produtos else ""
    filtro_previsao = "AND p.produto_tipo_id = ANY(%s::uuid[])" if filtrar_produtos else ""
    return f"""
        SELECT p.produto_tipo_id, p.demanda_prevista, p.estoque_seguranca,
               p.ponto_reposicao, p.nivel_alvo, p.segmento_demanda,
               COALESCE(s.saldo, 0) AS saldo,
               CASE WHEN p.inativo THEN '{STATUS_INATIVO}'
                    WHEN COALESCE(s.saldo, 0) < p.ponto_reposicao THEN '{STATUS_REPOR}'
                    ELSE '{STATUS_OK}' END AS status,
               CASE WHEN NOT p.inativo AND COALESCE(s.saldo, 0) < p.ponto_reposicao
                    THEN p.nivel_alvo - COALESCE(s.saldo, 0) ELSE 0 END AS pedido_sugerido
        FROM PREVISAO_DEMANDA_PRODUTO p
        LEFT JOIN (
            SELECT lpa.produto_tipo_id, SUM(lpa.quantidade) AS saldo
            FROM LOTE_TAGGEADO l
            JOIN LOTE_PRODUTO_ASSOC lpa ON lpa.epc_tag = l.epc_tag
            WHERE l.status = 'ATIVO' {filtro_saldo}
            GROUP BY lpa.produto_tipo_id
        ) s ON s.produto_tipo_id = p.produto_tipo_id
        WHERE p.execucao_id = (
            SELECT id FROM PREVISAO_EXECUCAO ORDER BY gerado_em DESC, importado_em DESC LIMIT 1
        ) {filtro_previsao}
    """


PREVISAO_ATUAL_SQL = previsao_atual_sql()

_schema_lock = threading.Lock()
_schema_ready = False


def ensure_previsao_schema(cur):
    """Cria as tabelas de previsão se ainda não existirem (uma vez por processo)."""
    global _schema_ready
    if _schema_ready:
        return
    with _schema_lock:
        if not _schema_ready:
            cur.execute(PREVISAO_SCHEMA_SQL)
            _schema_ready = True


def fetch_resumo_previsao():
    """Retorna a execução mais recente e os totais de reposição.

    Retorna {"execucao": None} quando nenhuma previsão foi importada.
    """
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        ensure_previsao_schema(cur)
        execucao = _fetch_ultima_execucao(cur)
        if execucao is None:
            conn.commit()
            return {"execucao": None}
        cur.execute(
            f"""
            SELECT COUNT(*),
                   COUNT(*) FILTER (WHERE status = '{STATUS_REPOR}'),
                   COUNT(*) FILTER (WHERE status = '{STATUS_INATIVO}'),
                   COALESCE(SUM(demanda_prevista), 0),
                   COALESCE(SUM(pedido_sugerido), 0)
            FROM ({PREVISAO_ATUAL_SQL}) atual
            """
        )
        total, repor, inativos, unidades_previstas, unidades_sugeridas = cur.fetchone()
        conn.commit()
        return {
            "execucao": execucao,
            "total_produtos": total,
            "produtos_repor": repor,
            "produtos_inativos": inativos,
            "unidades_previstas": unidades_previstas,
            "unidades_sugeridas": unidades_sugeridas,
        }
    finally:
        cur.close()
        release_db_connection(conn)


def fetch_previsoes(limit=50, offset=0, busca=None, status=None):
    """Lista uma página de previsões por produto da execução mais recente.

    ``status`` filtra por REPOR, OK ou INATIVO; ``busca`` procura no nome do
    produto. A ordem prioriza produtos a repor e, entre eles, o maior pedido.
    Retorna {"execucao", "total", "itens"}.
    """
    if status is not None and status not in STATUS_VALIDOS:
        raise ValueError(f"status deve ser um de {sorted(STATUS_VALIDOS)}")
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        ensure_previsao_schema(cur)
        execucao = _fetch_ultima_execucao(cur)
        if execucao is None:
            conn.commit()
            return {"execucao": None, "total": 0, "itens": []}
        filtro_sql, filtro_params = _previsao_filter(busca, status)
        cur.execute(
            f"""
            SELECT pt.id, pt.nome, pt.unidade_medida, atual.demanda_prevista,
                   atual.estoque_seguranca, atual.ponto_reposicao, atual.nivel_alvo,
                   atual.saldo, atual.status, atual.pedido_sugerido, atual.segmento_demanda,
                   COUNT(*) OVER ()
            FROM ({PREVISAO_ATUAL_SQL}) atual
            JOIN PRODUTO_TIPO pt ON pt.id = atual.produto_tipo_id
            WHERE {filtro_sql}
            ORDER BY (atual.status = '{STATUS_REPOR}') DESC, atual.pedido_sugerido DESC,
                     atual.demanda_prevista DESC, pt.nome, pt.id
            LIMIT %s OFFSET %s
            """,
            (*filtro_params, limit, offset),
        )
        rows = cur.fetchall()
        conn.commit()
        return {
            "execucao": execucao,
            "total": rows[0][-1] if rows else _count_previsoes(cur, filtro_sql, filtro_params),
            "itens": [_previsao_item(row) for row in rows],
        }
    finally:
        cur.close()
        release_db_connection(conn)


def fetch_previsoes_por_produto(produto_ids):
    """Retorna {produto_tipo_id: previsão resumida} para os produtos informados.

    Usada para anexar a previsão a outras telas (dashboard e produtos).
    Produtos sem previsão ficam fora do dicionário.
    """
    ids = sorted({str(produto_id) for produto_id in produto_ids if produto_id})
    if not ids:
        return {}
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        ensure_previsao_schema(cur)
        cur.execute(
            f"""
            SELECT atual.produto_tipo_id, atual.demanda_prevista, atual.status, atual.pedido_sugerido
            FROM ({previsao_atual_sql(filtrar_produtos=True)}) atual
            """,
            (ids, ids),
        )
        rows = cur.fetchall()
        conn.commit()
        return {
            str(row[0]): {"demanda_prevista": row[1], "status": row[2], "pedido_sugerido": row[3]}
            for row in rows
        }
    finally:
        cur.close()
        release_db_connection(conn)


def gravar_execucao(execucao, linhas):
    """Grava uma execução e suas previsões por produto em uma única transação.

    ``execucao``: modelo, semana_inicio, semana_fim, gerado_em, nivel_servico,
    lead_time_semanas, manifesto_sha256 e metricas. ``linhas``: tuplas
    (produto_tipo_id, demanda_prevista, estoque_seguranca, ponto_reposicao,
    nivel_alvo, inativo, segmento_demanda). Retorna o id da execução ou None
    se a mesma execução (modelo, semana, gerado_em) já existir.
    """
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(PREVISAO_SCHEMA_SQL)
            cur.execute(
                "INSERT INTO PREVISAO_EXECUCAO (modelo, semana_inicio, semana_fim, gerado_em, nivel_servico, "
                "lead_time_semanas, manifesto_sha256, metricas) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (modelo, semana_inicio, gerado_em) DO NOTHING RETURNING id",
                (execucao["modelo"], execucao["semana_inicio"], execucao["semana_fim"],
                 execucao["gerado_em"], execucao["nivel_servico"], execucao["lead_time_semanas"],
                 execucao["manifesto_sha256"], Json(execucao["metricas"])),
            )
            row = cur.fetchone()
            if row is None:
                conn.rollback()
                return None
            execute_values(
                cur,
                "INSERT INTO PREVISAO_DEMANDA_PRODUTO (execucao_id, produto_tipo_id, demanda_prevista, "
                "estoque_seguranca, ponto_reposicao, nivel_alvo, inativo, segmento_demanda) VALUES %s",
                [(row[0], *linha) for linha in linhas],
                page_size=1000,
            )
        conn.commit()
        return row[0]
    except Exception:
        conn.rollback()
        raise
    finally:
        release_db_connection(conn)


def _fetch_ultima_execucao(cur):
    cur.execute(
        "SELECT id, modelo, semana_inicio, semana_fim, gerado_em, nivel_servico, "
        "lead_time_semanas, metricas "
        "FROM PREVISAO_EXECUCAO ORDER BY gerado_em DESC, importado_em DESC LIMIT 1"
    )
    row = cur.fetchone()
    if row is None:
        return None
    return {
        "id": str(row[0]),
        "modelo": row[1],
        "semana_inicio": row[2].isoformat(),
        "semana_fim": row[3].isoformat(),
        "gerado_em": row[4].isoformat(),
        "nivel_servico": row[5],
        "lead_time_semanas": row[6],
        "metricas": row[7],
    }


def _previsao_filter(busca, status):
    """Monta o WHERE da listagem (aliases ``pt`` e ``atual``) e seus parâmetros."""
    condicoes, params = ["TRUE"], []
    if busca:
        condicoes.append("pt.nome ILIKE %s")
        params.append(f"%{busca}%")
    if status:
        condicoes.append("atual.status = %s")
        params.append(status)
    return " AND ".join(condicoes), tuple(params)


def _count_previsoes(cur, filtro_sql, filtro_params):
    """Conta o total filtrado quando a página pedida veio vazia (offset além do fim)."""
    cur.execute(
        f"SELECT COUNT(*) FROM ({PREVISAO_ATUAL_SQL}) atual "
        f"JOIN PRODUTO_TIPO pt ON pt.id = atual.produto_tipo_id WHERE {filtro_sql}",
        filtro_params,
    )
    return cur.fetchone()[0]


def _previsao_item(row):
    return {
        "produto_id": str(row[0]),
        "produto": row[1],
        "unidade_medida": row[2],
        "demanda_prevista": row[3],
        "estoque_seguranca": row[4],
        "ponto_reposicao": row[5],
        "nivel_alvo": row[6],
        "saldo": row[7],
        "status": row[8],
        "pedido_sugerido": row[9],
        "segmento_demanda": row[10],
    }
