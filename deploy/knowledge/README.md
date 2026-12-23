# 知识中心部署说明

知识中心内置于 Semora 工作台。联合安装会自动配置知识服务地址和连接密钥。只需在 Semora 中配置一次模型，即可创建知识库和上传文档。

## 全新安装时一并启动知识服务

需要 Python 3、Docker 和 Docker Compose v2。在新的项目目录中执行以下命令。**不要预先复制 .env 文件，也不要在已有部署中叠加此配置。** 该模式使用独立的 PostgreSQL 17 数据卷，不能直接挂载 PostgreSQL 16 的数据目录。

```sh
python3 deploy/knowledge/bootstrap.py
docker compose up -d --build
```

初始化程序会检查已有配置和项目卷，生成本地密钥，启动带有 pg_search 和 vector 扩展的 PostgreSQL、Redis、文档解析器及知识服务，为 Semora 签发连接密钥。平台和知识服务在同一个 PostgreSQL 实例中使用不同数据库。请妥善保管生成的 `.env`，备份时一并保留数据库、文档卷和密钥。

## 使用知识中心

1. 打开 [Semora 工作台](http://127.0.0.1:5173)，在「模型与设置」中配置模型并保存。模型地址必须能从容器访问。
2. 在「知识中心」点击「新建知识库」，上传业务文档。系统使用已配置的模型自动整理知识页面，无需额外配置向量模型。
3. 在「业务域」中绑定知识库。问数时选择该业务域，Semora 会按需检索相关资料。

使用受信任的内网模型时，可在 `.env` 中通过 `SEMORA_KNOWLEDGE_MODEL_HOST_ALLOWLIST` 指定模型主机，再执行 `docker compose up -d semora-knowledge`。

内置服务使用 [WeKnora](https://github.com/Tencent/WeKnora) 容器，相关组件按[上游许可](../../apps/web/public/WeKnora-LICENSE.txt)分发。
