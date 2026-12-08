# Semora

**A self-hosted natural-language analytics workbench for relational data.**

English · [简体中文](README.zh-CN.md) · [Quickstart](#quickstart) · [Demo](docs/DEMO.md) · [Query workflow](#natural-language-queries) · [Contact](#contact)

Ask Semora a business question. It uses the tables, fields, and relationships in a business domain to interpret the request, asks for clarification when needed, and runs read-only SQL. The workbench shows the results, the SQL, and an execution record.

## Features

- **Turn database schema into a business model.** Scan tables, columns, keys, and comments, then run relationship analysis on demand. Review proposed joins, including composite keys, cardinality, and join conditions, before using them in reusable business domains.
- **Resolve business ambiguity before it becomes a SQL error.** Interpret requests against the domain model and, when connected, WeKnora business knowledge. If choices such as date range, grouping, or metric definition would change the answer, Semora asks the user to clarify and continues with the confirmed scope.
- **Validate SQL before hitting the database.** Check table references and SQL structure against the selected domain, compile for the target dialect, and run an `EXPLAIN` preflight where supported. Read-only execution is bounded by configurable timeouts and result limits.
- **Query across data sources in a single request.** Execute steps against their respective sources, pass intermediate keys between steps, and use DuckDB to join or aggregate the intermediate results within the query.
- **Trace the answer back to the query.** Inspect the interpreted requirements, returned rows, SQL, and execution record in the workbench. See which step failed when a query cannot finish.

## System architecture

```mermaid
flowchart TD
    U["Business users"] --> W["Query Workbench and admin console"]
    W -->|HTTP / SSE| A["API · Clarification and query orchestration"]
    A --> O["Ontology Core · Business domains and relationships"]
    A --> E["SQL Executor · Metadata scanning and read-only queries"]
    A --> M["Model provider"]
    A -.-> K["Optional WeKnora knowledge base"]
    E --> D[("Business data sources · Native protocols and JDBC")]
    A --> Q["DuckDB · In-query compute"]
    A --> P[("Platform state · Metadata and query history")]
    O --> P
    A --> R[("Relationship analysis recovery volume")]
```

The web console uses Vue 3, TypeScript, and TDesign. FastAPI and LangGraph orchestrate queries, with SQLGlot for validation and dialect conversion. The Go ontology service manages business domains, and a Python executor with a Java JDBC worker accesses databases. Platform state stores metadata, query history, and workflow checkpoints. Relationship analysis recovery files have their own volume.

## Quickstart

### 1. Start Semora

Requires Docker Engine or Docker Desktop with Docker Compose v2.

```sh
git clone https://github.com/aikernix/semora-community.git
cd semora-community
cp .env.example .env
docker compose -f docker-compose.yml -f deploy/compose.mvp.yml up -d --build web
```

Open the [workbench](http://127.0.0.1:5173) and configure an OpenAI-compatible model under **System Settings** (系统设置). Compose runs the database migrations automatically. [API docs](http://127.0.0.1:8000/docs) · [Health check](http://127.0.0.1:8000/healthz)

### 2. Load and bind the demo data

Load synthetic orders into a separate schema in the local PostgreSQL container.

```sh
docker compose -f docker-compose.yml -f deploy/compose.mvp.yml exec -T postgres \
  psql -v ON_ERROR_STOP=1 -U semora -d semora_business < examples/sales_demo.sql
```

Add a PostgreSQL data source. These credentials are for the default local Compose stack.

| Field | Value |
| --- | --- |
| Name | Sales Demo |
| Host and port | `postgres:5432` |
| Database | `semora_business` |
| Username and password | Both `semora_reader` |
| Schema under advanced settings | `semora_sales_demo` |

Test the connection, create the source, and wait for schema scanning to finish. Click **Reanalyze Relationships** (重新分析关联关系). In **Ontology Studio** (本体工作室), create a business domain named **Sales Analytics** with ID `sales_demo` and bind **Sales Demo**.

### 3. Ask a question

Select **Sales Analytics** in the query workbench. Start a new query, name it **October sales by channel**, and enter:

> For completed orders in October 2026, show total paid amount in CNY and order count by sales channel, sorted by paid amount descending.

Expected results are **Online: 218.00 CNY, 2 orders**, **Retail: 149.00 CNY, 1 order**, and **Partner: 75.00 CNY, 1 order**. The cancelled order and the November order are excluded. Open **Execution Record** to inspect the SQL.

## Workflows

### Schema scanning and relationship analysis

```mermaid
flowchart LR
    A["Add a data source"] --> B["Scan table metadata"]
    B --> C["Start relationship analysis"]
    C --> D{"Validate candidate relationships"}
    D -->|Verified| E["Publish to the ontology"]
    D -->|Insufficient evidence| F["Keep pending"]
    D -->|Disproved| G["Exclude"]
```

### Natural-language queries

Semora gathers the material needed to answer a question, clarifies the business meaning when needed, and validates the SQL before read-only execution.

```mermaid
%%{init: {"flowchart": {"wrappingWidth": 230, "nodeSpacing": 25, "rankSpacing": 35}}}%%
flowchart TD
    question["Submit a business question"] --> context["Gather context as needed<br/>Search knowledge and find ontology objects and relationships"]
    context --> interpret["Interpret the request and outline the query"]
    interpret --> decision{"Are the request and evidence sufficient?"}
    decision -->|Need more context| context
    decision -->|Business ambiguity| clarify["Show a clarification card"]
    clarify --> respond["User selects an option or adds details"]
    respond --> interpret
    decision -->|Configuration gap| gap["Keep the request and show<br/>the missing configuration"]
    decision -->|Ready| author["Generate a query plan<br/>and target-dialect SQL"]
    author --> review["Check business intent<br/>for complex queries"]
    review --> validate["Validate SQL structure,<br/>references and scope"]
    validate --> explain["Run EXPLAIN where supported"]
    explain -->|Passed| execute["Run the read-only plan<br/>Pass results across sources as needed"]
    execute --> result["Return results and optional summary<br/>Keep SQL and execution records"]
    validate -->|Repairable error| repair["Repair the SQL using the error details<br/>Up to three repairs"]
    explain -->|Repairable error| repair
    execute -->|Repairable error| repair
    repair --> validate

    classDef user fill:#fff4d2,stroke:#bf8b34,color:#382707
    classDef agent fill:#f2eaff,stroke:#8956bd,color:#342344
    classDef system fill:#e9f2ff,stroke:#5d86ba,color:#163453
    class question,respond user
    class interpret,author,review,repair agent
    class context,decision,clarify,gap,validate,explain,execute,result system
```

## Database connectivity

| Connection path | Included connectors |
| --- | --- |
| Native PostgreSQL protocol | PostgreSQL |
| Native MySQL protocol | MySQL, GoldenDB |
| Bundled JDBC drivers | Oracle, SQL Server, OceanBase, Vastbase |
| Custom JDBC | Administrator-supplied drivers |

Driver availability and validated query support vary by target database. SQL Server is bundled in the executor and is currently hidden in the create-source dialog. For custom JDBC, query execution requires a supported dialect and a verified read-only strategy.

## Source layout

| Path | What to find there |
| --- | --- |
| [`apps/web`](apps/web) | Web interface and browser tests |
| [`services/api`](services/api) | API, query workflow, metadata modeling, and SQL compilation |
| [`services/agent`](services/agent) | Agent runtime and model integration |
| [`services/ontology`](services/ontology) | Ontology service |
| [`services/executor`](services/executor) | Native adapters and JDBC worker |
| [`packages/contracts`](packages/contracts) | Shared request, workflow, and SQL plan models |
| [`deploy`](deploy) | Compose overlays and database migrations |

## Development checks

```sh
python -m pip install -r services/api/requirements.txt -r services/executor/requirements.txt pytest
python -m pytest services/api/tests

cd apps/web
npm ci
npm run build
npm run test:e2e
```

Browser tests use the local console by default. Set `SEMORA_WEB_URL` to select a running test instance.

## Contact

Scan the QR code in WeChat to add the author.

<img src="docs/images/author-wechat.jpg" alt="Author’s WeChat QR code" width="280" />

## License

Semora’s project code is available under the [PolyForm Noncommercial License 1.0.0](LICENSE). You may study, run locally, and modify it for purposes permitted by the license. Commercial use outside those permissions requires separate authorization from the rights holder.

Pull requests are welcome under the [Contributor License Agreement](CLA.md). See the [contribution guide](CONTRIBUTING.md) for how to accept it.

Versions previously released under the [MIT License](https://github.com/aikernix/semora-community/blob/73e877603ca1eb6cb7cfda5403ccb770ceff4eb4/LICENSE) remain available under their original terms. See the [copyright notice](NOTICE), [third-party notices](THIRD_PARTY_NOTICES.md), and [name and logo policy](TRADEMARKS.md) for details.
