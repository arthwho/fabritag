import os
import math
import threading
import psycopg2
from psycopg2 import pool
from dotenv import load_dotenv
from uuid import UUID

load_dotenv()

# Database Credentials
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_NAME = os.getenv("DB_NAME", "fabritag")
DB_USER = os.getenv("DB_USER", "postgres")
DB_PASS = os.getenv("DB_PASS", "1234")
DB_PORT = int(os.getenv("DB_PORT", "5432"))
DB_CONNECT_TIMEOUT = int(os.getenv("DB_CONNECT_TIMEOUT", "5"))
TAG_ARRIVAL_DEBOUNCE_SECONDS = 5

db_pool = None
_DB_POOL_LOCK = threading.Lock()


def _create_connection_pool():
    """Cria o pool sob demanda e permite recuperação após indisponibilidade."""
    global db_pool
    if db_pool is not None:
        return db_pool

    with _DB_POOL_LOCK:
        if db_pool is None:
            db_pool = psycopg2.pool.SimpleConnectionPool(
                1,
                10,
                host=DB_HOST,
                port=DB_PORT,
                database=DB_NAME,
                user=DB_USER,
                password=DB_PASS,
                connect_timeout=DB_CONNECT_TIMEOUT,
            )
            print("Database connection pool established.")

    return db_pool


try:
    _create_connection_pool()
except Exception as e:
    print(f"Database unavailable during startup; connection will be retried: {e}")

def _normalize_uuid_id(value, field_name="id"):
    """Normaliza um identificador UUID recebido da API."""
    try:
        return str(UUID(str(value)))
    except (TypeError, ValueError, AttributeError):
        raise ValueError(f"Invalid field: {field_name}")

def get_db_connection():
    """Retorna uma conexão disponível do pool PostgreSQL.

    Use esta função antes de executar consultas no banco. A conexão retornada
    deve ser liberada com release_db_connection(conn) no bloco finally.
    """
    return _create_connection_pool().getconn()

def release_db_connection(conn):
    """Devolve uma conexão usada ao pool PostgreSQL.

    Parâmetros:
        conn: conexão obtida com get_db_connection().
    """
    if conn is None:
        return
    if db_pool is None:
        conn.close()
        return
    db_pool.putconn(conn)


def database_is_ready():
    """Confirma que uma conexão com o PostgreSQL pode executar consultas."""
    conn = None
    cur = None
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("SELECT 1")
        return cur.fetchone() == (1,)
    except (psycopg2.Error, AttributeError):
        return False
    finally:
        if cur is not None:
            cur.close()
        if conn is not None:
            release_db_connection(conn)

def _batch_size_from_qty(qty):
    """Converte uma quantidade de lote em número inteiro de vagas ocupadas.

    Parâmetros:
        qty: quantidade numérica recebida do banco ou da API.

    Retorna pelo menos 1 vaga, arredondando quantidades fracionadas para cima.
    """
    try:
        value = float(qty or 1)
    except (TypeError, ValueError):
        value = 1
    return max(1, int(math.ceil(value)))

def _camera_capacity(cur, camara_id):
    """Busca a capacidade de vagas de uma câmara.

    Parâmetros:
        cur: cursor PostgreSQL já aberto.
        camara_id: identificador da câmara.

    Retorna 0 quando a câmara não existe e 100 quando a capacidade está vazia.
    """
    cur.execute("SELECT capacidade_vagas FROM CAMARA WHERE id = %s", (camara_id,))
    res = cur.fetchone()
    if not res:
        return 0
    return res[0] or 100

def _repack_lotes_na_camara(cur, camara_id, strict=True):
    """Reorganiza posições abertas de uma câmara em blocos contíguos.

    Parâmetros:
        cur: cursor PostgreSQL dentro de uma transação ativa.
        camara_id: câmara que terá suas movimentações abertas recalculadas.
        strict: quando True, lança ValueError se a ocupação exceder a capacidade.

    Atualiza posicao_vaga das movimentações abertas e retorna dados de ocupação.
    """
    capacity = _camera_capacity(cur, camara_id)

    cur.execute(
        "SELECT epc_tag, COALESCE(quantidade_atual, 1), posicao_vaga "
        "FROM LOTE_TAGGEADO "
        "WHERE camara_id = %s "
        "ORDER BY data_entrada ASC NULLS LAST, epc_tag ASC",
        (camara_id,)
    )
    open_rows = cur.fetchall()

    total_required = sum(_batch_size_from_qty(row[1]) for row in open_rows)
    if strict and total_required > capacity:
        raise ValueError(
            f"Capacidade da câmara excedida: {total_required}/{capacity}. "
            "Reduza a quantidade total dos produtos deste lote para salvar."
        )

    next_pos = 0
    for epc_tag, qty, current_pos in open_rows:
        size = _batch_size_from_qty(qty)
        if current_pos != next_pos:
            cur.execute(
                "UPDATE LOTE_TAGGEADO SET posicao_vaga = %s WHERE epc_tag = %s",
                (next_pos, epc_tag),
            )
        next_pos += size

    return {
        "capacity": capacity,
        "total_required": total_required,
        "over_capacity": total_required > capacity,
    }

_lote_produto_assoc_ready = False

def _ensure_lote_produto_assoc_table(cur):
    """Garante a existência e o formato mínimo da tabela LOTE_PRODUTO_ASSOC.

    Parâmetros:
        cur: cursor PostgreSQL usado para executar DDL/DML na transação atual.

    Deve ser chamada antes de ler ou alterar associações de produtos por lote.
    Roda uma vez por processo, pelo mesmo motivo de
    _ensure_lote_location_columns (lock exclusivo a cada requisição).
    """
    global _lote_produto_assoc_ready
    if _lote_produto_assoc_ready:
        return
    cur.execute(
        "CREATE TABLE IF NOT EXISTS LOTE_PRODUTO_ASSOC ("
        "epc_tag VARCHAR(50) REFERENCES LOTE_TAGGEADO(epc_tag) ON DELETE CASCADE, "
        "produto_tipo_id UUID REFERENCES PRODUTO_TIPO(id), "
        "quantidade FLOAT NOT NULL DEFAULT 1, "
        "PRIMARY KEY (epc_tag, produto_tipo_id)"
        ")"
    )
    cur.execute("ALTER TABLE LOTE_PRODUTO_ASSOC ADD COLUMN IF NOT EXISTS quantidade FLOAT")
    cur.execute("UPDATE LOTE_PRODUTO_ASSOC SET quantidade = 1 WHERE quantidade IS NULL")
    cur.execute("ALTER TABLE LOTE_PRODUTO_ASSOC ALTER COLUMN quantidade SET DEFAULT 1")
    cur.execute("ALTER TABLE LOTE_PRODUTO_ASSOC ALTER COLUMN quantidade SET NOT NULL")
    _lote_produto_assoc_ready = True

_lote_location_columns_ready = False

def _ensure_lote_location_columns(cur):
    """Garante as colunas de localização atual do lote.

    Mantém o backend compatível com bancos já criados antes da remoção da
    tabela MOVIMENTACAO. Roda uma vez por processo: ALTER TABLE pede lock
    exclusivo mesmo com IF NOT EXISTS e, a cada requisição, enfileirava as
    leituras de LOTE_TAGGEADO.
    """
    global _lote_location_columns_ready
    if _lote_location_columns_ready:
        return
    cur.execute("ALTER TABLE LOTE_TAGGEADO ADD COLUMN IF NOT EXISTS camara_id UUID REFERENCES CAMARA(id)")
    cur.execute("ALTER TABLE LOTE_TAGGEADO ADD COLUMN IF NOT EXISTS posicao_vaga INT")
    cur.execute("ALTER TABLE LOTE_TAGGEADO ADD COLUMN IF NOT EXISTS data_entrada TIMESTAMP")
    cur.execute("ALTER TABLE LOTE_TAGGEADO ADD COLUMN IF NOT EXISTS data_saida TIMESTAMP")
    cur.execute("ALTER TABLE LOTE_TAGGEADO ADD COLUMN IF NOT EXISTS vezes_lidas INT")
    cur.execute("UPDATE LOTE_TAGGEADO SET vezes_lidas = 0 WHERE vezes_lidas IS NULL")
    cur.execute("ALTER TABLE LOTE_TAGGEADO ALTER COLUMN vezes_lidas SET DEFAULT 0")
    cur.execute("ALTER TABLE LOTE_TAGGEADO ALTER COLUMN vezes_lidas SET NOT NULL")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_lote_taggeado_camara ON LOTE_TAGGEADO(camara_id)")
    cur.execute(
        """
        DO $$
        BEGIN
            IF to_regclass('public.movimentacao') IS NOT NULL THEN
                UPDATE LOTE_TAGGEADO l
                SET camara_id = m.camara_id,
                    posicao_vaga = m.posicao_vaga,
                    data_entrada = m.data_entrada,
                    data_saida = NULL,
                    status = COALESCE(l.status, 'ATIVO')
                FROM (
                    SELECT DISTINCT ON (epc_tag)
                        epc_tag, camara_id, posicao_vaga, data_entrada
                    FROM MOVIMENTACAO
                    WHERE data_saida IS NULL
                    ORDER BY epc_tag, data_entrada DESC, id DESC
                ) m
                WHERE l.epc_tag = m.epc_tag
                AND l.camara_id IS NULL;
            END IF;
        END $$;
        """
    )
    _lote_location_columns_ready = True

