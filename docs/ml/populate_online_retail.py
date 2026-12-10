"""Carrega no PostgreSQL os CSVs gerados pelo notebook Online Retail II.

O script não altera o schema. Por padrão apenas valida os artefatos; a carga
exige ``--apply``. IDs e EPCs produzidos pelo notebook são determinísticos, de
modo que a execução repetida é idempotente.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import os
import sys
from pathlib import Path


FILES = {
    "produto_tipo": {
        "name": "produto_tipo.csv.gz",
        "columns": ["id", "nome", "sku", "unidade_medida"],
    },
    "lote_taggeado": {
        "name": "lote_taggeado.csv.gz",
        "columns": [
            "epc_tag",
            "produto_tipo_id",
            "quantidade_atual",
            "status",
            "camara_id",
            "posicao_vaga",
            "data_entrada",
            "data_saida",
            "vezes_lidas",
        ],
    },
    "lote_produto_assoc": {
        "name": "lote_produto_assoc.csv.gz",
        "columns": ["epc_tag", "produto_tipo_id", "quantidade"],
    },
    "movimentacao_lote": {
        "name": "movimentacao_lote.csv.gz",
        "columns": [
            "id",
            "epc_tag",
            "tipo_movimentacao",
            "camara_origem_id",
            "camara_destino_id",
            "sensor_id",
            "leitura_bruta_id",
            "posicao_vaga",
            "quantidade_total_snapshot",
            "ocupacao_origem_snapshot",
            "capacidade_origem_snapshot",
            "ocupacao_destino_snapshot",
            "capacidade_destino_snapshot",
            "rssi",
            "origem_evento",
            "data_hora",
        ],
    },
    "movimentacao_lote_produto": {
        "name": "movimentacao_lote_produto.csv.gz",
        "columns": [
            "id",
            "movimentacao_id",
            "produto_tipo_id",
            "produto_nome_snapshot",
            "sku_snapshot",
            "unidade_medida_snapshot",
            "quantidade_snapshot",
        ],
    },
}

REQUIRED_TABLES = {
    "cliente",
    "predio",
    "camara",
    "produto_tipo",
    "lote_taggeado",
    "lote_produto_assoc",
    "movimentacao_lote",
    "movimentacao_lote_produto",
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Valida ou carrega os artefatos Online Retail II no Fabritag."
    )
    parser.add_argument("artifact_dir", type=Path, help="Diretório exportado pelo notebook")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Efetiva a carga. Sem esta opção, somente valida arquivos e contagens.",
    )
    parser.add_argument(
        "--dsn",
        help="DSN psycopg2 opcional. Se omitido, usa DB_HOST, DB_PORT, DB_NAME, DB_USER e DB_PASS/DB_PASSWORD.",
    )
    return parser.parse_args()


def read_manifest(artifact_dir: Path) -> dict:
    manifest_path = artifact_dir / "manifest.json"
    if not manifest_path.is_file():
        raise ValueError(f"Manifesto não encontrado: {manifest_path}")
    with manifest_path.open(encoding="utf-8") as handle:
        manifest = json.load(handle)
    if manifest.get("dataset") != "Online Retail II":
        raise ValueError("O manifesto não identifica o dataset Online Retail II")
    return manifest


def count_and_validate_csv(path: Path, expected_columns: list[str]) -> int:
    if not path.is_file():
        raise ValueError(f"Arquivo obrigatório não encontrado: {path}")
    with gzip.open(path, mode="rt", encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle)
        try:
            header = next(reader)
        except StopIteration as exc:
            raise ValueError(f"Arquivo vazio: {path}") from exc
        if header != expected_columns:
            raise ValueError(
                f"Cabeçalho inesperado em {path.name}: {header}; esperado: {expected_columns}"
            )
        return sum(1 for _ in reader)


def validate_artifacts(artifact_dir: Path, manifest: dict) -> dict[str, int]:
    counts = {}
    expected_counts = manifest.get("row_counts", {})
    for key, spec in FILES.items():
        count = count_and_validate_csv(artifact_dir / spec["name"], spec["columns"])
        counts[key] = count
        expected = expected_counts.get(key)
        if expected is not None and count != expected:
            raise ValueError(
                f"Contagem divergente em {spec['name']}: {count}; manifesto: {expected}"
            )
    return counts


def connect(dsn: str | None):
    try:
        import psycopg2
    except ImportError as exc:
        raise RuntimeError(
            "psycopg2 não instalado. Execute: pip install psycopg2-binary"
        ) from exc

    try:
        if dsn:
            return psycopg2.connect(dsn)
        return psycopg2.connect(
            host=os.getenv("DB_HOST", "localhost"),
            port=int(os.getenv("DB_PORT", "5432")),
            dbname=os.getenv("DB_NAME", "fabritag"),
            user=os.getenv("DB_USER", "postgres"),
            password=os.getenv("DB_PASS") or os.getenv("DB_PASSWORD", "1234"),
            connect_timeout=int(os.getenv("DB_CONNECT_TIMEOUT", "5")),
        )
    except psycopg2.Error as exc:
        raise RuntimeError(f"Falha ao conectar ao PostgreSQL: {exc}") from exc


def copy_gzip(cur, path: Path, table: str, columns: list[str]) -> None:
    column_sql = ", ".join(columns)
    sql = f"COPY {table} ({column_sql}) FROM STDIN WITH (FORMAT CSV, HEADER TRUE)"
    with gzip.open(path, mode="rt", encoding="utf-8", newline="") as handle:
        cur.copy_expert(sql, handle)


def check_schema(cur) -> None:
    cur.execute(
        "SELECT lower(tablename) FROM pg_catalog.pg_tables WHERE schemaname = current_schema()"
    )
    present = {row[0] for row in cur.fetchall()}
    missing = sorted(REQUIRED_TABLES - present)
    if missing:
        raise RuntimeError(
            "Tabelas obrigatórias ausentes. Aplique o schema atual do Fabritag antes da carga: "
            + ", ".join(missing)
        )


def load_reference_entities(cur, manifest: dict) -> str:
    refs = manifest["reference_entities"]
    client = refs["cliente"]
    predio = refs["predio"]
    camara = refs["camara"]

    cur.execute(
        """
        INSERT INTO CLIENTE (id, cpf_cnpj, nome_razao_social)
        VALUES (%s, %s, %s)
        ON CONFLICT (cpf_cnpj) DO UPDATE
        SET nome_razao_social = EXCLUDED.nome_razao_social
        RETURNING id
        """,
        (client["id"], client["cpf_cnpj"], client["nome_razao_social"]),
    )
    client_id = str(cur.fetchone()[0])

    cur.execute(
        """
        INSERT INTO PREDIO (id, nome, endereco)
        VALUES (%s, %s, %s)
        ON CONFLICT (id) DO UPDATE
        SET nome = EXCLUDED.nome, endereco = EXCLUDED.endereco
        """,
        (predio["id"], predio["nome"], predio["endereco"]),
    )
    cur.execute(
        """
        INSERT INTO CAMARA (id, predio_id, nome, capacidade_vagas)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (id) DO UPDATE
        SET predio_id = EXCLUDED.predio_id,
            nome = EXCLUDED.nome,
            capacidade_vagas = EXCLUDED.capacidade_vagas
        """,
        (camara["id"], predio["id"], camara["nome"], camara["capacidade_vagas"]),
    )
    return client_id


def create_staging_tables(cur) -> None:
    cur.execute(
        """
        CREATE TEMP TABLE stage_produto_tipo (
            id UUID, nome VARCHAR(100), sku VARCHAR(50), unidade_medida VARCHAR(20)
        ) ON COMMIT DROP;
        CREATE TEMP TABLE stage_lote_taggeado (
            epc_tag VARCHAR(50), produto_tipo_id UUID, quantidade_atual FLOAT,
            status VARCHAR(50), camara_id UUID, posicao_vaga INT,
            data_entrada TIMESTAMP, data_saida TIMESTAMP, vezes_lidas INT
        ) ON COMMIT DROP;
        CREATE TEMP TABLE stage_lote_produto_assoc (
            epc_tag VARCHAR(50), produto_tipo_id UUID, quantidade FLOAT
        ) ON COMMIT DROP;
        CREATE TEMP TABLE stage_movimentacao_lote (
            id UUID, epc_tag VARCHAR(50), tipo_movimentacao VARCHAR(20),
            camara_origem_id UUID, camara_destino_id UUID, sensor_id UUID,
            leitura_bruta_id UUID, posicao_vaga INT,
            quantidade_total_snapshot FLOAT, ocupacao_origem_snapshot INT,
            capacidade_origem_snapshot INT, ocupacao_destino_snapshot INT,
            capacidade_destino_snapshot INT, rssi INT,
            origem_evento VARCHAR(30), data_hora TIMESTAMP
        ) ON COMMIT DROP;
        CREATE TEMP TABLE stage_movimentacao_lote_produto (
            id UUID, movimentacao_id UUID, produto_tipo_id UUID,
            produto_nome_snapshot VARCHAR(100), sku_snapshot VARCHAR(50),
            unidade_medida_snapshot VARCHAR(20), quantidade_snapshot FLOAT
        ) ON COMMIT DROP;
        """
    )


def load_artifacts(cur, artifact_dir: Path, client_id: str) -> None:
    for key, spec in FILES.items():
        copy_gzip(cur, artifact_dir / spec["name"], f"stage_{key}", spec["columns"])

    cur.execute(
        """
        INSERT INTO PRODUTO_TIPO (id, cliente_id, nome, sku, unidade_medida)
        SELECT id, %s, nome, sku, unidade_medida FROM stage_produto_tipo
        ON CONFLICT (id) DO UPDATE
        SET cliente_id = EXCLUDED.cliente_id,
            nome = EXCLUDED.nome,
            sku = EXCLUDED.sku,
            unidade_medida = EXCLUDED.unidade_medida
        """,
        (client_id,),
    )
    cur.execute(
        """
        INSERT INTO LOTE_TAGGEADO (
            epc_tag, produto_tipo_id, quantidade_atual, status, camara_id,
            posicao_vaga, data_entrada, data_saida, vezes_lidas
        )
        SELECT epc_tag, produto_tipo_id, quantidade_atual, status, camara_id,
               posicao_vaga, data_entrada, data_saida, vezes_lidas
        FROM stage_lote_taggeado
        ON CONFLICT (epc_tag) DO UPDATE
        SET produto_tipo_id = EXCLUDED.produto_tipo_id,
            quantidade_atual = EXCLUDED.quantidade_atual,
            status = EXCLUDED.status,
            camara_id = EXCLUDED.camara_id,
            posicao_vaga = EXCLUDED.posicao_vaga,
            data_entrada = EXCLUDED.data_entrada,
            data_saida = EXCLUDED.data_saida,
            vezes_lidas = EXCLUDED.vezes_lidas
        """
    )
    cur.execute(
        """
        INSERT INTO LOTE_PRODUTO_ASSOC (epc_tag, produto_tipo_id, quantidade)
        SELECT epc_tag, produto_tipo_id, quantidade FROM stage_lote_produto_assoc
        ON CONFLICT (epc_tag, produto_tipo_id) DO UPDATE
        SET quantidade = EXCLUDED.quantidade
        """
    )
    cur.execute(
        """
        INSERT INTO MOVIMENTACAO_LOTE (
            id, epc_tag, tipo_movimentacao, camara_origem_id,
            camara_destino_id, sensor_id, leitura_bruta_id, posicao_vaga,
            quantidade_total_snapshot, ocupacao_origem_snapshot,
            capacidade_origem_snapshot, ocupacao_destino_snapshot,
            capacidade_destino_snapshot, rssi, origem_evento, data_hora
        )
        SELECT id, epc_tag, tipo_movimentacao, camara_origem_id,
               camara_destino_id, sensor_id, leitura_bruta_id, posicao_vaga,
               quantidade_total_snapshot, ocupacao_origem_snapshot,
               capacidade_origem_snapshot, ocupacao_destino_snapshot,
               capacidade_destino_snapshot, rssi, origem_evento, data_hora
        FROM stage_movimentacao_lote
        ON CONFLICT (id) DO NOTHING
        """
    )
    cur.execute(
        """
        INSERT INTO MOVIMENTACAO_LOTE_PRODUTO (
            id, movimentacao_id, produto_tipo_id, produto_nome_snapshot,
            sku_snapshot, unidade_medida_snapshot, quantidade_snapshot
        )
        SELECT id, movimentacao_id, produto_tipo_id, produto_nome_snapshot,
               sku_snapshot, unidade_medida_snapshot, quantidade_snapshot
        FROM stage_movimentacao_lote_produto
        ON CONFLICT (id) DO NOTHING
        """
    )


def main() -> int:
    args = parse_args()
    artifact_dir = args.artifact_dir.resolve()
    try:
        manifest = read_manifest(artifact_dir)
        counts = validate_artifacts(artifact_dir, manifest)
        print("Artefatos válidos:")
        for key, count in counts.items():
            print(f"  {key}: {count:,}".replace(",", "."))

        if not args.apply:
            print("Validação concluída. Use --apply para gravar no PostgreSQL.")
            return 0

        connection = connect(args.dsn)
        try:
            with connection:
                with connection.cursor() as cur:
                    check_schema(cur)
                    client_id = load_reference_entities(cur, manifest)
                    create_staging_tables(cur)
                    load_artifacts(cur, artifact_dir, client_id)
        finally:
            connection.close()
        print("Carga concluída e confirmada em uma única transação.")
        return 0
    except (ValueError, RuntimeError, OSError) as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
