# Semora

**面向企业的智能问数引擎 · 自然语言查询 · 可自托管**

[快速启动](#快速启动) · [界面演示](docs/DEMO.md) · [系统架构](#系统架构) · [查询流程](#自然语言查询) · [联系作者](#联系作者)

Semora 将关系型数据库的表结构、字段编码和企业知识整合为可复用的业务语义层。业务人员用日常语言提问，数据团队可以从查询结果追溯到指标定义、引用资料和实际执行的 SQL。

> 2026 年 10 月，每个销售渠道已完成的订单有多少笔，实付金额合计是多少？按金额从高到低排列。

[![Semora 查询工作台，按渠道展示订单笔数、实付金额和统计口径](docs/images/workbench-demo.png)](docs/DEMO.md)

## 核心能力

| 能力 | 如何支持业务分析 |
| :--- | :--- |
| **业务语义建模** | 从表结构、主外键和注释构建业务本体，借助 AI 识别表间关联，复用已核实的关系。 |
| **字段编码映射** | 从 Excel 多个工作表导入编码与释义，保留原文，查询时按数据源和字段核对实际取值。 |
| **企业知识检索** | 将业务文档整理为知识页面和图谱，按需检索指标公式、统计范围与纳入条件。 |
| **业务口径澄清** | 遇到影响结果的歧义，可在原任务中确认口径，再据此确定筛选条件、分组和计算粒度。 |
| **跨源联合分析** | 将一个问题拆解为多步查询，在各数据源分别执行，再用 DuckDB 关联或汇总中间结果。 |
| **只读查询执行** | 独立复核 SQL 与业务口径的一致性，校验引用范围，适配数据库方言并以只读方式执行。 |
| **查询结果追溯** | 从结果回看原始需求、用户确认的口径、引用资料、SQL 和参数，逐步核对数字的来源。 |

[查看完整演示，了解一笔订单如何计入成交额 →](docs/DEMO.md)

## 系统架构

Semora 以**业务域**组织查询上下文。业务本体描述数据之间的关系，数据字典解释字段取值，知识中心提供指标定义和统计规则。智能编排层结合这些依据生成并复核 SQL，查询执行层负责只读访问和跨源计算。

[![Semora 五层架构，依次为应用交互层、智能编排层、业务语义层、查询执行层和基础设施层](docs/images/semora-architecture.svg)](docs/images/semora-architecture.svg)

<details>
<summary>查看各层的技术实现与部署方式</summary>

| 架构层 | 技术实现 |
| :--- | :--- |
| 应用交互层 | Vue 3、TypeScript 和 TDesign 构建统一工作台。前端通过 HTTP 调用 API，通过 SSE 接收任务进度。 |
| 智能编排层 | FastAPI 与 LangGraph 协调需求理解、资料检索、口径澄清、SQL 生成与复核，保留流程检查点。 |
| 业务语义层 | Go 本体服务管理业务域、对象和关联。数据字典按数据源与字段提供编码依据，知识中心按业务域绑定的知识库检索文档。 |
| 查询执行层 | SQLGlot 校验 SQL 并转换方言。Python 执行器通过原生协议或 Java JDBC Worker 访问业务库，DuckDB 在单次查询内处理跨源结果。 |
| 基础设施层 | PostgreSQL 保存平台元数据、查询历史和流程检查点，关联分析的恢复文件使用独立卷。模型服务通过兼容 OpenAI 的接口接入。 |

**知识中心**集成在 Semora 工作台中。配套的 `semora-knowledge` 服务基于 [WeKnora](https://github.com/Tencent/WeKnora) 构建，复用系统模型，配合文档解析器和 Redis 处理知识任务。配套部署时，平台与知识服务共用一个 PostgreSQL 实例，分别使用独立数据库。也可以[连接已有知识服务](deploy/knowledge/README.md#连接已有-weknora)，沿用该实例的模型与索引配置。

</details>

## 快速启动

### 1. 启动服务

需要 Docker Engine 或 Docker Desktop，以及 Docker Compose v2。以下步骤适用于本地体验，默认关闭认证。请在隔离网络中运行，部署到共享环境前请配置认证、访问范围并更换示例凭据。

以下命令启动基础环境，支持业务建模、数据字典和智能问数。**如需同时部署知识中心的文档解析与检索服务，请直接按[知识中心部署说明](deploy/knowledge/README.md#全新安装时一并启动知识服务)操作**，无需预先复制 `.env` 或执行下方命令。

```sh
git clone https://github.com/aikernix/semora-community.git
cd semora-community
cp .env.example .env
docker compose -f docker-compose.yml -f deploy/compose.mvp.yml up -d --build web
```

打开 [Web 工作台](http://127.0.0.1:5173)，在「模型与设置」配置兼容 OpenAI 接口的模型。Compose 会自动执行数据库迁移。[API 文档](http://127.0.0.1:8000/docs) · [健康检查](http://127.0.0.1:8000/healthz)

### 2. 导入并绑定示例数据

以下命令把合成订单写入本地 PostgreSQL 的独立 Schema。

```sh
docker compose -f docker-compose.yml -f deploy/compose.mvp.yml exec -T postgres \
  psql -v ON_ERROR_STOP=1 -U semora -d semora_business < examples/sales_demo.sql
```

在「数据源」添加 PostgreSQL。以下账号仅用于默认本地 Compose 环境。

| 字段 | 示例值 |
| --- | --- |
| 名称 | Sales Demo |
| 数据库地址和端口 | `postgres:5432` |
| 数据库名 | `semora_business` |
| 用户名和密码 | 均为 `semora_reader` |
| Schema（高级连接配置） | `semora_sales_demo` |

测试连接后创建数据源。表结构扫描完成后，在「关联关系」中点击「AI构建关联关系」。随后在「业务域」创建业务域「销售分析」，标识填写 `sales_demo`，绑定 **Sales Demo**。

### 3. 提交问题

在查询工作台选择「销售分析」，新建查询，名称填写「十月渠道成交额」，需求填写：

> 按渠道汇总 2026 年 10 月已完成订单的成交金额（元）和订单数，按成交金额降序排列。

预期结果为 **Online 218.00 元／2 单、Retail 149.00 元／1 单、Partner 75.00 元／1 单**。取消订单和 11 月订单不会计入。页面展示结果，可打开「执行记录」查看 SQL。

### 4. 补充业务资料（可选）

- **字段编码**　进入「数据源」，打开对应连接的「数据字典」，导入多工作表 Excel（`.xlsx`、`.xls`）。例如，示例订单的字段名为 `status`，可在同一行填写 `completed=已完成，cancelled=已取消`。导入报告列出异常位置。仅有业务名称的字典项可保存，补全字段名后更便于按字段检索。
- **指标与口径**　启用知识服务后，在「知识中心」上传业务文档、查看知识图谱并测试检索，再进入「业务域」绑定知识库。已有实例可通过[连接配置](deploy/knowledge/README.md#连接已有-weknora)接入。

使用外部模型时，问数和导入可能将问题、字段说明、样本值和文档片段发给模型服务。请确认数据使用范围并按需脱敏。

## 工作流程

### 表结构扫描与关联分析

```mermaid
flowchart LR
    A["添加数据源"] --> B["扫描表结构"]
    B --> C["手动启动关联分析"]
    C --> D{"校验候选关联"}
    D -->|通过| E["写入生效本体"]
    D -->|证据不足| F["待确认"]
    D -->|不成立| G["排除"]
```

### 自然语言查询

Semora 优先在可用上下文内加载当前业务域的结构和关联，结合字典原文、可用样本和知识证据生成 SQL，再独立复核。资料较多时按需选择和分批处理。业务口径有歧义时可以补充答复，每次查询最多澄清三轮。

查询时长和返回行数可配置。对于支持 `EXPLAIN` 的数据源，Semora 会在执行前进行预检。临时补齐的关联只用于当前查询。无法确认关联时会保留需求，补齐配置后可回到原任务继续。

```mermaid
%%{init: {"flowchart": {"wrappingWidth": 230, "nodeSpacing": 25, "rankSpacing": 35}}}%%
flowchart TD
    question["提交业务问题"] --> context["准备业务域结构、字段证据和相关知识"]
    context --> decision{"资料能否支持查询？"}
    decision -->|缺少必要关联| gap["尝试临时补齐或提示补充配置"]
    gap -->|补齐后| context
    decision -->|可生成| author["结合原始问题和已确认口径生成 SQL"]
    author --> review["复核查询口径与 SQL"]
    review -->|存在业务歧义| clarify["展示澄清卡片"]
    clarify --> respond["用户选择或补充口径"]
    respond --> context
    review --> validate["校验 SQL 结构、引用和执行范围"]
    validate --> explain["在支持的数据源上做 EXPLAIN 预检"]
    explain -->|校验通过| execute["按计划执行只读查询<br/>按需在数据源间传递中间结果"]
    execute --> result["返回结果，按需生成结果说明<br/>保留 SQL 和执行记录"]
    validate -->|可修复错误| repair["根据错误详情定向修复 SQL<br/>最多修复三次"]
    explain -->|可修复错误| repair
    execute -->|可修复错误| repair
    repair --> validate

    classDef user fill:#fff4d2,stroke:#bf8b34,color:#382707
    classDef agent fill:#f2eaff,stroke:#8956bd,color:#342344
    classDef system fill:#e9f2ff,stroke:#5d86ba,color:#163453
    class question,respond user
    class author,review,repair agent
    class context,decision,clarify,gap,validate,explain,execute,result system
```

## 数据库接入

| 接入方式 | 已提供的适配 |
| --- | --- |
| 原生 PostgreSQL 协议 | PostgreSQL |
| 原生 MySQL 协议 | MySQL、GoldenDB |
| 内置 JDBC 驱动 | Oracle、SQL Server、OceanBase、Vastbase |
| 自定义 JDBC | 管理员提供的驱动 |

驱动可用性与查询能力以目标数据库验证为准。SQL Server 驱动随执行器分发，目前未在新增数据源下拉列表中展示。自定义 JDBC 需要受支持的方言和经过验证的只读策略，才能执行查询。

## 源码目录

| 路径 | 内容 |
| --- | --- |
| [`apps/web`](apps/web) | 前端和浏览器测试 |
| [`services/api`](services/api) | API、查询流程、元数据建模与 SQL 编译 |
| [`services/agent`](services/agent) | 智能体运行时和模型集成 |
| [`services/ontology`](services/ontology) | 本体服务 |
| [`services/executor`](services/executor) | 原生数据库适配和 JDBC Worker |
| [`packages/contracts`](packages/contracts) | 公共请求、流程状态和 SQL 计划模型 |
| [`deploy`](deploy) | Compose 配置和数据库迁移 |

## 开发验证

```sh
python -m pip install -r services/api/requirements.txt -r services/executor/requirements.txt pytest
python -m pytest services/api/tests

cd apps/web
npm ci
npm run build
npm run test:e2e
```

浏览器测试默认连接本地控制台，可用 `SEMORA_WEB_URL` 指定运行中的测试实例。

## 联系作者

使用微信扫描下方二维码，即可添加作者。

<img src="docs/images/author-wechat.jpg" alt="作者微信二维码" width="280" />

## 许可证

Semora 项目源码按 [PolyForm Noncommercial License 1.0.0](LICENSE) 提供。你可以在许可范围内学习、本地运行和修改。超出该许可范围的商业使用须另行取得权利人授权。

欢迎提交 PR。请阅读[贡献者许可协议](CLA.md)，并按[贡献指南](CONTRIBUTING.md)在 PR 中确认同意。

此前按 [MIT 许可证](https://github.com/aikernix/semora-community/blob/73e877603ca1eb6cb7cfda5403ccb770ceff4eb4/LICENSE) 发布的版本仍适用原许可。另见[版权声明](NOTICE)、[第三方声明](THIRD_PARTY_NOTICES.md)和[品牌声明](TRADEMARKS.md)。