def _ensure_leitura_bruta_movimentacao_column(cur):
    cur.execute("ALTER TABLE LEITURA_BRUTA ADD COLUMN IF NOT EXISTS movimentacao VARCHAR(20)")

def _ensure_movement_history_schema(cur):
    """Garante tabelas append-only para historico analitico de movimentacoes."""
    cur.execute(
        "CREATE TABLE IF NOT EXISTS MOVIMENTACAO_LOTE ("
        "id UUID PRIMARY KEY DEFAULT gen_random_uuid(), "
        "epc_tag VARCHAR(50), "
        "tipo_movimentacao VARCHAR(20) NOT NULL, "
        "camara_origem_id UUID REFERENCES CAMARA(id) ON DELETE SET NULL, "
        "camara_destino_id UUID REFERENCES CAMARA(id) ON DELETE SET NULL, "
        "sensor_id UUID REFERENCES SENSOR(id) ON DELETE SET NULL, "
        "leitura_bruta_id UUID REFERENCES LEITURA_BRUTA(id) ON DELETE SET NULL, "
        "posicao_vaga INT, "
        "quantidade_total_snapshot FLOAT NOT NULL DEFAULT 0, "
        "ocupacao_origem_snapshot INT, "
        "capacidade_origem_snapshot INT, "
        "ocupacao_destino_snapshot INT, "
        "capacidade_destino_snapshot INT, "
        "rssi INT, "
        "origem_evento VARCHAR(30), "
        "data_hora TIMESTAMP DEFAULT CURRENT_TIMESTAMP"
        ")"
    )
    cur.execute(
        "CREATE TABLE IF NOT EXISTS MOVIMENTACAO_LOTE_PRODUTO ("
        "id UUID PRIMARY KEY DEFAULT gen_random_uuid(), "
        "movimentacao_id UUID REFERENCES MOVIMENTACAO_LOTE(id) ON DELETE CASCADE, "
        "produto_tipo_id UUID REFERENCES PRODUTO_TIPO(id) ON DELETE SET NULL, "
        "produto_nome_snapshot VARCHAR(100), "
        "sku_snapshot VARCHAR(50), "
        "unidade_medida_snapshot VARCHAR(20), "
        "quantidade_snapshot FLOAT NOT NULL DEFAULT 0"
        ")"
    )
    cur.execute("CREATE INDEX IF NOT EXISTS idx_movimentacao_lote_epc ON MOVIMENTACAO_LOTE(epc_tag)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_movimentacao_lote_data ON MOVIMENTACAO_LOTE(data_hora)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_movimentacao_lote_destino ON MOVIMENTACAO_LOTE(camara_destino_id, data_hora)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_movimentacao_lote_origem ON MOVIMENTACAO_LOTE(camara_origem_id, data_hora)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_movimentacao_lote_produto_mov ON MOVIMENTACAO_LOTE_PRODUTO(movimentacao_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_movimentacao_lote_produto_produto ON MOVIMENTACAO_LOTE_PRODUTO(produto_tipo_id, movimentacao_id)")

def _camera_occupancy_snapshot(cur, camara_id):
    """Retorna ocupacao e capacidade atuais de uma camara para historico."""
    if not camara_id:
        return None, None

    capacity = _camera_capacity(cur, camara_id)
    cur.execute(
        "SELECT COALESCE(quantidade_atual, 1) "
        "FROM LOTE_TAGGEADO "
        "WHERE camara_id = %s",
        (camara_id,)
    )
    occupied = sum(_batch_size_from_qty(row[0]) for row in cur.fetchall())
    return occupied, capacity

def _lote_product_snapshots(cur, epc_tag):
    """Busca produtos e quantidades do lote para gravar snapshot historico."""
    _ensure_lote_produto_assoc_table(cur)

    cur.execute(
        "SELECT lp.produto_tipo_id, pt.nome, pt.sku, pt.unidade_medida, lp.quantidade "
        "FROM LOTE_PRODUTO_ASSOC lp "
        "LEFT JOIN PRODUTO_TIPO pt ON pt.id = lp.produto_tipo_id "
        "WHERE lp.epc_tag = %s "
        "ORDER BY lp.produto_tipo_id",
        (epc_tag,)
    )
    rows = cur.fetchall()

    if not rows:
        cur.execute(
            "SELECT l.produto_tipo_id, pt.nome, pt.sku, pt.unidade_medida, COALESCE(l.quantidade_atual, 0) "
            "FROM LOTE_TAGGEADO l "
            "LEFT JOIN PRODUTO_TIPO pt ON pt.id = l.produto_tipo_id "
            "WHERE l.epc_tag = %s AND l.produto_tipo_id IS NOT NULL",
            (epc_tag,)
        )
        rows = cur.fetchall()

    products = [
        {
            "produto_tipo_id": row[0],
            "produto_nome_snapshot": row[1],
            "sku_snapshot": row[2],
            "unidade_medida_snapshot": row[3],
            "quantidade_snapshot": float(row[4] or 0),
        }
        for row in rows
    ]

    cur.execute("SELECT COALESCE(quantidade_atual, 0) FROM LOTE_TAGGEADO WHERE epc_tag = %s", (epc_tag,))
    lote_row = cur.fetchone()
    total = float(lote_row[0] or 0) if lote_row else sum(item["quantidade_snapshot"] for item in products)
    return products, total

def _record_lote_movement(
    cur,
    epc_tag,
    tipo_movimentacao,
    camara_origem_id=None,
    camara_destino_id=None,
    sensor_id=None,
    leitura_bruta_id=None,
    posicao_vaga=None,
    rssi=None,
    origem_evento=None,
):
    """Grava uma movimentacao e o snapshot dos produtos para analise futura."""
    _ensure_movement_history_schema(cur)
    products, quantidade_total = _lote_product_snapshots(cur, epc_tag)
    origem_ocupacao, origem_capacidade = _camera_occupancy_snapshot(cur, camara_origem_id)
    destino_ocupacao, destino_capacidade = _camera_occupancy_snapshot(cur, camara_destino_id)

    cur.execute(
        "INSERT INTO MOVIMENTACAO_LOTE ("
        "epc_tag, tipo_movimentacao, camara_origem_id, camara_destino_id, sensor_id, "
        "leitura_bruta_id, posicao_vaga, quantidade_total_snapshot, "
        "ocupacao_origem_snapshot, capacidade_origem_snapshot, "
        "ocupacao_destino_snapshot, capacidade_destino_snapshot, rssi, origem_evento"
        ") VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
        "RETURNING id",
        (
            epc_tag,
            tipo_movimentacao,
            camara_origem_id,
            camara_destino_id,
            sensor_id,
            leitura_bruta_id,
            posicao_vaga,
            quantidade_total,
            origem_ocupacao,
            origem_capacidade,
            destino_ocupacao,
            destino_capacidade,
            rssi,
            origem_evento,
        )
    )
    movimentacao_id = cur.fetchone()[0]

    for product in products:
        cur.execute(
            "INSERT INTO MOVIMENTACAO_LOTE_PRODUTO ("
            "movimentacao_id, produto_tipo_id, produto_nome_snapshot, sku_snapshot, "
            "unidade_medida_snapshot, quantidade_snapshot"
            ") VALUES (%s, %s, %s, %s, %s, %s)",
            (
                movimentacao_id,
                product["produto_tipo_id"],
                product["produto_nome_snapshot"],
                product["sku_snapshot"],
                product["unidade_medida_snapshot"],
                product["quantidade_snapshot"],
            )
        )

    return movimentacao_id

def _ensure_endereco_schema(cur):
    """Garante a tabela ENDERECO e o vinculo opcional em PREDIO.

    Mantem compatibilidade com bancos criados antes da granularizacao do
    endereco, inclusive quando a tela de infraestrutura carrega antes de uma
    migracao manual ser aplicada.
    """
    cur.execute(
        "CREATE TABLE IF NOT EXISTS ENDERECO ("
        "id UUID PRIMARY KEY DEFAULT gen_random_uuid(), "
        "cep VARCHAR(9), "
        "logradouro VARCHAR(150), "
        "numero VARCHAR(20), "
        "complemento VARCHAR(100), "
        "bairro VARCHAR(100), "
        "cidade VARCHAR(100), "
        "estado VARCHAR(100)"
        ")"
    )
    cur.execute("ALTER TABLE PREDIO ADD COLUMN IF NOT EXISTS endereco_id UUID REFERENCES ENDERECO(id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_predio_endereco ON PREDIO(endereco_id)")

