from flask import Flask, jsonify, request
from flask_cors import CORS
import os
import time
import database_manager as db
import previsao_db
from auth import auth_bp, init_auth_schema
from uuid import UUID
from datetime import datetime

app = Flask(__name__)
CORS_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "CORS_ORIGINS",
        "http://localhost:3000,http://localhost:5173",
    ).split(",")
    if origin.strip()
]
CORS(app, resources={r"/api/*": {"origins": CORS_ORIGINS}})
app.register_blueprint(auth_bp)


def normalize_uuid_id(value, field_name):
    """Normaliza identificadores UUID recebidos em rotas ou payloads."""
    try:
        return str(UUID(str(value)))
    except (TypeError, ValueError, AttributeError):
        raise ValueError(f"Invalid field: {field_name}")


def normalize_optional_uuid_id(value, field_name):
    if value in ('', None):
        return None
    return normalize_uuid_id(value, field_name)


def value_error_status(message):
    """Converte mensagens de ValueError em status HTTP apropriado.

    Parâmetros:
        message: texto da exceção levantada pela camada de banco.

    Retorna 400 para entrada inválida, 409 para conflitos de regra e 404 para
    recursos inexistentes.
    """
    normalized = (message or "").lower()
    if normalized.startswith("cannot delete"):
        return 409
    if "capacity exceeded" in normalized or ("capacidade" in normalized and "excedida" in normalized):
        return 409
    if "no available slots" in normalized or "already in destination" in normalized:
        return 409
    if "missing required field" in normalized or "invalid" in normalized:
        return 400
    if "devem usar quantidade inteira" in normalized:
        return 400
    return 404

# --- ROUTES ---

@app.route('/api/status', methods=['GET'])
def get_status():
    """Retorna o status básico do backend.

    Usada por health checks ou telas que precisam confirmar que a API Flask
    está online e conectada ao PostgreSQL.
    """
    if not db.database_is_ready():
        return jsonify({"status": "degraded", "database": "unavailable", "version": "2.0.0"}), 503

    return jsonify({"status": "ok", "database": "ready", "version": "2.0.0"})

@app.route('/api/produto-tipos', methods=['GET'])
def get_produto_tipos():
    """Lista tipos de produtos em formato compacto.

    Chama db.fetch_produtos() e retorna JSON para preenchimento de seletores.
    """
    try:
        produtos = db.fetch_produtos()
        return jsonify(produtos)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/api/clientes', methods=['GET'])
def get_clientes():
    """Lista clientes cadastrados.

    Encapsula db.fetch_clientes() e converte falhas inesperadas em HTTP 500.
    """
    try:
        clientes = db.fetch_clientes()
        return jsonify(clientes)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/api/clientes', methods=['POST'])
