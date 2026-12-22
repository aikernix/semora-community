# 知识中心部署说明

Semora 的工作台、数据源和数据字典可以独立使用。需要管理知识文档时，选择以下一种方式。

## 连接已有 WeKnora

保留现有 Compose 与 PostgreSQL。在「知识中心 → 连接配置」中填写 Semora API 可以访问的 WeKnora 服务地址和 API Key，测试并保存。也可以在首次部署时设置 `SEMORA_WEKNORA_BASE_URL` 和 `SEMORA_WEKNORA_API_KEY`。手动保存的配置优先于环境变量。更换实例后请重新核对业务域绑定。

外部服务沿用自身的解析、模型和索引配置。Semora 不会将系统模型密钥同步给外部实例。文档管理和 Wiki 接口以 WeKnora v0.9.1 为适配基准。

## 全新安装时一并启动知识服务

需要 Python 3、Docker 和 Docker Compose v2。在新的项目目录中执行以下命令。**不要预先复制 .env 文件，也不要在已有部署中叠加此配置。** 该模式使用独立的 PostgreSQL 17 数据卷，不能直接挂载 PostgreSQL 16 的数据目录。

```sh
python3 deploy/knowledge/bootstrap.py
docker compose up -d --build
```

初始化程序会检查已有配置和项目卷，生成本地密钥，启动带有 pg_search 和 vector 扩展的 PostgreSQL、Redis、文档解析器及知识服务，为 Semora 签发连接密钥。平台和知识服务在同一个 PostgreSQL 实例中使用不同数据库。请妥善保管生成的 `.env`，备份时一并保留数据库、文档卷和密钥。

在「模型与设置」中保存模型。创建文档知识库或上传文档时，内置服务会使用该模型生成 Wiki，不需要额外设置向量模型。模型地址必须能从容器访问。使用受信任的内网模型时，可在 `.env` 中通过 `SEMORA_KNOWLEDGE_MODEL_HOST_ALLOWLIST` 指定模型主机，再执行 `docker compose up -d semora-knowledge`。

内置服务使用 [WeKnora](https://github.com/Tencent/WeKnora) 容器，相关组件按[上游许可](../../apps/web/public/WeKnora-LICENSE.txt)分发。