def _normalize_endereco_data(endereco_data=None, endereco=None):
    """Normaliza dados granulares de endereco recebidos da API."""
    data = endereco_data or {}
    normalized = {
        "cep": (data.get("cep") or "").strip() or None,
        "logradouro": (data.get("logradouro") or endereco or "").strip() or None,
        "numero": (data.get("numero") or "").strip() or None,
        "complemento": (data.get("complemento") or "").strip() or None,
        "bairro": (data.get("bairro") or "").strip() or None,
        "cidade": (data.get("cidade") or "").strip() or None,
        "estado": (data.get("estado") or "").strip() or None,
    }
    if not any(normalized.values()):
        return None
    return normalized

def _format_endereco(endereco):
    """Monta o endereco legivel usado nas tabelas e filtros."""
    if not endereco:
        return None

    line = ", ".join(
        part for part in [endereco.get("logradouro"), endereco.get("numero")] if part
    )
    if endereco.get("complemento"):
        line = f"{line} - {endereco['complemento']}" if line else endereco["complemento"]

    city_state = " - ".join(part for part in [endereco.get("cidade"), endereco.get("estado")] if part)
    pieces = [part for part in [line, endereco.get("bairro"), city_state, endereco.get("cep")] if part]
    return ", ".join(pieces) if pieces else None

def _upsert_endereco(cur, endereco_data=None, endereco=None, current_endereco_id=None):
    """Insere ou atualiza o endereco granular e retorna id, texto e dict."""
    normalized = _normalize_endereco_data(endereco_data, endereco)
    if not normalized:
        return None, None, None

    values = (
        normalized["cep"],
        normalized["logradouro"],
        normalized["numero"],
        normalized["complemento"],
        normalized["bairro"],
        normalized["cidade"],
        normalized["estado"],
    )

    if current_endereco_id:
        cur.execute(
            "UPDATE ENDERECO SET cep = %s, logradouro = %s, numero = %s, complemento = %s, "
            "bairro = %s, cidade = %s, estado = %s WHERE id = %s "
            "RETURNING id, cep, logradouro, numero, complemento, bairro, cidade, estado",
            (*values, current_endereco_id)
        )
        row = cur.fetchone()
        if row:
            endereco_row = {
                "id": row[0],
                "cep": row[1],
                "logradouro": row[2],
                "numero": row[3],
                "complemento": row[4],
                "bairro": row[5],
                "cidade": row[6],
                "estado": row[7],
            }
            return row[0], _format_endereco(endereco_row), endereco_row

    cur.execute(
        "INSERT INTO ENDERECO (cep, logradouro, numero, complemento, bairro, cidade, estado) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s) "
        "RETURNING id, cep, logradouro, numero, complemento, bairro, cidade, estado",
        values
    )
    row = cur.fetchone()
    endereco_row = {
        "id": row[0],
        "cep": row[1],
        "logradouro": row[2],
        "numero": row[3],
        "complemento": row[4],
        "bairro": row[5],
        "cidade": row[6],
        "estado": row[7],
    }
    return row[0], _format_endereco(endereco_row), endereco_row

def fetch_batch(limit=50, offset=0, busca=None):
    """Lista uma página de lotes taggeados com produtos, quantidades e localização.

    Parâmetros:
        limit: quantidade máxima de lotes na página.
        offset: quantos lotes pular, na ordem de EPC.
        busca: texto opcional procurado no EPC, no status e no nome/SKU dos produtos.

    Retorna {"total": lotes que atendem à busca, "total_geral": todos os lotes,
    "lotes": lista da página}. A paginação é feita no banco porque a base pode
    ter centenas de milhares de lotes.
    """
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        _ensure_lote_produto_assoc_table(cur)
        _ensure_lote_location_columns(cur)

        filtro_sql, filtro_params = _lote_busca_filter(busca)
        cur.execute(f"SELECT COUNT(*) FROM LOTE_TAGGEADO l WHERE {filtro_sql}", filtro_params)
        total = cur.fetchone()[0]
        if busca:
            cur.execute("SELECT COUNT(*) FROM LOTE_TAGGEADO")
            total_geral = cur.fetchone()[0]
        else:
            total_geral = total

        cur.execute(
            "SELECT l.epc_tag, l.produto_tipo_id, l.quantidade_atual, l.status, "
            "COALESCE(c_atual.nome, 'Desconhecido'), l.data_entrada, "
            "COALESCE(prod_assoc.produto_ids, CASE WHEN l.produto_tipo_id IS NOT NULL THEN ARRAY[l.produto_tipo_id::TEXT]::TEXT[] ELSE ARRAY[]::TEXT[] END), "
            "COALESCE(prod_assoc.produto_nomes, CASE WHEN pt_legacy.nome IS NOT NULL THEN ARRAY[pt_legacy.nome]::TEXT[] ELSE ARRAY[]::TEXT[] END), "
            "COALESCE(prod_assoc.produto_quantidades, CASE WHEN pt_legacy.nome IS NOT NULL THEN ARRAY[COALESCE(l.quantidade_atual, 1)]::FLOAT[] ELSE ARRAY[]::FLOAT[] END), "
            "COALESCE(prod_assoc.quantidade_total, COALESCE(l.quantidade_atual, 0)) "
            f"FROM (SELECT * FROM LOTE_TAGGEADO l WHERE {filtro_sql} ORDER BY l.epc_tag LIMIT %s OFFSET %s) l "
            "LEFT JOIN PRODUTO_TIPO pt_legacy ON pt_legacy.id = l.produto_tipo_id "
            "LEFT JOIN LATERAL ("
            "  SELECT ARRAY_AGG(lp.produto_tipo_id::TEXT ORDER BY lp.produto_tipo_id) AS produto_ids, "
            "  ARRAY_AGG(COALESCE(pt.nome, 'Produto sem nome') ORDER BY lp.produto_tipo_id) AS produto_nomes, "
            "  ARRAY_AGG(lp.quantidade ORDER BY lp.produto_tipo_id) AS produto_quantidades, "
            "  SUM(lp.quantidade) AS quantidade_total "
            "  FROM LOTE_PRODUTO_ASSOC lp "
            "  LEFT JOIN PRODUTO_TIPO pt ON pt.id = lp.produto_tipo_id "
            "  WHERE lp.epc_tag = l.epc_tag"
            ") prod_assoc ON TRUE "
            "LEFT JOIN CAMARA c_atual ON c_atual.id = l.camara_id "
            "ORDER BY l.epc_tag",
            (*filtro_params, limit, offset),
        )
        rows = cur.fetchall()
        conn.commit()
        lotes = [
            {
                "id": row[0],
                "nome": f"{', '.join(row[7]) if row[7] else 'Lote sem produto'} ({row[0]})",
                "epc_tag": row[0],
                "produto_tipo_id": (row[6][0] if row[6] else row[1]),
                "produto_tipo_ids": row[6] or [],
                "quantidade_atual": row[9],
                "status": row[3],
                "produto_nome": ', '.join(row[7]) if row[7] else 'Lote sem produto',
                "produto_nomes": row[7] or [],
                "produto_assoc": [
                    {
                        "produto_tipo_id": produto_id,
                        "produto_nome": produto_nome,
                        "quantidade": quantidade
                    }
                    for produto_id, produto_nome, quantidade in zip(row[6] or [], row[7] or [], row[8] or [])
                ],
                "local_atual": row[4],
                "local_desde": row[5].strftime("%Y-%m-%d %H:%M:%S") if row[5] else None
            }
            for row in rows
        ]
        return {"total": total, "total_geral": total_geral, "lotes": lotes}
    finally:
        cur.close()
        release_db_connection(conn)

def _lote_busca_filter(busca):
    """Monta o WHERE (alias ``l``) da busca de lotes e seus parâmetros.

    Os produtos que casam com a busca são resolvidos primeiro (tabela pequena)
    e depois usados nos índices de LOTE_PRODUTO_ASSOC, evitando avaliar o
    nome do produto para cada um dos lotes.
    """
    if not busca:
        return "TRUE", ()
    padrao = f"%{busca}%"
    produtos_sql = "SELECT id FROM PRODUTO_TIPO WHERE nome ILIKE %s OR sku ILIKE %s"
    return (
        "(l.epc_tag ILIKE %s OR l.status ILIKE %s "
        f"OR l.produto_tipo_id IN ({produtos_sql}) "
        f"OR l.epc_tag IN (SELECT epc_tag FROM LOTE_PRODUTO_ASSOC WHERE produto_tipo_id IN ({produtos_sql})))",
        (padrao, padrao, padrao, padrao, padrao, padrao),
    )