def create_cliente():
    """Cria um cliente a partir do JSON da requisição.

    Campos esperados:
        cpf_cnpj: documento opcional.
        nome_razao_social: nome ou razão social opcional.
    """
    data = request.json or {}
    cpf_cnpj = data.get('cpf_cnpj')
    nome_razao_social = data.get('nome_razao_social')

    try:
        cliente = db.create_cliente(
            cpf_cnpj=cpf_cnpj,
            nome_razao_social=nome_razao_social
        )
        return jsonify(cliente), 201
    except ValueError as e:
        return jsonify({"error": str(e)}), value_error_status(str(e))
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/api/clientes/<string:cliente_id>', methods=['PUT'])
def update_cliente(cliente_id):
    """Atualiza um cliente pelo id da rota.

    Parâmetros:
        cliente_id: identificador do cliente no caminho da URL.
    """
    try:
        cliente_id = normalize_uuid_id(cliente_id, 'cliente_id')
        data = request.json or {}
        cpf_cnpj = data.get('cpf_cnpj')
        nome_razao_social = data.get('nome_razao_social')

        cliente = db.update_cliente(
            cliente_id=cliente_id,
            cpf_cnpj=cpf_cnpj,
            nome_razao_social=nome_razao_social
        )
        return jsonify(cliente), 200
    except ValueError as e:
        return jsonify({"error": str(e)}), value_error_status(str(e))
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/api/clientes/<string:cliente_id>', methods=['DELETE'])
def delete_cliente(cliente_id):
    """Exclui um cliente pelo id da rota.

    Parâmetros:
        cliente_id: identificador do cliente no caminho da URL.
    """
    try:
        cliente_id = normalize_uuid_id(cliente_id, 'cliente_id')
        result = db.delete_cliente(cliente_id=cliente_id)
        return jsonify(result), 200
    except ValueError as e:
        return jsonify({"error": str(e)}), value_error_status(str(e))
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/api/produtos', methods=['POST'])
def create_produto():
    """Cria um tipo de produto.

    Espera JSON com nome obrigatório e cliente_id, sku, unidade_medida opcionais.
    Normaliza cliente_id vazio para None antes de chamar a camada de banco.
    """
    data = request.json or {}
    nome = data.get('nome')
    cliente_id = data.get('cliente_id')
    sku = data.get('sku')
    unidade_medida = data.get('unidade_medida')

    if not nome:
        return jsonify({"error": "Missing required field: nome"}), 400

    try:
        cliente_id = normalize_optional_uuid_id(cliente_id, 'cliente_id')
        produto = db.create_produto_tipo(
            cliente_id=cliente_id,
            nome=nome,
            sku=sku,
            unidade_medida=unidade_medida
        )
        return jsonify(produto), 201
    except ValueError as e:
        return jsonify({"error": str(e)}), value_error_status(str(e))
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/api/produtos/<string:produto_id>', methods=['PUT'])
def update_produto(produto_id):
    """Atualiza um tipo de produto existente.

    Parâmetros:
        produto_id: id do produto recebido na rota.

    Usa os mesmos campos de create_produto().
    """
    data = request.json or {}
    nome = data.get('nome')
    cliente_id = data.get('cliente_id')
    sku = data.get('sku')
    unidade_medida = data.get('unidade_medida')

    if not nome:
        return jsonify({"error": "Missing required field: nome"}), 400

    try:
        produto_id = normalize_uuid_id(produto_id, 'produto_id')
        cliente_id = normalize_optional_uuid_id(cliente_id, 'cliente_id')
        produto = db.update_produto_tipo(
            produto_id=produto_id,
            cliente_id=cliente_id,
            nome=nome,
            sku=sku,
            unidade_medida=unidade_medida
        )
        return jsonify(produto), 200
    except ValueError as e:
        return jsonify({"error": str(e)}), value_error_status(str(e))
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/api/produtos/<string:produto_id>', methods=['DELETE'])
def delete_produto(produto_id):
    """Exclui um tipo de produto.

    Parâmetros:
        produto_id: id do produto recebido na rota.
    """
    try:
        produto_id = normalize_uuid_id(produto_id, 'produto_id')
        result = db.delete_produto_tipo(produto_id=produto_id)
        return jsonify(result), 200
    except ValueError as e:
        return jsonify({"error": str(e)}), value_error_status(str(e))
    except Exception as e:
        return jsonify({"error": str(e)}), 500


MAX_PAGE_LIMIT = 200


def read_pagination_args(default_limit=None):
    """Lê ``limit``, ``offset`` e ``busca`` da query string.

    ``limit`` fica entre 1 e MAX_PAGE_LIMIT; sem ele, vale ``default_limit``
    (None significa sem paginação). Lança ValueError para valores não inteiros.
    """
    try:
        raw_limit = request.args.get('limit')
        limit = default_limit if raw_limit is None else min(max(int(raw_limit), 1), MAX_PAGE_LIMIT)
        offset = max(int(request.args.get('offset', 0)), 0)
    except ValueError:
        raise ValueError("limit e offset devem ser inteiros") from None
    busca = request.args.get('busca', '').strip() or None
    return limit, offset, busca


@app.route('/api/batches', methods=['GET'])
@app.route('/api/lotes', methods=['GET'])
def get_batches():
    """Lista uma página de lotes taggeados.

    Atende tanto /api/batches quanto /api/lotes. Parâmetros opcionais:
    ``limit`` (1 a 200, padrão 50), ``offset`` (padrão 0) e ``busca``.
    Retorna {"total", "total_geral", "lotes"} preparado por db.fetch_batch().
    """
    try:
        limit, offset, busca = read_pagination_args(default_limit=50)
        batches = db.fetch_batch(limit=limit, offset=offset, busca=busca)
        return jsonify(batches)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/api/lotes/<string:epc_tag>', methods=['PUT'])
