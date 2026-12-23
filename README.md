# Semora

面向企业的智能问数引擎 · 自然语言查询 · 可自托管

**一句话，跨表、跨库查数据。** Semora 先对齐业务口径，再执行只读查询。业务人员用日常语言提问，就能拿到结果和统计说明。数据团队可以追溯到指标定义、引用资料和实际执行的 SQL。

**问数准确率 93.7%+** <sub>（项目方提供）</sub>

[快速启动](#快速启动) · [核心能力](#核心能力) · [查询流程](#查询流程) · [系统架构](docs/GUIDE.md#系统架构) · [联系作者](docs/GUIDE.md#联系作者)

[![Semora 工作台录屏，演示从自然语言提问到跨库查询结果和执行记录](docs/media/semora.gif)](https://github.com/aikernix/semora-community/raw/refs/heads/main/docs/media/semora.mp4)

[下载演示视频（MP4，35 秒）](https://github.com/aikernix/semora-community/raw/refs/heads/main/docs/media/semora.mp4) · [查看完整图文演示](docs/DEMO.md)

## 核心能力

Semora 将数据库里的表结构、Excel 里的业务编码和知识库里的统计规则整合为可复用的业务语义层。提问时，无需指定库表、解释字段编码或编写 SQL。

| 能力 | 能帮你做什么 |
| :--- | :--- |
| **AI 自动构建关联** | 结合表结构、键约束和字段含义，自动识别同一数据库内及不同数据库之间的表关联，核验关联键和对应关系。核验通过后，后续查询可直接复用。 |
| **直接读懂现有码表** | 直接导入现有 Excel，无需统一模板或表头。AI 能从多个工作表提取编码和释义，即使没有写表名或字段名，也能保留明确的映射和原文出处。 |
| **先对齐业务口径** | 从知识库检索指标定义、计算公式和统计范围。遇到会改变结果的歧义，先向提问人确认，再按确认的口径查询。 |
| **一个问题查多个库** | 自动关联同库中的多张表。数据分布在不同库时，分别查询、传递所需的中间结果，再合并统计。 |
| **只读执行，结果可核对** | 执行前检查表和字段的引用范围。执行后，可在同一条记录中核对原始需求、统计口径、引用资料、SQL 和参数。 |

## 快速启动

### 同时启动 Semora 和知识中心

准备好 Git、Docker、Docker Compose v2 和 Python 3。以下命令用于全新安装。初始化脚本会生成 `.env` 并自动配置知识服务地址和连接密钥，无需提前复制配置文件。

```sh
git clone https://github.com/aikernix/semora-community.git
cd semora-community
python3 deploy/knowledge/bootstrap.py
docker compose up -d --build
```

<details>
<summary>只启动 Semora，不使用知识中心</summary>

如果只需要连接数据库、导入码表和问数，首次安装时可单独执行以下命令。两种方式任选其一。

```sh
git clone https://github.com/aikernix/semora-community.git
cd semora-community
cp .env.example .env
docker compose -f docker-compose.yml -f deploy/compose.mvp.yml up -d --build web
```

</details>

默认配置未启用登录认证，仅适合在隔离环境中体验。

### 开始问数

1. 打开 [Semora 工作台](http://127.0.0.1:5173)，在「模型与设置」填写兼容 OpenAI 接口的服务地址、模型名称和 API Key。
2. 在「数据源」连接数据库，扫描表结构，进入「关联关系」点击「AI构建关联关系」。已有 Excel 码表可在「数据字典」导入。
3. 如需使用业务文档，在「知识中心」点击「新建知识库」并上传文档。知识中心复用 Semora 的模型配置。
4. 在「业务域」绑定数据源和所需的知识库。需要跨库查询时，在「跨源关联」中选择两个数据源，启动 AI 关联分析。
5. 在「查询工作台」选择业务域，用自然语言提问。打开「执行记录」可查看口径、资料和 SQL。

[用内置数据快速体验](docs/GUIDE.md#2-导入并绑定示例数据) · [支持的数据库](docs/GUIDE.md#数据库接入) · [知识中心部署说明](deploy/knowledge/README.md)

## 查询流程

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
    validate -->|需要调整| repair["结合校验结果调整查询方案"]
    explain -->|需要调整| repair
    execute -->|需要调整| repair
    repair --> validate

    classDef user fill:#fff4d2,stroke:#bf8b34,color:#382707
    classDef agent fill:#f2eaff,stroke:#8956bd,color:#342344
    classDef system fill:#e9f2ff,stroke:#5d86ba,color:#163453
    class question,respond user
    class author,review,repair agent
    class context,decision,clarify,gap,validate,explain,execute,result system
```

[使用与开发指南](docs/GUIDE.md) · [参与贡献](CONTRIBUTING.md) · [联系作者](docs/GUIDE.md#联系作者) · [非商业使用许可](LICENSE)