def fetch_produtos():
    """Busca tipos de produtos em formato compacto para seletores.

    Retorna id, nome, SKU e unidade de medida de todos os produtos, sem a
    contagem de lotes, que é a parte cara da listagem completa.
    """
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute(
            "SELECT id, nome, sku, unidade_medida FROM PRODUTO_TIPO ORDER BY nome"
        )
        return [
            {"id": row[0], "nome": row[1], "sku": row[2], "unidade_medida": row[3]}
            for row in cur.fetchall()
        ]
    finally:
        cur.close()
        release_db_connection(conn)

def fetch_camaras():
    """Busca câmaras cadastradas para uso em listas e formulários.

    Retorna uma lista de dicionários com id e nome de cada câmara.
    """
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT id, nome FROM CAMARA")
        return [{"id": row[0], "nome": row[1]} for row in cur.fetchall()]
    finally:
        cur.close()
        release_db_connection(conn)

def fetch_clientes():
    """Lista clientes cadastrados com nome e CPF/CNPJ.

    Retorna os registros ordenados por id, usando um nome padrão quando vazio.
    """
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute(
            "SELECT id, COALESCE(nome_razao_social, 'Cliente sem nome'), cpf_cnpj "
            "FROM CLIENTE ORDER BY id"
        )
        return [
            {
                "id": row[0],
                "nome": row[1],
                "cpf_cnpj": row[2]
            }
            for row in cur.fetchall()
        ]
    finally:
        cur.close()
        release_db_connection(conn)

def create_cliente(cpf_cnpj=None, nome_razao_social=None):
    """Cria um cliente.

    Parâmetros:
        cpf_cnpj: documento já validado ou opcional.
        nome_razao_social: nome exibido para o cliente.

    Retorna o cliente criado com id, documento e nome normalizado.
    """
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        normalized_cpf_cnpj = (cpf_cnpj or '').strip() or None
        normalized_nome = (nome_razao_social or '').strip() or None

        cur.execute(
            "INSERT INTO CLIENTE (cpf_cnpj, nome_razao_social) "
            "VALUES (%s, %s) RETURNING id, cpf_cnpj, nome_razao_social",
            (normalized_cpf_cnpj, normalized_nome)
        )
        row = cur.fetchone()
        conn.commit()
        return {
            "id": row[0],
            "cpf_cnpj": row[1],
            "nome_razao_social": row[2],
            "nome": row[2] or 'Cliente sem nome'
        }
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        release_db_connection(conn)

def update_cliente(cliente_id, cpf_cnpj=None, nome_razao_social=None):
    """Atualiza os dados cadastrais de um cliente existente.

    Parâmetros:
        cliente_id: id do cliente a alterar.
        cpf_cnpj: novo documento ou None.
        nome_razao_social: novo nome/razão social ou None.

    Lança ValueError quando o cliente não existe.
    """
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        normalized_cpf_cnpj = (cpf_cnpj or '').strip() or None
        normalized_nome = (nome_razao_social or '').strip() or None

        cur.execute(
            "UPDATE CLIENTE SET cpf_cnpj = %s, nome_razao_social = %s "
            "WHERE id = %s RETURNING id, cpf_cnpj, nome_razao_social",
            (normalized_cpf_cnpj, normalized_nome, cliente_id)
        )
        row = cur.fetchone()
        if not row:
            raise ValueError("Cliente not found")

        conn.commit()
        return {
            "id": row[0],
            "cpf_cnpj": row[1],
            "nome_razao_social": row[2],
            "nome": row[2] or 'Cliente sem nome'
        }
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        release_db_connection(conn)

def delete_cliente(cliente_id):
    """Remove um cliente quando não há vínculos impeditivos.

    Parâmetros:
        cliente_id: id do cliente a excluir.

    Desvincula usuários ligados ao cliente e retorna o id removido.
    """
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT COUNT(*) FROM PRODUTO_TIPO WHERE cliente_id = %s", (cliente_id,))
        if cur.fetchone()[0] > 0:
            raise ValueError("Cannot delete cliente with existing produtos")

        cur.execute("SELECT COUNT(*) FROM DISPOSITIVO WHERE cliente_id = %s", (cliente_id,))
        if cur.fetchone()[0] > 0:
            raise ValueError("Cannot delete cliente with existing dispositivos")

        # Usuários não impedem a exclusão do cliente: apenas desvinculamos o relacionamento.
        cur.execute("UPDATE USUARIO SET cliente_id = NULL WHERE cliente_id = %s", (cliente_id,))
        usuarios_desvinculados = cur.rowcount

        cur.execute("DELETE FROM CLIENTE WHERE id = %s RETURNING id", (cliente_id,))
        row = cur.fetchone()
        if not row:
            raise ValueError("Cliente not found")

        conn.commit()
        return {"id": row[0], "usuarios_desvinculados": usuarios_desvinculados}
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        release_db_connection(conn)

def create_predio(nome, endereco=None, endereco_data=None):
    """Cria um prédio para agrupar câmaras.

    Parâmetros:
        nome: nome obrigatório do prédio.
        endereco: endereço opcional.

    Retorna o prédio criado.
    """
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        _ensure_endereco_schema(cur)
        endereco_id, endereco_texto, endereco_row = _upsert_endereco(cur, endereco_data, endereco)
        legacy_endereco = endereco_texto or (endereco or None)

        cur.execute(
            "INSERT INTO PREDIO (nome, endereco, endereco_id) "
            "VALUES (%s, %s, %s) RETURNING id, nome, endereco, endereco_id",
            (nome, legacy_endereco, endereco_id)
        )
        row = cur.fetchone()
        conn.commit()
        return {
            "id": row[0],
            "nome": row[1],
            "endereco": row[2],
            "endereco_id": row[3],
            "endereco_detalhes": endereco_row
        }
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        release_db_connection(conn)

def create_camara(predio_id, nome, capacidade_vagas=None):
    """Cria uma câmara vinculada a um prédio existente.

    Parâmetros:
        predio_id: id do prédio pai.
        nome: nome da câmara.
        capacidade_vagas: limite opcional de vagas.

    Valida a existência do prédio antes da inserção.
    """
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT 1 FROM PREDIO WHERE id = %s", (predio_id,))
        if not cur.fetchone():
            raise ValueError("Predio not found")

        cur.execute(
            "INSERT INTO CAMARA (predio_id, nome, capacidade_vagas) "
            "VALUES (%s, %s, %s) RETURNING id, predio_id, nome, capacidade_vagas",
            (predio_id, nome, capacidade_vagas)
        )
        row = cur.fetchone()
        conn.commit()
        return {
            "id": row[0],
            "predio_id": row[1],
            "nome": row[2],
            "capacidade_vagas": row[3]
        }
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        release_db_connection(conn)

def create_sensor(camara_id, modelo='PN5180', ativo=True):
    """Cria um sensor em uma câmara.

    Parâmetros:
        camara_id: id da câmara onde o sensor será instalado.
        modelo: modelo do sensor, com padrão PN5180.
        ativo: indica se o sensor começa ativo.

    Associa automaticamente o primeiro dispositivo ativo, se houver.
    """
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT 1 FROM CAMARA WHERE id = %s", (camara_id,))
        if not cur.fetchone():
            raise ValueError("Camara not found")

        # Auto-assign to the first active dispositivo
        cur.execute("SELECT id FROM DISPOSITIVO WHERE ativo = TRUE ORDER BY id LIMIT 1")
        disp_row = cur.fetchone()
        dispositivo_id = disp_row[0] if disp_row else None

        cur.execute(
            "INSERT INTO SENSOR (camara_id, modelo, dispositivo_id, ativo) "
            "VALUES (%s, %s, %s, %s) RETURNING id, camara_id, modelo, dispositivo_id, ativo",
            (camara_id, modelo, dispositivo_id, ativo)
        )
        row = cur.fetchone()
        conn.commit()
        return {
            "id": row[0],
            "camara_id": row[1],
            "modelo": row[2],
            "dispositivo_id": row[3],
            "ativo": row[4]
        }
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        release_db_connection(conn)