def update_lote(epc_tag):
    """Atualiza produtos e quantidades associados a um lote.

    Parâmetros:
        epc_tag: identificador EPC recebido na rota.

    Aceita o formato novo produto_assoc ou monta esse formato a partir dos
    campos legados produto_tipo_ids/produto_tipo_id e quantidade_atual.
    """
    data = request.json or {}
    produto_assoc = data.get('produto_assoc')
    produto_tipo_ids = data.get('produto_tipo_ids')
    produto_tipo_id = data.get('produto_tipo_id')
    quantidade_atual = data.get('quantidade_atual')

    if produto_assoc is None:
        if produto_tipo_ids is None:
            produto_tipo_ids = [produto_tipo_id] if produto_tipo_id not in ('', None) else []

        if quantidade_atual is None:
            return jsonify({"error": "Missing required field: quantidade_atual"}), 400

        if not isinstance(produto_tipo_ids, list) or len(produto_tipo_ids) == 0:
            return jsonify({"error": "Missing required field: produto_tipo_ids"}), 400

        try:
            quantidade_atual = float(quantidade_atual)
        except (TypeError, ValueError):
            return jsonify({"error": "Invalid field: quantidade_atual"}), 400

        if quantidade_atual <= 0:
            return jsonify({"error": "Invalid field: quantidade_atual"}), 400

        try:
            produto_tipo_ids = [
                normalize_uuid_id(produto_id, 'produto_tipo_ids')
                for produto_id in produto_tipo_ids
            ]
        except ValueError:
            return jsonify({"error": "Invalid field: produto_tipo_ids"}), 400

        produto_assoc = [
            {
                "produto_tipo_id": produto_id,
                "quantidade": quantidade_atual
            }
            for produto_id in produto_tipo_ids
        ]
    elif not isinstance(produto_assoc, list) or len(produto_assoc) == 0:
        return jsonify({"error": "Missing required field: produto_assoc"}), 400

    try:
        lote = db.update_lote_taggeado(
            epc_tag=epc_tag,
            produto_assoc=produto_assoc
        )
        return jsonify(lote), 200
    except ValueError as e:
        return jsonify({"error": str(e)}), value_error_status(str(e))
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/api/lotes/<string:epc_tag>/movimentar', methods=['POST'])
def move_lote(epc_tag):
    """Move um lote para uma câmara.

    Parâmetros:
        epc_tag: identificador EPC recebido na rota.

    Espera JSON com camara_id válido e retorna a movimentação criada.
    """
    data = request.json or {}
    camara_id = data.get('camara_id')

    if camara_id in ('', None):
        return jsonify({"error": "Missing required field: camara_id"}), 400

    try:
        camara_id = normalize_uuid_id(camara_id, 'camara_id')
    except ValueError:
        return jsonify({"error": "Invalid field: camara_id"}), 400

    try:
        movimentacao = db.move_lote_to_camara(epc_tag=epc_tag, camara_id=camara_id)
        return jsonify(movimentacao), 201
    except ValueError as e:
        return jsonify({"error": str(e)}), value_error_status(str(e))
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/camaras', methods=['GET'])
def get_camaras():
    """Lista câmaras em formato simples.

    Retorna id e nome para uso em formulários e seletores.
    """
    try:
        camaras = db.fetch_camaras()
        return jsonify(camaras)
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/predios', methods=['POST'])
def create_predio():
    """Cria um prédio.

    Espera JSON com nome obrigatório e endereço opcional.
    """
    data = request.json or {}
    nome = data.get('nome')
    endereco = data.get('endereco')
    endereco_data = data.get('endereco_detalhes') or data.get('endereco_data')

    if not nome:
        return jsonify({"error": "Missing required field: nome"}), 400

    try:
        predio = db.create_predio(nome=nome, endereco=endereco, endereco_data=endereco_data)
        return jsonify(predio), 201
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/api/predios/<string:predio_id>', methods=['PUT'])
def update_predio(predio_id):
    """Atualiza um prédio.

    Parâmetros:
        predio_id: id do prédio recebido na rota.
    """
    data = request.json or {}
    nome = data.get('nome')
    endereco = data.get('endereco')
    endereco_data = data.get('endereco_detalhes') or data.get('endereco_data')

    if not nome:
        return jsonify({"error": "Missing required field: nome"}), 400

    try:
        predio_id = normalize_uuid_id(predio_id, 'predio_id')
        predio = db.update_predio(
            predio_id=predio_id,
            nome=nome,
            endereco=endereco,
            endereco_data=endereco_data
        )
        return jsonify(predio), 200
    except ValueError as e:
        return jsonify({"error": str(e)}), value_error_status(str(e))
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/api/predios/<string:predio_id>', methods=['DELETE'])
def delete_predio(predio_id):
    """Exclui um prédio.

    Parâmetros:
        predio_id: id do prédio recebido na rota.
    """
    try:
        predio_id = normalize_uuid_id(predio_id, 'predio_id')
        result = db.delete_predio(predio_id=predio_id)
        return jsonify(result), 200
    except ValueError as e:
        return jsonify({"error": str(e)}), value_error_status(str(e))
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/camaras/<string:camara_id>', methods=['GET'])
def get_camara_detalhes(camara_id):
    """Retorna detalhes e ocupação de uma câmara.

    Parâmetros:
        camara_id: id da câmara recebido na rota.
    """
    try:
        camara_id = normalize_uuid_id(camara_id, 'camara_id')
        camara = db.fetch_camara_detalhes(camara_id)
        if not camara:
            return jsonify({"error": "Camara not found"}), 404
        return jsonify(camara), 200
    except ValueError as e:
        return jsonify({"error": str(e)}), value_error_status(str(e))
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/camaras', methods=['POST'])
def create_camara():
    """Cria uma câmara.

    Espera JSON com predio_id e nome obrigatórios, além de capacidade_vagas
    opcional.
    """
    data = request.json or {}
    predio_id = data.get('predio_id')
    nome = data.get('nome')
    capacidade_vagas = data.get('capacidade_vagas')

    if predio_id is None or not nome:
        return jsonify({"error": "Missing required fields: predio_id and nome"}), 400

    try:
        predio_id = normalize_uuid_id(predio_id, 'predio_id')
        camara = db.create_camara(
            predio_id=predio_id,
            nome=nome,
            capacidade_vagas=capacidade_vagas
        )
        return jsonify(camara), 201
    except ValueError as e:
        return jsonify({"error": str(e)}), value_error_status(str(e))
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/api/camaras/<string:camara_id>', methods=['PUT'])
def update_camara(camara_id):
    """Atualiza uma câmara.

    Parâmetros:
        camara_id: id da câmara recebido na rota.
    """
    data = request.json or {}
    predio_id = data.get('predio_id')
    nome = data.get('nome')
    capacidade_vagas = data.get('capacidade_vagas')

    if predio_id is None or not nome:
        return jsonify({"error": "Missing required fields: predio_id and nome"}), 400

    try:
        camara_id = normalize_uuid_id(camara_id, 'camara_id')
        predio_id = normalize_uuid_id(predio_id, 'predio_id')
        camara = db.update_camara(
            camara_id=camara_id,
            predio_id=predio_id,
            nome=nome,
            capacidade_vagas=capacidade_vagas
        )
        return jsonify(camara), 200
    except ValueError as e:
        return jsonify({"error": str(e)}), value_error_status(str(e))
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/api/camaras/<string:camara_id>', methods=['DELETE'])
def delete_camara(camara_id):
    """Exclui uma câmara.

    Parâmetros:
        camara_id: id da câmara recebido na rota.
    """
    try:
        camara_id = normalize_uuid_id(camara_id, 'camara_id')
        result = db.delete_camara(camara_id=camara_id)
        return jsonify(result), 200
    except ValueError as e:
        return jsonify({"error": str(e)}), value_error_status(str(e))
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/sensores', methods=['POST'])
def create_sensor():
    """Cria um sensor.

    Espera JSON com camara_id obrigatório e modelo/ativo opcionais.
    """
    data = request.json or {}
    camara_id = data.get('camara_id')
    modelo = data.get('modelo', 'PN5180')
    ativo = data.get('ativo', True)

    if camara_id is None:
        return jsonify({"error": "Missing required field: camara_id"}), 400

    try:
        camara_id = normalize_uuid_id(camara_id, 'camara_id')
        sensor = db.create_sensor(
            camara_id=camara_id,
            modelo=modelo,
            ativo=ativo
        )
        return jsonify(sensor), 201
    except ValueError as e:
        return jsonify({"error": str(e)}), value_error_status(str(e))
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/api/sensores/<string:sensor_id>', methods=['PUT'])
def update_sensor(sensor_id):
    """Atualiza um sensor.

    Parâmetros:
        sensor_id: id do sensor recebido na rota.
    """
    data = request.json or {}
    camara_id = data.get('camara_id')
    modelo = data.get('modelo', 'PN5180')
    ativo = data.get('ativo', True)

    if camara_id is None:
        return jsonify({"error": "Missing required field: camara_id"}), 400

    try:
        sensor_id = normalize_uuid_id(sensor_id, 'sensor_id')
        camara_id = normalize_uuid_id(camara_id, 'camara_id')
        sensor = db.update_sensor(
            sensor_id=sensor_id,
            camara_id=camara_id,
            modelo=modelo,
            ativo=ativo
        )
        return jsonify(sensor), 200
    except ValueError as e:
        return jsonify({"error": str(e)}), value_error_status(str(e))
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/api/sensores/<string:sensor_id>', methods=['DELETE'])
def delete_sensor(sensor_id):
    """Exclui um sensor.

    Parâmetros:
        sensor_id: id do sensor recebido na rota.
    """
    try:
        sensor_id = normalize_uuid_id(sensor_id, 'sensor_id')
        result = db.delete_sensor(sensor_id=sensor_id)
        return jsonify(result), 200
    except ValueError as e:
        return jsonify({"error": str(e)}), value_error_status(str(e))
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/tag_event', methods=['POST'])
def handle_tag_event():
    """Recebe eventos RFID de sensores.

    Espera JSON com epc_tag, sensor_id e rssi opcional. Encaminha o
    processamento para db.process_tag_event().
    """
    data = request.get_json(silent=True) or {}
    epc_tag = data.get('epc_tag')
    sensor_id = data.get('sensor_id')
    event = data.get('event', 'READ')
    rssi = data.get('rssi', 0)

    if not epc_tag or not sensor_id:
        return jsonify({"error": "Missing required fields"}), 400

    try:
        sensor_id = normalize_uuid_id(sensor_id, 'sensor_id')
        success, message = db.process_tag_event(epc_tag, sensor_id, event, rssi)
        if not success:
            return jsonify({"error": message}), 404
        return jsonify({"message": message}), 200
    except ValueError as e:
        return jsonify({"error": str(e)}), value_error_status(str(e))
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/dashboard', methods=['GET'])
def get_dashboard():
    """Retorna dados consolidados para o dashboard.

    A resposta inclui contadores e últimas movimentações calculadas no banco.
    Os parâmetros opcionais ``inicio`` e ``fim`` (ISO 8601, horário local, fim
    exclusivo) limitam o total e a lista de movimentações ao período.
    """
    try:
        try:
            inicio = datetime.fromisoformat(request.args['inicio']) if request.args.get('inicio') else None
            fim = datetime.fromisoformat(request.args['fim']) if request.args.get('fim') else None
        except ValueError:
            return jsonify({"error": "Parâmetros inicio/fim devem estar em ISO 8601"}), 400
        dashboard_data = db.fetch_dashboard_data(inicio, fim)
        attach_previsao(dashboard_data["ultimas_movimentacoes"], id_key="produto_id")
        return jsonify(dashboard_data)
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/infraestrutura', methods=['GET'])
def get_infraestrutura():
    """Retorna dados consolidados da infraestrutura.

    Inclui prédios, câmaras, sensores e contadores para a tela administrativa.
    """
    try:
        infra_data = db.fetch_infraestrutura_data()
        return jsonify(infra_data)
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    
@app.route('/api/produtos', methods=['GET'])
def get_produtos():
    """Retorna dados da página de produtos.

    Inclui produtos cadastrados e lotes ainda sem associação válida. Com
    ``limit``/``offset``/``busca`` devolve só uma página de produtos; sem
    ``limit`` devolve todos (usado pelas notificações de lotes sem produto).
    """
    try:
        limit, offset, busca = read_pagination_args()
        produtos_data = db.fetch_pagina_produtos_data(limit=limit, offset=offset, busca=busca)
        # Só a listagem paginada exibe a previsão; a chamada sem limit serve às notificações.
        if limit is not None:
            attach_previsao(produtos_data["produtos"], id_key="id")
        return jsonify(produtos_data)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return jsonify({"error": str(e)}), 500


