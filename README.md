# Semora

**用自然语言查企业数据。AI 读懂码表、构建表间和跨库关联，生成并核对 SQL。支持自托管。**

[快速启动](#快速启动) · [界面演示](docs/DEMO.md) · [AI 自动化](#ai-自动化) · [产品对比](#产品对比) · [查询准确率](#查询准确率) · [系统架构](#系统架构) · [查询流程](#自然语言查询) · [联系作者](#联系作者)

业务人员只需描述想看的结果。Semora 根据业务域中的表、码表和知识库确定统计口径，找出相关数据，执行只读查询。每个结果都能回看用到的资料、SQL 和参数。

> 2026 年 10 月，每个销售渠道已完成的订单有多少笔，实付金额合计是多少？按金额从高到低排列。

[![Semora 查询工作台，按渠道展示订单笔数、实付金额和统计口径](docs/images/workbench-demo.png)](docs/DEMO.md)

## AI 自动化

> 2026 年 10 月，哪些松风会员买过家居类商品？只算已完成的订单，按实付金额从高到低排。

在[这个示例](docs/DEMO.md#数据字典与关联分析)中，问题涉及 **3 张表、2 条关联、2 个业务编码**。提问时无需知道表名、写 JOIN，或把「松风会员」翻译成数据库里的 `X7`。

| 环节 | Semora 自动完成的工作 |
| :--- | :--- |
| **读懂现有码表** | AI 按工作表上下文识别编码和释义。Excel 无需套模板或统一表头，未写表名、字段名的独立码表也能提取明确的映射，并保留原文和位置。 |
| **构建表间关联** | AI 结合表的用途、字段含义和键约束找出关联。系统用可用的约束和样本核验关联条件与基数，例如从订单分别找到对应的客户和商品。 |
| **构建跨库关联** | 对业务域中选定的两个数据源，AI 比对两侧的表和字段，识别同一实体、引用关系及复合键。通过核验的关联自动生效，后续问数可复用。 |
| **对齐业务口径** | 检索指标定义、统计范围和码值原文，核对字段取值。示例中「松风会员」对应 `X7`，「家居」对应 `C6`。影响结果的歧义会在原任务中澄清。 |
| **生成并执行查询** | AI 生成查询步骤和 SQL，系统逐步校验表归属和依赖。跨源时分别查询各库，按需传递中间结果或用 DuckDB 汇总。 |
| **自动修复 SQL** | 程序识别跨源混表、步骤依赖等错误，交给 AI 定向修复并重新校验。跨源专项修复与普通修复共用 **3 次**上限。 |

[查看完整演示，了解一笔订单如何计入成交额 →](docs/DEMO.md)

## 产品对比

以数据团队准备资料、建立关联和核对结果为例。下表按各产品公开文档列出实现方式，各项限制只适用于对应功能。

| 场景 | Semora | 阿里云 Quick BI · 小Q问数 | Datus.ai · Datus Agent 0.4 |
| :--- | :--- | :--- | :--- |
| 业务术语与编码 | [AI 读取多工作表 Excel](services/api/app/dictionary_analysis.py)，支持 `.xls`、`.xlsx`，[单文件上限 12 MiB](services/api/app/excel_reader.py)。 | [问数知识库](https://help.aliyun.com/zh/quick-bi/user-guide/knowledge-base-configuration/)支持业务定义、解释和同义词，批量导入业务逻辑提供参考模板，文件上限 5 MB。 | [知识提取](https://docs.datus.ai/0.4/skills/extract_knowledge/)从已验证的分析中提取码值含义、排除条件等规则，供后续查询复用。 |
| 关联建模 | 从源表自动发现和核验关联，也能[跨数据源识别关联键](services/api/app/cross_source_discovery.py)，查询时按需组合结果。 | [物理模型](https://help.aliyun.com/zh/quick-bi/user-guide/association-consolidation)支持最多 5 层关联节点，跨源表关联需开启 Quick 引擎抽取加速。 | [语义建模](https://docs.datus.ai/0.4/subagent/semantic_modeling/)从元数据或 SQL 生成数据集、关系和指标，支持多列等值关联。 |
| 查询核对 | 执行前复核业务口径和 SQL，自动校验引用范围与跨源依赖，执行后可追溯参数和各步结果。 | [小Q问数](https://help.aliyun.com/zh/quick-bi/user-guide/user-guide-for-smart-q-a/)支持反问澄清，可查看 AI 取数过程、业务逻辑 SQL 和执行 SQL。 | [指标验证](https://docs.datus.ai/0.4/subagent/semantic_modeling/)将指标查询和参考 SQL 的结果逐组比对，报告缺失分组和数值差异。 |

## 查询准确率

我们用合成数据做了一轮内部回归测试，3 道题都需要联合查询两个逻辑数据源。每题重复 5 次，**15 次最终结果全部与参考答案一致（100%）**。其中 5 次无需修复，10 次由系统自动修复一次后通过。

| 业务问题 | 无需修复即正确 | 自动修复后正确 | 最终正确 | 平均耗时 |
| :--- | ---: | ---: | ---: | ---: |
| 参加活动并成交的客户，各网点分别有多少人？ | 2 | 3 | 5/5 | 11.26 秒 |
| 各营销渠道成功触达了多少五星客户？每个渠道内按客户去重。 | 1 | 4 | 5/5 | 13.06 秒 |
| 活动成交客户有哪些理财产品将在 12 月到期？按产品统计人数和余额。 | 2 | 3 | 5/5 | 14.22 秒 |
| **总体** | **5** | **10** | **15/15** | **12.85 秒** |

<details>
<summary>测试环境、判定方法与适用范围</summary>

- **环境**　内部测试版本使用 `deepseek-flash` 和合成数据。同一个 PostgreSQL 数据库中的两个 Schema 通过不同账号接入，作为两个逻辑数据源。每次查询都访问了两个源。
- **问题**　表中为问题摘要。原题指定了客户范围、去重方式和排序规则。三题分别核对 8 个网点、4 个渠道和 3 款产品的统计结果。
- **判定**　将返回的每一行与独立参考查询结果比较。分组、数值和顺序全部一致才算正确。平均耗时包含自动修复时间。

</details>

这组数据反映同一批问题重复执行的表现。样本只有 3 道不同的问题，不能推算其他场景的准确率。Quick BI 和 Datus 未参加本轮测试。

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

测试连接后创建数据源。扫描完成后，进入「关联关系」点击「AI构建关联关系」。系统自动分析并发布通过核验的关系。随后在「业务域」创建「销售分析」，标识填写 `sales_demo`，绑定 **Sales Demo**。

如需联合查询多个库，在同一业务域绑定第二个已建模的数据源，进入「跨源关联」选择两个数据源，点击「AI构建关联关系」。

### 3. 提交问题

在查询工作台选择「销售分析」，新建查询「十月渠道成交额」，提交以下问题。

> 按渠道汇总 2026 年 10 月已完成订单的成交金额（元）和订单数，按成交金额降序排列。

预期结果为 **Online 218.00 元／2 单、Retail 149.00 元／1 单、Partner 75.00 元／1 单**。取消订单和 11 月订单不会计入。页面展示结果，可打开「执行记录」查看 SQL。

### 4. 补充业务资料（可选）

- **字段编码**　进入「数据源 → 数据字典」，导入现有 Excel 码表。AI 会从各个工作表识别类似 `completed=已完成`、`cancelled=已取消` 的映射。可在导入报告中查看异常位置。
- **指标与口径**　启用知识服务后，在「知识中心」上传业务文档、查看知识图谱并测试检索，再进入「业务域」绑定知识库。已有实例可通过[连接配置](deploy/knowledge/README.md#连接已有-weknora)接入。

使用外部模型时，问数和导入可能将问题、字段说明、样本值和文档片段发给模型服务。请确认数据使用范围并按需脱敏。

## 自然语言查询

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