def update_predio(predio_id, nome, endereco=None, endereco_data=None):
    """Atualiza nome e endereço de um prédio.

    Parâmetros:
        predio_id: id do prédio.
        nome: novo nome obrigatório.
        endereco: novo endereço opcional.
    """
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        _ensure_endereco_schema(cur)
        cur.execute("SELECT endereco_id FROM PREDIO WHERE id = %s", (predio_id,))
        existing_row = cur.fetchone()
        if not existing_row:
            raise ValueError("Predio not found")

        endereco_id, endereco_texto, endereco_row = _upsert_endereco(
            cur,
            endereco_data,
            endereco,
            existing_row[0]
        )
        legacy_endereco = endereco_texto or (endereco or None)

        cur.execute(
            "UPDATE PREDIO SET nome = %s, endereco = %s, endereco_id = %s "
            "WHERE id = %s RETURNING id, nome, endereco, endereco_id",
            (nome, legacy_endereco, endereco_id, predio_id)
        )
        row = cur.fetchone()
        if not row:
            raise ValueError("Predio not found")

        conn.commit()
        return {
            "id": row[0],
            "nome": row[1],
            "endereco": row[2],
            "endereco_id": row[3],
            "endereco_detalhes": endereco_row
        }
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        release_db_connection(conn)

def delete_predio(predio_id):
    """Exclui um prédio sem câmaras associadas.

    Parâmetros:
        predio_id: id do prédio.

    Lança ValueError se houver câmaras dependentes ou se o prédio não existir.
    """
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT COUNT(*) FROM CAMARA WHERE predio_id = %s", (predio_id,))
        if cur.fetchone()[0] > 0:
            raise ValueError("Cannot delete predio with existing camaras")

        cur.execute("DELETE FROM PREDIO WHERE id = %s RETURNING id", (predio_id,))
        row = cur.fetchone()
        if not row:
            raise ValueError("Predio not found")

        conn.commit()
        return {"id": row[0]}
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        release_db_connection(conn)

def update_camara(camara_id, predio_id, nome, capacidade_vagas=None):
    """Atualiza uma câmara e seu prédio de vínculo.

    Parâmetros:
        camara_id: id da câmara.
        predio_id: id do prédio válido.
        nome: novo nome da câmara.
        capacidade_vagas: nova capacidade opcional.
    """
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT 1 FROM CAMARA WHERE id = %s", (camara_id,))
        if not cur.fetchone():
            raise ValueError("Camara not found")

        cur.execute("SELECT 1 FROM PREDIO WHERE id = %s", (predio_id,))
        if not cur.fetchone():
            raise ValueError("Predio not found")

        cur.execute(
            "UPDATE CAMARA SET predio_id = %s, nome = %s, capacidade_vagas = %s "
            "WHERE id = %s RETURNING id, predio_id, nome, capacidade_vagas",
            (predio_id, nome, capacidade_vagas, camara_id)
        )
        row = cur.fetchone()

        conn.commit()
        return {
            "id": row[0],
            "predio_id": row[1],
            "nome": row[2],
            "capacidade_vagas": row[3]
        }
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        release_db_connection(conn)

def delete_camara(camara_id):
    """Exclui uma câmara quando não há sensores ou movimentações vinculadas.

    Parâmetros:
        camara_id: id da câmara.
    """
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        _ensure_lote_location_columns(cur)

        cur.execute("SELECT COUNT(*) FROM SENSOR WHERE camara_id = %s", (camara_id,))
        if cur.fetchone()[0] > 0:
            raise ValueError("Cannot delete camara with existing sensores")

        cur.execute("SELECT COUNT(*) FROM LOTE_TAGGEADO WHERE camara_id = %s", (camara_id,))
        if cur.fetchone()[0] > 0:
            raise ValueError("Cannot delete camara with existing lotes")

        cur.execute("DELETE FROM CAMARA WHERE id = %s RETURNING id", (camara_id,))
        row = cur.fetchone()
        if not row:
            raise ValueError("Camara not found")

        conn.commit()
        return {"id": row[0]}
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        release_db_connection(conn)

def update_sensor(sensor_id, camara_id, modelo='PN5180', ativo=True):
    """Atualiza dados operacionais de um sensor.

    Parâmetros:
        sensor_id: id do sensor.
        camara_id: nova câmara vinculada.
        modelo: modelo do sensor.
        ativo: status ativo/inativo.
    """
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT 1 FROM SENSOR WHERE id = %s", (sensor_id,))
        if not cur.fetchone():
            raise ValueError("Sensor not found")

        cur.execute("SELECT 1 FROM CAMARA WHERE id = %s", (camara_id,))
        if not cur.fetchone():
            raise ValueError("Camara not found")

        cur.execute(
            "UPDATE SENSOR SET camara_id = %s, modelo = %s, ativo = %s "
            "WHERE id = %s RETURNING id, camara_id, modelo, dispositivo_id, ativo",
            (camara_id, modelo, ativo, sensor_id)
        )
        row = cur.fetchone()

        conn.commit()
        return {
            "id": row[0],
            "camara_id": row[1],
            "modelo": row[2],
            "dispositivo_id": row[3],
            "ativo": row[4]
        }
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        release_db_connection(conn)

def delete_sensor(sensor_id):
    """Remove um sensor sem leituras brutas associadas.

    Parâmetros:
        sensor_id: id do sensor.
    """
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT COUNT(*) FROM LEITURA_BRUTA WHERE sensor_id = %s", (sensor_id,))
        if cur.fetchone()[0] > 0:
            raise ValueError("Cannot delete sensor with existing leituras")

        cur.execute("DELETE FROM SENSOR WHERE id = %s RETURNING id", (sensor_id,))
        row = cur.fetchone()
        if not row:
            raise ValueError("Sensor not found")

        conn.commit()
        return {"id": row[0]}
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        release_db_connection(conn)

def process_tag_event(epc_tag, sensor_id, event, rssi):
    """Processa uma leitura RFID enviada por um sensor.

    Parâmetros:
        epc_tag: identificador EPC do lote.
        sensor_id: sensor que fez a leitura.
        event: tipo do evento, como ARRIVED ou REMOVED.
        rssi: intensidade do sinal registrada.

    Registra a leitura bruta, cria o lote se necessário e abre/fecha
    movimentações conforme o evento.
    """
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        normalized_event = str(event or '').upper()
        if normalized_event == 'REMOVED':
            return True, "Removal ignored; next read toggles chamber state"

        _ensure_lote_location_columns(cur)
        _ensure_leitura_bruta_movimentacao_column(cur)
        _ensure_movement_history_schema(cur)

        # 1. Find associated camera
        cur.execute("SELECT camara_id FROM SENSOR WHERE id = %s", (sensor_id,))
        camara_res = cur.fetchone()
        if not camara_res:
            return False, "Sensor not found in DB"
        camara_id = camara_res[0]

        cur.execute(
            """
            SELECT 1
            FROM LEITURA_BRUTA
            WHERE epc_tag = %s
              AND sensor_id = %s
              AND data_hora >= NOW() - (%s * INTERVAL '1 second')
            ORDER BY data_hora DESC
            LIMIT 1
            """,
            (epc_tag, sensor_id, TAG_ARRIVAL_DEBOUNCE_SECONDS)
        )
        if cur.fetchone():
            conn.commit()
            return True, "Duplicate arrival ignored"

        # 2. Ensure tag exists
        cur.execute(
            "INSERT INTO LOTE_TAGGEADO (epc_tag, status, vezes_lidas) "
            "VALUES (%s, %s, 0) ON CONFLICT (epc_tag) DO NOTHING",
            (epc_tag, 'AGUARDANDO')
        )

        cur.execute(
            "SELECT camara_id, quantidade_atual, posicao_vaga FROM LOTE_TAGGEADO WHERE epc_tag = %s FOR UPDATE",
            (epc_tag,)
        )
        lote_row = cur.fetchone()
        current_camara_id = lote_row[0]
        quantidade_atual = lote_row[1]
        current_posicao_vaga = lote_row[2]
        movimentacao = 'Saída' if current_camara_id == camara_id else 'Entrada'

        if current_camara_id == camara_id:
            camara_origem_id = current_camara_id
            camara_destino_id = None
            movement_posicao_vaga = current_posicao_vaga
            cur.execute(
                "UPDATE LOTE_TAGGEADO "
                "SET camara_id = NULL, posicao_vaga = NULL, data_saida = NOW(), "
                "status = %s, vezes_lidas = COALESCE(vezes_lidas, 0) + 1 "
                "WHERE epc_tag = %s",
                ('SAIU', epc_tag)
            )
            _repack_lotes_na_camara(cur, camara_id, strict=False)
        else:
            batch_size = _batch_size_from_qty(quantidade_atual)
            pos_vaga = _find_available_slot(cur, camara_id, batch_size, exclude_epc=epc_tag)
            if pos_vaga is None:
                conn.rollback()
                return False, "No available slots in camara"

            previous_camara_id = current_camara_id
            camara_origem_id = previous_camara_id
            camara_destino_id = camara_id
            movement_posicao_vaga = pos_vaga
            cur.execute(
                "UPDATE LOTE_TAGGEADO "
                "SET camara_id = %s, posicao_vaga = %s, data_entrada = NOW(), data_saida = NULL, "
                "status = %s, vezes_lidas = COALESCE(vezes_lidas, 0) + 1 "
                "WHERE epc_tag = %s",
                (camara_id, pos_vaga, 'ATIVO', epc_tag)
            )
            if previous_camara_id:
                _repack_lotes_na_camara(cur, previous_camara_id, strict=False)
            _repack_lotes_na_camara(cur, camara_id)

        cur.execute(
            "INSERT INTO LEITURA_BRUTA (epc_tag, sensor_id, rssi, movimentacao) "
            "VALUES (%s, %s, %s, %s) RETURNING id",
            (epc_tag, sensor_id, rssi, movimentacao)
        )
        leitura_bruta_id = cur.fetchone()[0]

        _record_lote_movement(
            cur,
            epc_tag=epc_tag,
            tipo_movimentacao=movimentacao,
            camara_origem_id=camara_origem_id,
            camara_destino_id=camara_destino_id,
            sensor_id=sensor_id,
            leitura_bruta_id=leitura_bruta_id,
            posicao_vaga=movement_posicao_vaga,
            rssi=rssi,
            origem_evento='RFID',
        )

        conn.commit()
        return True, f"{movimentacao} processed successfully"
    except Exception as e:
        conn.rollback()
        raise e
    finally:
        cur.close()
        release_db_connection(conn)