def attach_previsao(itens, id_key):
    """Anexa ``previsao`` (demanda prevista, status e pedido sugerido) a cada item.

    Itens cujo produto não tem previsão recebem ``previsao = None``.
    """
    previsoes = previsao_db.fetch_previsoes_por_produto(item.get(id_key) for item in itens)
    for item in itens:
        item["previsao"] = previsoes.get(str(item.get(id_key)))


@app.route('/api/previsoes/resumo', methods=['GET'])
def get_previsoes_resumo():
    """Retorna a execução de previsão mais recente e os totais de reposição.

    Resposta: {"execucao", "total_produtos", "produtos_repor",
    "produtos_inativos", "unidades_previstas", "unidades_sugeridas"};
    {"execucao": null} quando nenhuma previsão foi importada.
    """
    try:
        return jsonify(previsao_db.fetch_resumo_previsao())
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/api/previsoes', methods=['GET'])
def get_previsoes():
    """Lista uma página de previsões por produto da execução mais recente.

    Parâmetros opcionais: ``limit`` (1 a 200, padrão 50), ``offset``,
    ``busca`` (nome do produto) e ``status`` (REPOR, OK ou INATIVO).
    """
    try:
        limit, offset, busca = read_pagination_args(default_limit=50)
        status = request.args.get('status', '').strip().upper() or None
        return jsonify(previsao_db.fetch_previsoes(limit=limit, offset=offset, busca=busca, status=status))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# Temporary dictionary to store live device statuses
