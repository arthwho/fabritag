<div align="center">
<img src="src\lib\assets\logo-on-white.svg" alt="Fabritag logo" style="width: 25%;">

<strong>Fabritag</strong>

[![Python](https://img.shields.io/badge/Python-3776AB?logo=python&logoColor=fff)](#)
[![Postgres](https://img.shields.io/badge/Postgres-%23316192.svg?logo=postgresql&logoColor=white)](#)
[![C++](https://img.shields.io/badge/C++-%2300599C.svg?logo=c%2B%2B&logoColor=white)](#)
[![SvelteKit](https://img.shields.io/badge/SvelteKit-%23f1413d.svg?logo=svelte&logoColor=white)](#)
[![Flask](https://img.shields.io/badge/Flask-000?logo=flask&logoColor=fff)](#)
[![Docker](https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=fff)](#)
[![pnpm](https://img.shields.io/badge/pnpm-F69220?logo=pnpm&logoColor=fff)](#)

</div>

---

O Fabritag é um sistema de rastreamento de lotes por RFID. O repositório reúne:

- **Frontend** em SvelteKit: `src/routes`, `src/lib/components` e `src/lib/*.js`;
- **Backend** em Flask (API REST e endpoint dos leitores RFID): `src/lib/server`;
- **Banco de dados** PostgreSQL, com o schema em `src/lib/server/schema.sql`;
- **Firmware** do leitor RFID (ESP32 + PN5180): `firmware/`;
- **Previsão de demanda** (notebooks e scripts de ML): `docs/ml/`.

## Sumário

- [Qual forma de execução escolher](#qual-forma-de-execução-escolher)
- [Rodando com Docker (recomendado)](#rodando-com-docker-recomendado)
- [Rodando pelo `iniciar-dev.bat`](#rodando-pelo-iniciar-devbat)
- [Banco de dados](#banco-de-dados)
- [Dependências](#dependências)
- [Variáveis de ambiente](#variáveis-de-ambiente)
- [Estrutura de pastas](#estrutura-de-pastas)
- [Problemas comuns](#problemas-comuns)

## Qual forma de execução escolher

| | Docker Compose | `iniciar-dev.bat` |
|---|---|---|
| Uso indicado | **Forma preferida.** Uso diário e testes do sistema completo | Desenvolvimento do frontend/backend com recarga automática |
| Precisa do Docker? | Sim | Só para o banco (ou um PostgreSQL instalado no Windows) |
| Precisa de Node, pnpm e Python? | Não | Sim |
| Banco de dados | Sobe junto, em container | Usa um PostgreSQL já rodando (o do Docker ou um nativo) |
| Endereço do app | `http://localhost:3000` | `http://localhost:5173` |
| Reflete alterações no código | Só depois de `docker compose up --build` | Na hora (hot reload) |

## Rodando com Docker (recomendado)

### 1. Instale o Docker

O Docker **precisa estar instalado e em execução**. No Windows, instale o
[Docker Desktop](https://www.docker.com/products/docker-desktop/) (ele já
inclui o Docker Compose) e abra o programa antes de rodar os comandos. Para
conferir:

```powershell
docker --version
docker compose version
```

Não é preciso instalar Node, pnpm, Python nem PostgreSQL: as imagens do
Docker baixam e instalam tudo isso sozinhas.

### 2. Crie o arquivo `.env`

Na raiz do projeto, copie o modelo:

```powershell
Copy-Item .env.example .env
```

Abra o `.env` e troque as senhas `troque-esta-senha` (`DB_PASSWORD` e
`ADMIN_PASSWORD`). As demais variáveis podem ficar como estão. Veja a
[tabela de variáveis](#variáveis-de-ambiente).

> Se você já tem um PostgreSQL instalado no Windows usando a porta 5432, mude
> `POSTGRES_HOST_PORT=5433` no `.env` para evitar conflito.

### 3. Suba os containers

```powershell
docker compose up --build -d
```

Na primeira vez, o Docker baixa as imagens, instala as dependências e cria o
banco, o que leva alguns minutos. As próximas inicializações são rápidas.

Quando os três serviços estiverem `healthy`:

| Serviço | Endereço | O que é |
|---|---|---|
| `frontend` | <http://localhost:3000> | Aplicação web (abra no navegador) |
| `backend` | <http://localhost:5000> | API Flask e endpoint dos leitores RFID |
| `database` | `127.0.0.1:5432` (ou a porta de `POSTGRES_HOST_PORT`) | PostgreSQL 18 |

### 4. Faça login

O backend cria um administrador na primeira inicialização com o e-mail e a
senha definidos em `ADMIN_EMAIL` e `ADMIN_PASSWORD` no `.env`
(padrão: `admin@fabritag.com`).

### Comandos do dia a dia

```powershell
docker compose ps
```

```powershell
docker compose logs -f
```

```powershell
docker compose logs -f backend
```

Depois de alterar o código, reconstrua as imagens:

```powershell
docker compose up --build -d
```

Para parar os containers mantendo os dados do banco:

```powershell
docker compose down
```

Para apagar também o banco e começar do zero (irreversível):

```powershell
docker compose down -v
```

## Rodando pelo `iniciar-dev.bat`

Esse modo roda o frontend (Vite) e o backend (Flask) direto no Windows, com
recarga automática ao salvar arquivos. Ele é útil para desenvolver, mas
**precisa de um banco PostgreSQL rodando**, e o mais simples é usar o do Docker.

### 1. Instale as dependências no computador

- [Node.js](https://nodejs.org/) 22 ou superior;
- [pnpm](https://pnpm.io/installation) 10 (`npm install -g pnpm` ou `corepack enable`);
- [Python](https://www.python.org/downloads/) 3.12 ou superior, marcando a opção
  **"Add Python to PATH"** na instalação;
- Docker Desktop (para o banco) **ou** PostgreSQL 18 instalado no Windows.

O `.bat` confere se o Python e o pnpm estão no PATH e avisa se faltar algum.

### 2. Instale os pacotes do frontend (só na primeira vez)

```powershell
pnpm install
```

As bibliotecas Python do backend (`src/lib/server/requirements.txt`) são
instaladas automaticamente a cada execução, pelo script `dev:backend` do
`package.json`. Se preferir isolá-las, crie e ative um ambiente virtual
(`python -m venv .venv`) antes de rodar o `.bat`.

### 3. Suba só o banco no Docker

```powershell
docker compose up -d database
```

### 4. Aponte o backend local para o banco

O backend lê o `.env` da raiz do projeto. Acrescente estas linhas ao `.env`
(o backend local usa `DB_PASS`, enquanto o Docker usa `DB_PASSWORD`):

```env
DB_HOST=localhost
DB_PORT=5432
DB_PASS=<mesmo valor de DB_PASSWORD>
```

Use em `DB_PORT` o mesmo valor de `POSTGRES_HOST_PORT`. Se você usar um
PostgreSQL nativo em vez do Docker, coloque aqui a porta, o usuário e a senha
dele e crie o banco com o `schema.sql` (veja [Banco de dados](#banco-de-dados)).

### 5. Execute o `.bat`

Dê dois cliques em `iniciar-dev.bat` ou rode no terminal:

```powershell
.\iniciar-dev.bat
```

Ele executa `pnpm run dev`, que sobe ao mesmo tempo:

- o frontend em <http://localhost:5173>;
- o backend em <http://localhost:5000>.

Para encerrar, pressione `Ctrl+C` na janela do terminal.

> Não rode o `.bat` com os containers `backend` e `frontend` ligados: os dois
> modos disputam a porta 5000. Se estiverem ativos, pare-os com
> `docker compose stop backend frontend`.

## Banco de dados

### Onde está

- **No Docker:** serviço `database` do `compose.yaml` (imagem
  `postgres:18-alpine`). Os dados ficam no volume Docker `postgres_data_v18`,
  então continuam salvos depois de `docker compose down`. Só são apagados com
  `docker compose down -v`.
- **Schema:** `src/lib/server/schema.sql`. Na primeira vez que o volume é
  criado, o PostgreSQL executa esse arquivo e cria todas as tabelas. Se o volume
  já existir, o arquivo não roda de novo.
- **Acesso ao banco:** `src/lib/server/database_manager.py` (pool de conexões
  usado pelo backend).

### Como conectar (DBeaver, pgAdmin, psql)

| Campo | Valor |
|---|---|
| Host | `localhost` |
| Porta | valor de `POSTGRES_HOST_PORT` (padrão `5432`) |
| Banco | valor de `DB_NAME` (padrão `fabritag`) |
| Usuário | valor de `DB_USER` (padrão `postgres`) |
| Senha | valor de `DB_PASSWORD` |

A porta só aceita conexões da própria máquina (`127.0.0.1`). Também dá para
abrir o `psql` dentro do container, sem instalar nada:

```powershell
docker compose exec database psql -U postgres -d fabritag
```

### Banco inicial vazio e carga da base histórica

O banco criado pelo Docker começa só com as tabelas e o usuário administrador.
Para ter dados de demonstração, dá para carregar a base pública Online Retail II
(cerca de 4,7 mil produtos, 547 mil lotes e 1 milhão de movimentações), que já
está processada em `docs/ml/online_retail_output/`. A carga roda dentro de um
container temporário do backend e leva alguns minutos:

```powershell
docker compose run --rm --no-deps -v "${PWD}/docs/ml:/work:ro" --entrypoint python backend /work/populate_online_retail.py /work/online_retail_output --apply
```

Sem `--apply`, o script só valida os arquivos. Ele pode ser executado de novo
sem duplicar dados. A geração das previsões de demanda (página `/previsao`)
está descrita em
[`docs/ml/ML_IMPLEMENTATION_CHECKLIST.md`](docs/ml/ML_IMPLEMENTATION_CHECKLIST.md).

### Backup e restauração

```powershell
docker compose exec database pg_dump -U postgres -Fc fabritag -f /tmp/fabritag.dump
```

```powershell
docker compose cp database:/tmp/fabritag.dump ./tmp/fabritag.dump
```

A pasta `tmp/` é ignorada pelo git. Não versione dumps: eles contêm dados de
usuários.

## Dependências

| Dependência | Docker Compose | `iniciar-dev.bat` |
|---|---|---|
| Docker Desktop | **Instalar** | Instalar, se o banco for o do Docker |
| Node.js 22 | Instalado pela imagem | **Instalar** |
| pnpm 10 | Instalado pela imagem | **Instalar** |
| Pacotes do frontend (`package.json`) | Instalados pela imagem | **Rodar `pnpm install`** |
| Python 3.12 | Instalado pela imagem | **Instalar** |
| Pacotes do backend (`flask`, `psycopg2-binary`, `flask-cors`, `python-dotenv`, `gunicorn`) | Instalados pela imagem | Instalados automaticamente pelo `pnpm run dev` |
| PostgreSQL 18 | Instalado pela imagem | Usar o do Docker ou instalar no Windows |

Dependências opcionais, fora da execução do sistema:

- **Notebooks e scripts de ML** (`docs/ml/`): `pip install -r docs/ml/requirements.txt`
  (pandas, scikit-learn, numpy, matplotlib, Jupyter).
- **Firmware** (`firmware/`): Arduino IDE com suporte ao ESP32 e as bibliotecas
  do leitor PN5180 e do display.

## Variáveis de ambiente

Todas ficam no `.env` da raiz (modelo em `.env.example`). O `.env` não vai para
o git.

| Variável | Padrão | Uso |
|---|---|---|
| `DB_NAME` | `fabritag` | Nome do banco |
| `DB_USER` | `postgres` | Usuário do banco |
| `DB_PASSWORD` | — | Senha do banco no Docker |
| `POSTGRES_HOST_PORT` | `5432` | Porta do banco no Windows |
| `FRONTEND_PORT` | `3000` | Porta da aplicação web no Docker |
| `BACKEND_PORT` | `5000` | Porta da API no Docker |
| `APP_ORIGIN` | `http://localhost:3000` | Endereço público da aplicação |
| `CORS_ORIGINS` | `http://localhost:3000` | Origens aceitas pela API |
| `COOKIE_SECURE` | `false` | Use `true` quando houver HTTPS |
| `ADMIN_EMAIL` / `ADMIN_PASSWORD` | `admin@fabritag.com` / — | Administrador criado na primeira execução |
| `GOOGLE_CLIENT_ID` / `PUBLIC_GOOGLE_CLIENT_ID` | vazio | Login com Google (opcional) |
| `DB_HOST`, `DB_PORT`, `DB_PASS` | — | Só para o backend local do `iniciar-dev.bat` |

Antes de usar fora do ambiente local, troque todas as senhas, configure
`APP_ORIGIN`, restrinja `CORS_ORIGINS` e ative `COOKIE_SECURE=true`. As decisões
de arquitetura e o plano de ML em nuvem estão em
[`docs/architecture/containerizacao-e-ml.md`](docs/architecture/containerizacao-e-ml.md).

## Estrutura de pastas

```text
fabritag/
├─ compose.yaml                 # Orquestra database, backend e frontend
├─ .env.example                 # Modelo de variáveis de ambiente
├─ iniciar-dev.bat              # Execução local sem containers (modo dev)
├─ docker/
│  ├─ backend/Dockerfile        # Imagem do Flask (Python 3.12 + gunicorn)
│  └─ frontend/Dockerfile       # Build do SvelteKit e imagem Node 22
├─ src/
│  ├─ routes/                   # FRONTEND: páginas do SvelteKit (dashboard, produtos, previsão...)
│  │  └─ api/[...path]/         # Proxy do frontend para a API Flask
│  ├─ lib/
│  │  ├─ components/            # Componentes Svelte reutilizáveis
│  │  ├─ assets/                # Logos, ícones e imagens
│  │  └─ server/                # BACKEND: Flask, autenticação, acesso ao banco
│  │     ├─ backend_server.py   # Rotas da API
│  │     ├─ database_manager.py # Conexão com o PostgreSQL
│  │     ├─ schema.sql          # BANCO: criação das tabelas
│  │     └─ requirements.txt    # Dependências Python do backend
│  ├─ app.css
│  └─ app.html
├─ firmware/                    # Firmware do leitor RFID (ESP32 + PN5180)
├─ docs/
│  ├─ architecture/             # Decisões de arquitetura
│  ├─ changelog/                # Registro das alterações por data
│  └─ ml/                       # Previsão de demanda e carga da base histórica
├─ package.json
└─ pnpm-lock.yaml
```

## Problemas comuns

- **`docker` não é reconhecido / `cannot connect to the Docker daemon`:** o
  Docker Desktop não está instalado ou não está aberto.
- **Porta já em uso (5432, 5000 ou 3000):** mude `POSTGRES_HOST_PORT`,
  `BACKEND_PORT` ou `FRONTEND_PORT` no `.env`. A 5432 costuma estar ocupada por
  um PostgreSQL instalado no Windows.
- **Alterei o `schema.sql` e nada mudou:** o arquivo só roda quando o volume é
  criado. Aplique a mudança manualmente pelo `psql` ou recrie o banco com
  `docker compose down -v` (apaga os dados).
- **Mudei o código e o app no Docker não atualizou:** rode
  `docker compose up --build -d`.
- **O `.bat` diz que o Python ou o pnpm não foram encontrados:** instale-os e
  abra um novo terminal para recarregar o PATH.
- **Backend local não conecta ao banco:** confira `DB_HOST`, `DB_PORT` e
  `DB_PASS` no `.env` e se o container `database` está rodando
  (`docker compose ps`).