def fetch_dashboard_data(inicio=None, fim=None):
    """Monta os indicadores usados pelo dashboard.

    Retorna totais de câmaras, sensores e lotes, o total de movimentações em
    ``[inicio, fim)`` (limites opcionais) e as 10 movimentações mais recentes
    desse mesmo período, formatadas para a interface.
    """
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        _ensure_lote_location_columns(cur)
        _ensure_leitura_bruta_movimentacao_column(cur)

        cur.execute("SELECT COUNT(*) FROM CAMARA")
        total_camaras = cur.fetchone()[0]
        
        cur.execute("SELECT COUNT(*) FROM SENSOR")
        total_sensores = cur.fetchone()[0]

        # epc_tag é a chave primária: COUNT(*) é equivalente e evita ordenar 500 mil+ EPCs.
        cur.execute("SELECT COUNT(*) FROM LOTE_TAGGEADO")
        total_lotes = cur.fetchone()[0]

        period_sql = "(%s::timestamp IS NULL OR data_hora >= %s) AND (%s::timestamp IS NULL OR data_hora < %s)"
        period_params = (inicio, inicio, fim, fim)

        cur.execute(f"SELECT COUNT(*) FROM MOVIMENTACAO_LOTE WHERE {period_sql}", period_params)
        total_movimentacoes = cur.fetchone()[0]

        cur.execute(
            f"""
            SELECT m.id,
                   pt.id,
                   COALESCE(pt.nome, mp.produto_nome_snapshot, m.epc_tag),
                   COALESCE(cd.nome, co.nome, 'Desconhecido'),
                   c.nome_razao_social,
                   COALESCE(m.tipo_movimentacao, '-'),
                   m.data_hora
            FROM (
                SELECT * FROM MOVIMENTACAO_LOTE
                WHERE {period_sql}
                ORDER BY data_hora DESC LIMIT 10
            ) m
            LEFT JOIN LATERAL (
                SELECT produto_tipo_id, produto_nome_snapshot
                FROM MOVIMENTACAO_LOTE_PRODUTO
                WHERE movimentacao_id = m.id
                ORDER BY produto_nome_snapshot
                LIMIT 1
            ) mp ON TRUE
            LEFT JOIN LOTE_TAGGEADO l ON l.epc_tag = m.epc_tag
            LEFT JOIN PRODUTO_TIPO pt ON pt.id = COALESCE(mp.produto_tipo_id, l.produto_tipo_id)
            LEFT JOIN CLIENTE c ON c.id = pt.cliente_id
            LEFT JOIN CAMARA cd ON cd.id = m.camara_destino_id
            LEFT JOIN CAMARA co ON co.id = m.camara_origem_id
            ORDER BY m.data_hora DESC
            """,
            period_params,
        )
        movimentacoes = []
        for row in cur.fetchall():
            movimentacoes.append({
                "id": str(row[0]),
                "produto_id": str(row[1]) if row[1] else None,
                "produto": row[2],
                "camara": row[3],
                "cliente": row[4],
                "movimentacao": row[5],
                "data": row[6].strftime("%Y-%m-%d %H:%M:%S") if row[6] else None
            })

        result = {
            "total_camaras": total_camaras,
            "total_sensores": total_sensores,
            "total_lotes": total_lotes,
            "total_movimentacoes": total_movimentacoes,
            "ultimas_movimentacoes": movimentacoes
        }
        conn.commit()
        return result
    finally:
        cur.close()
        release_db_connection(conn)

def fetch_infraestrutura_data():
    """Monta dados consolidados da página de infraestrutura.

    Retorna contadores e listas de sensores, prédios e câmaras já agregadas
    com nomes e status para exibição.
    """
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        _ensure_endereco_schema(cur)

        cur.execute("SELECT COUNT(*) FROM PREDIO")
        total_predios = cur.fetchone()[0]

        cur.execute("SELECT COUNT(*) FROM CAMARA")
        total_camaras = cur.fetchone()[0]
        
        cur.execute("SELECT COUNT(*) FROM SENSOR")
        total_sensores = cur.fetchone()[0]

        cur.execute("SELECT COUNT(*) FROM SENSOR WHERE ativo = TRUE")
        sensores_ativos = cur.fetchone()[0]
        
        cur.execute(
            "SELECT s.id, s.camara_id, s.modelo, s.dispositivo_id, c.nome, s.ativo, "
            "COALESCE(d.nome, '-') "
            "FROM SENSOR s "
            "JOIN CAMARA c ON s.camara_id = c.id "
            "LEFT JOIN DISPOSITIVO d ON s.dispositivo_id = d.id "
            "ORDER BY s.id DESC"
        )
        sensores = []
        for row in cur.fetchall():
            sensores.append({
                "id": row[0],
                "camara_id": row[1],
                "modelo": row[2],
                "dispositivo_id": row[3],
                "camara": row[4],
                "status": "Ativo" if row[5] else "Inativo",
                "ativo": row[5],
                "dispositivo": row[6]
            })

        cur.execute(
            "SELECT p.id, p.nome, "
            "COALESCE(NULLIF(CONCAT_WS(', ', "
            "NULLIF(CONCAT_WS(', ', e.logradouro, e.numero), ''), "
            "NULLIF(e.complemento, ''), "
            "NULLIF(e.bairro, ''), "
            "NULLIF(CONCAT_WS(' - ', e.cidade, e.estado), ''), "
            "NULLIF(e.cep, '')"
            "), ''), p.endereco, '-'), "
            "COUNT(c.id), e.id, e.cep, e.logradouro, e.numero, e.complemento, e.bairro, e.cidade, e.estado "
            "FROM PREDIO p "
            "LEFT JOIN ENDERECO e ON e.id = p.endereco_id "
            "LEFT JOIN CAMARA c ON c.predio_id = p.id "
            "GROUP BY p.id, p.nome, p.endereco, e.id, e.cep, e.logradouro, e.numero, e.complemento, e.bairro, e.cidade, e.estado "
            "ORDER BY p.id DESC"
        )
        predios = []
        for row in cur.fetchall():
            predios.append({
                "id": row[0],
                "nome": row[1],
                "endereco": row[2],
                "total_camaras": row[3],
                "endereco_id": row[4],
                "endereco_detalhes": {
                    "id": row[4],
                    "cep": row[5],
                    "logradouro": row[6],
                    "numero": row[7],
                    "complemento": row[8],
                    "bairro": row[9],
                    "cidade": row[10],
                    "estado": row[11],
                } if row[4] else None
            })

        cur.execute(
            "SELECT c.id, c.predio_id, c.nome, p.nome, COALESCE(c.capacidade_vagas, 0), "
            "COUNT(s.id), COALESCE(SUM(CASE WHEN s.ativo THEN 1 ELSE 0 END), 0) "
            "FROM CAMARA c "
            "JOIN PREDIO p ON p.id = c.predio_id "
            "LEFT JOIN SENSOR s ON s.camara_id = c.id "
            "GROUP BY c.id, c.predio_id, c.nome, p.nome, c.capacidade_vagas "
            "ORDER BY c.id DESC"
        )
        camaras = []
        for row in cur.fetchall():
            camaras.append({
                "id": row[0],
                "predio_id": row[1],
                "nome": row[2],
                "predio": row[3],
                "capacidade_vagas": row[4],
                "total_sensores": row[5],
                "sensores_ativos": row[6]
            })

        result = {
            "total_predios": total_predios,
            "total_camaras": total_camaras,
            "total_sensores": total_sensores,
            "sensores_ativos": sensores_ativos,
            "lista_sensores": sensores,
            "lista_predios": predios,
            "lista_camaras": camaras
        }
        conn.commit()
        return result
    finally:
        cur.close()
        release_db_connection(conn)