# In the future, this can be moved into your PostgreSQL db.
live_devices = {}

@app.route('/api/dispositivos/ping', methods=['POST'])
def dispositivo_ping():
    """Registra heartbeat de um dispositivo.

    Espera JSON com dispositivo_id. Atualiza o status em memória usando o IP
    remoto e o timestamp atual.
    """
    data = request.json or {}
    dispositivo_id = data.get('dispositivo_id')
    
    # Flask automatically grabs the IP of whatever device sent the request!
    ip_address = request.remote_addr 
    
    if not dispositivo_id:
        return jsonify({"error": "Missing dispositivo_id"}), 400

    # Record the heartbeat timestamp and IP
    live_devices[str(dispositivo_id)] = {
        "last_seen": time.time(),
        "ip_address": ip_address,
        "status": "Online"
    }
    return jsonify({"message": "Heartbeat acknowledged"}), 200

@app.route('/api/dispositivos/status/<dispositivo_id>', methods=['GET'])
def get_dispositivo_status(dispositivo_id):
    """Consulta o status em memória de um dispositivo.

    Parâmetros:
        dispositivo_id: id recebido na rota.

    Considera o dispositivo offline quando o último ping passou de 15 segundos.
    """
    dispositivo = live_devices.get(str(dispositivo_id))

    if dispositivo:
        # If we haven't heard from the ESP32 in over 15 seconds, consider it offline
        if time.time() - dispositivo["last_seen"] > 15:
            dispositivo["status"] = "Offline"
        return jsonify(dispositivo), 200
        
    # If the sensor has never pinged the server since the server booted
    return jsonify({"status": "Unknown", "ip_address": "N/A"}), 404