def fetch_pagina_produtos_data(limit=None, offset=0, busca=None):
    """Monta dados da página de produtos e lotes sem produto.

    Parâmetros:
        limit: tamanho da página; None devolve todos os produtos.
        offset: quantos produtos pular, na ordem de nome.
        busca: texto opcional procurado no ID, nome, SKU, unidade e cliente.

    Retorna {"produtos", "total" (que atendem à busca), "total_geral",
    "lotes_sem_produto"}. Os produtos trazem cliente, SKU, unidade e contagem
    de lotes; lotes_sem_produto lista EPCs ainda sem produto válido.
    """
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        _ensure_lote_produto_assoc_table(cur)
        _ensure_lote_location_columns(cur)

        filtro_sql, filtro_params = _produto_busca_filter(busca)
        cur.execute(
            "SELECT COUNT(*) FILTER (WHERE " + filtro_sql + "), COUNT(*) "
            "FROM PRODUTO_TIPO pt LEFT JOIN CLIENTE c ON c.id = pt.cliente_id",
            filtro_params,
        )
        total, total_geral = cur.fetchone()

        cur.execute(
            "WITH pagina AS ("
            "  SELECT pt.id, pt.cliente_id, c.nome_razao_social, pt.nome, pt.sku, pt.unidade_medida "
            "  FROM PRODUTO_TIPO pt LEFT JOIN CLIENTE c ON c.id = pt.cliente_id "
            f"  WHERE {filtro_sql} ORDER BY pt.nome, pt.id LIMIT %s OFFSET %s"
            ") "
            # Conta só os lotes dos produtos da página, em uma única varredura agregada.
            "SELECT p.id, p.cliente_id, COALESCE(p.nome_razao_social, '-'), p.nome, p.sku, p.unidade_medida, "
            "COALESCE(lt.total_lotes, 0) "
            "FROM pagina p "
            "LEFT JOIN ("
            "  SELECT produto_tipo_id, COUNT(*) AS total_lotes FROM LOTE_TAGGEADO "
            "  WHERE produto_tipo_id IN (SELECT id FROM pagina) GROUP BY produto_tipo_id"
            ") lt ON lt.produto_tipo_id = p.id "
            "ORDER BY p.nome, p.id",
            (*filtro_params, limit, offset),
        )
        produtos = []
        for row in cur.fetchall():
            produtos.append({
                "id": row[0],
                "cliente_id": row[1],
                "cliente_nome": row[2],
                "nome": row[3],
                "sku": row[4],
                "unidade_medida": row[5],
                "total_lotes": row[6]
            })

        cur.execute(
            "SELECT epc_tag FROM LOTE_TAGGEADO "
            "WHERE NOT EXISTS (SELECT 1 FROM LOTE_PRODUTO_ASSOC lpa WHERE lpa.epc_tag = LOTE_TAGGEADO.epc_tag) "
            "AND (produto_tipo_id IS NULL OR produto_tipo_id NOT IN (SELECT id FROM PRODUTO_TIPO)) "
            "AND camara_id IS NOT NULL "
            "AND status = 'ATIVO' "
            "ORDER BY epc_tag"
        )
        lotes_sem_produto = [{"epc_tag": row[0]} for row in cur.fetchall()]

        return {
            "produtos": produtos,
            "total": total,
            "total_geral": total_geral,
            "lotes_sem_produto": lotes_sem_produto
        }
    finally:
        cur.close()
        release_db_connection(conn)

def _produto_busca_filter(busca):
    """Monta o WHERE da busca de produtos (aliases ``pt`` e ``c``) e seus parâmetros."""
    if not busca:
        return "TRUE", ()
    padrao = f"%{busca}%"
    campos = ["pt.id::text", "pt.nome", "pt.sku", "pt.unidade_medida", "c.nome_razao_social"]
    return "(" + " OR ".join(f"{campo} ILIKE %s" for campo in campos) + ")", (padrao,) * len(campos)

def create_produto_tipo(cliente_id=None, nome=None, sku=None, unidade_medida=None):
    """Cria um tipo de produto.

    Parâmetros:
        cliente_id: cliente dono do produto ou None.
        nome: nome do produto.
        sku: código SKU opcional.
        unidade_medida: unidade de controle, como un ou kg.
    """
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        if cliente_id is not None:
            cur.execute("SELECT 1 FROM CLIENTE WHERE id = %s", (cliente_id,))
            if not cur.fetchone():
                raise ValueError("Cliente not found")

        cur.execute(
            "INSERT INTO PRODUTO_TIPO (cliente_id, nome, sku, unidade_medida) "
            "VALUES (%s, %s, %s, %s) RETURNING id, cliente_id, nome, sku, unidade_medida",
            (cliente_id, nome, sku, unidade_medida)
        )
        row = cur.fetchone()
        conn.commit()
        return {
            "id": row[0],
            "cliente_id": row[1],
            "nome": row[2],
            "sku": row[3],
            "unidade_medida": row[4]
        }
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        release_db_connection(conn)

def update_produto_tipo(produto_id, cliente_id=None, nome=None, sku=None, unidade_medida=None):
    """Atualiza um tipo de produto existente.

    Parâmetros:
        produto_id: id do produto.
        cliente_id: novo cliente associado ou None.
        nome: novo nome.
        sku: novo SKU opcional.
        unidade_medida: nova unidade de medida opcional.
    """
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT 1 FROM PRODUTO_TIPO WHERE id = %s", (produto_id,))
        if not cur.fetchone():
            raise ValueError("Produto not found")

        if cliente_id is not None:
            cur.execute("SELECT 1 FROM CLIENTE WHERE id = %s", (cliente_id,))
            if not cur.fetchone():
                raise ValueError("Cliente not found")

        cur.execute(
            "UPDATE PRODUTO_TIPO SET cliente_id = %s, nome = %s, sku = %s, unidade_medida = %s "
            "WHERE id = %s RETURNING id, cliente_id, nome, sku, unidade_medida",
            (cliente_id, nome, sku, unidade_medida, produto_id)
        )
        row = cur.fetchone()
        conn.commit()
        return {
            "id": row[0],
            "cliente_id": row[1],
            "nome": row[2],
            "sku": row[3],
            "unidade_medida": row[4]
        }
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        release_db_connection(conn)

def delete_produto_tipo(produto_id):
    """Exclui um tipo de produto sem lotes vinculados.

    Parâmetros:
        produto_id: id do tipo de produto.
    """
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT COUNT(*) FROM LOTE_TAGGEADO WHERE produto_tipo_id = %s", (produto_id,))
        if cur.fetchone()[0] > 0:
            raise ValueError("Cannot delete produto with existing lotes")

        cur.execute("DELETE FROM PRODUTO_TIPO WHERE id = %s RETURNING id", (produto_id,))
        row = cur.fetchone()
        if not row:
            raise ValueError("Produto not found")

        conn.commit()
        return {"id": row[0]}
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        release_db_connection(conn)

def update_lote_taggeado(epc_tag, produto_assoc=None):
    """Atualiza os produtos e quantidades associados a um lote taggeado.

    Parâmetros:
        epc_tag: identificador EPC do lote.
        produto_assoc: lista de itens com produto_tipo_id e quantidade.

    Normaliza duplicidades, valida quantidades e reorganiza ocupação da câmara
    se o lote estiver em uma movimentação aberta.
    """
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        _ensure_lote_produto_assoc_table(cur)
        _ensure_lote_location_columns(cur)

        cur.execute("SELECT 1 FROM LOTE_TAGGEADO WHERE epc_tag = %s", (epc_tag,))
        if not cur.fetchone():
            raise ValueError("Lote not found")

        produto_assoc = produto_assoc or []
        if not produto_assoc:
            raise ValueError("Lote must have at least one produto associado")

        normalized_assoc = {}
        for item in produto_assoc:
            produto_id = _normalize_uuid_id(item.get('produto_tipo_id'), "produto_tipo_id")
            quantidade = float(item.get('quantidade'))

            if quantidade <= 0:
                raise ValueError("Invalid quantidade for produto")

            normalized_assoc[produto_id] = normalized_assoc.get(produto_id, 0) + quantidade

        produto_tipo_ids = sorted(normalized_assoc.keys())

        cur.execute("SELECT id, unidade_medida FROM PRODUTO_TIPO WHERE id = ANY(%s::uuid[])", (produto_tipo_ids,))
        produto_rows = cur.fetchall()
        found_ids = {str(row[0]) for row in produto_rows}
        if len(found_ids) != len(produto_tipo_ids):
            raise ValueError("Produto not found")

        unidade_by_produto = {
            row[0]: ((row[1] or '').strip().lower())
            for row in produto_rows
        }

        for produto_id, quantidade in normalized_assoc.items():
            if unidade_by_produto.get(produto_id) in ('un', 'unidade') and not float(quantidade).is_integer():
                raise ValueError("Produtos em unidade (un) devem usar quantidade inteira")

        cur.execute("DELETE FROM LOTE_PRODUTO_ASSOC WHERE epc_tag = %s", (epc_tag,))
        for produto_id in produto_tipo_ids:
            cur.execute(
                "INSERT INTO LOTE_PRODUTO_ASSOC (epc_tag, produto_tipo_id, quantidade) VALUES (%s, %s, %s)",
                (epc_tag, produto_id, normalized_assoc[produto_id])
            )

        quantidade_total = sum(normalized_assoc.values())

        cur.execute(
            "UPDATE LOTE_TAGGEADO SET produto_tipo_id = %s, quantidade_atual = %s "
            "WHERE epc_tag = %s RETURNING epc_tag, produto_tipo_id, quantidade_atual, status",
            (produto_tipo_ids[0], quantidade_total, epc_tag)
        )
        row = cur.fetchone()

        cur.execute("SELECT camara_id FROM LOTE_TAGGEADO WHERE epc_tag = %s", (epc_tag,))
        open_camara = cur.fetchone()
        if open_camara and open_camara[0]:
            _repack_lotes_na_camara(cur, open_camara[0])
        current_camara_id = open_camara[0] if open_camara else None

        cur.execute(
            "SELECT lp.produto_tipo_id, COALESCE(pt.nome, 'Produto sem nome'), lp.quantidade "
            "FROM LOTE_PRODUTO_ASSOC lp "
            "LEFT JOIN PRODUTO_TIPO pt ON pt.id = lp.produto_tipo_id "
            "WHERE lp.epc_tag = %s ORDER BY lp.produto_tipo_id",
            (epc_tag,)
        )
        produtos = cur.fetchall()

        _record_lote_movement(
            cur,
            epc_tag=epc_tag,
            tipo_movimentacao='Ajuste',
            camara_origem_id=current_camara_id,
            camara_destino_id=current_camara_id,
            origem_evento='AJUSTE_LOTE',
        )

        conn.commit()
        return {
            "epc_tag": row[0],
            "produto_tipo_id": row[1],
            "produto_tipo_ids": [produto[0] for produto in produtos],
            "quantidade_atual": row[2],
            "status": row[3],
            "produto_nomes": [produto[1] for produto in produtos],
            "produto_assoc": [
                {
                    "produto_tipo_id": produto[0],
                    "produto_nome": produto[1],
                    "quantidade": produto[2]
                }
                for produto in produtos
            ]
        }
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        release_db_connection(conn)

def move_lote_to_camara(epc_tag, camara_id):
    """Move um lote para outra câmara.

    Parâmetros:
        epc_tag: identificador EPC do lote.
        camara_id: câmara de destino.

    Fecha a movimentação aberta anterior, encontra vaga disponível na câmara
    destino e cria uma nova movimentação.
    """
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        _ensure_lote_location_columns(cur)
        _ensure_movement_history_schema(cur)

        cur.execute("SELECT quantidade_atual, camara_id FROM LOTE_TAGGEADO WHERE epc_tag = %s FOR UPDATE", (epc_tag,))
        lote_row = cur.fetchone()
        if not lote_row:
            raise ValueError("Lote not found")

        cur.execute("SELECT 1 FROM CAMARA WHERE id = %s", (camara_id,))
        if not cur.fetchone():
            raise ValueError("Camara not found")

        origem_camara_id = lote_row[1]
        if origem_camara_id == camara_id:
            raise ValueError("Lote already in destination camara")

        batch_size = _batch_size_from_qty(lote_row[0])
        pos_vaga = _find_available_slot(cur, camara_id, batch_size, exclude_epc=epc_tag)
        if pos_vaga is None:
            raise ValueError("No available slots in camara")

        cur.execute(
            "UPDATE LOTE_TAGGEADO "
            "SET camara_id = %s, posicao_vaga = %s, data_entrada = NOW(), data_saida = NULL, status = %s "
            "WHERE epc_tag = %s RETURNING data_entrada",
            (camara_id, pos_vaga, 'ATIVO', epc_tag)
        )
        move_row = cur.fetchone()

        if origem_camara_id:
            _repack_lotes_na_camara(cur, origem_camara_id, strict=False)
        _repack_lotes_na_camara(cur, camara_id)

        _record_lote_movement(
            cur,
            epc_tag=epc_tag,
            tipo_movimentacao='Transferencia',
            camara_origem_id=origem_camara_id,
            camara_destino_id=camara_id,
            posicao_vaga=pos_vaga,
            origem_evento='MANUAL',
        )

        conn.commit()
        return {
            "epc_tag": epc_tag,
            "camara_origem_id": origem_camara_id,
            "camara_destino_id": camara_id,
            "posicao_vaga": pos_vaga,
            "data_entrada": move_row[0].strftime("%Y-%m-%d %H:%M:%S") if move_row[0] else None
        }
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        release_db_connection(conn)

def fetch_camara_detalhes(camara_id):
    """Busca detalhes de ocupação de uma câmara.

    Parâmetros:
        camara_id: id da câmara.

    Retorna metadados da câmara, lotes atualmente dentro dela, ocupação total
    e aviso de capacidade quando aplicável.
    """
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        _ensure_lote_location_columns(cur)

        # Get camara info
        cur.execute(
            "SELECT c.id, c.nome, p.nome, c.capacidade_vagas "
            "FROM CAMARA c "
            "JOIN PREDIO p ON p.id = c.predio_id "
            "WHERE c.id = %s",
            (camara_id,)
        )
        camara_row = cur.fetchone()
        if not camara_row:
            return None

        camara_info = {
            "id": camara_row[0],
            "nome": camara_row[1],
            "predio": camara_row[2],
            "capacidade": camara_row[3]
        }

        pack_info = _repack_lotes_na_camara(cur, camara_id, strict=False)

        # Get batches currently in this camara
        cur.execute(
            "SELECT l.epc_tag, pt.nome, l.data_entrada, l.quantidade_atual, l.posicao_vaga "
            "FROM LOTE_TAGGEADO l "
            "LEFT JOIN PRODUTO_TIPO pt ON pt.id = l.produto_tipo_id "
            "WHERE l.camara_id = %s "
            "ORDER BY l.posicao_vaga ASC NULLS LAST",
            (camara_id,)
        )
        batches = []
        for row in cur.fetchall():
            batches.append({
                "epc_tag": row[0],
                "produto": row[1] or "Sem produto",
                "data_entrada": row[2].strftime("%Y-%m-%d %H:%M:%S") if row[2] else None,
                "quantidade": row[3] or 1,
                "posicao_vaga": row[4]
            })
        
        camara_info["lotes"] = batches
        camara_info["ocupacao_total"] = pack_info["total_required"]
        camara_info["over_capacity"] = pack_info["over_capacity"]
        if pack_info["over_capacity"]:
            camara_info["warning"] = f"Capacidade excedida: {pack_info['total_required']}/{pack_info['capacity']}"
        conn.commit()
        return camara_info
    finally:
        cur.close()
        release_db_connection(conn)

def _find_available_slot(cur, camara_id, batch_size, exclude_epc=None):
    """Localiza o primeiro intervalo contíguo de vagas livres.

    Parâmetros:
        cur: cursor PostgreSQL da transação atual.
        camara_id: câmara onde a vaga será procurada.
        batch_size: quantidade de vagas contíguas necessárias.

    Retorna o índice inicial da vaga ou None quando não há espaço.
    """
    # 1. Get capacity
    capacity = _camera_capacity(cur, camara_id)

    # 2. Get current occupancy (open movimentacoes)
    cur.execute(
        "SELECT posicao_vaga, quantidade_atual "
        "FROM LOTE_TAGGEADO "
        "WHERE camara_id = %s AND posicao_vaga IS NOT NULL "
        "AND (%s IS NULL OR epc_tag <> %s)",
        (camara_id, exclude_epc, exclude_epc)
    )
    
    occupied = [False] * capacity
    for pos_vaga, qty in cur.fetchall():
        q = _batch_size_from_qty(qty)
        for i in range(pos_vaga, min(pos_vaga + q, capacity)):
            occupied[i] = True

    # 3. Find contiguous space
    for i in range(capacity - batch_size + 1):
        if not any(occupied[i : i + batch_size]):
            return i
            
    return None # No space left