@app.route('/api/dispositivos/status', methods=['GET'])
def get_all_dispositivo_statuses():
    """Lista o status de todos os dispositivos que já enviaram ping.

    Recalcula o estado offline com base no tempo desde last_seen e retorna um
    objeto indexado pelo id do dispositivo.
    """
    current_time = time.time()
    results = {}
    for sid, info in live_devices.items():
        status = info["status"]
        if current_time - info["last_seen"] > 15:
            status = "Offline"
        results[sid] = {
            "status": status,
            "ip_address": info["ip_address"]
        }
    return jsonify(results), 200

def initialize_runtime():
    """Executa inicializações idempotentes antes de servir requisições."""
    attempts = max(1, int(os.getenv("DB_STARTUP_RETRIES", "1")))
    retry_delay = max(0.1, float(os.getenv("DB_STARTUP_RETRY_DELAY", "2")))
    last_error = None

    for attempt in range(1, attempts + 1):
        try:
            init_auth_schema()
            return
        except Exception as error:
            last_error = error
            if attempt == attempts:
                break
            print(
                f"Database initialization attempt {attempt}/{attempts} failed; "
                f"retrying in {retry_delay}s: {error}"
            )
            time.sleep(retry_delay)

    raise RuntimeError("Could not initialize the Fabritag database schema") from last_error


if __name__ == '__main__':
    print("Starting Fabritag Backend (Modularized)...")
    initialize_runtime()
    debug_enabled = os.getenv("FLASK_DEBUG", "false").lower() == "true"
    app.run(debug=debug_enabled, host='0.0.0.0', port=int(os.getenv("PORT", "5000")))
