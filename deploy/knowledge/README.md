# 知识中心部署说明

Semora 默认包含知识中心。安装脚本会自动配置服务连接，模型只需在工作台中配置一次。

## 全新安装

准备好 Git、Docker、Docker Compose v2 和 Python 3。请在新目录执行以下命令，无需预先复制 `.env`。已有部署请勿重复初始化或直接挂载旧版 PostgreSQL 16 的数据目录。

```sh
git clone https://github.com/aikernix/semora-community.git
cd semora-community
python3 deploy/knowledge/bootstrap.py
docker compose up -d --build
```

初始化程序会检查已有配置和项目卷，生成本地密钥并启动服务。平台和知识中心使用同一个 PostgreSQL 17 实例中的独立数据库。备份时请一并保存 `.env`、数据库和文档卷。

## 使用知识中心

1. 打开 [Semora 工作台](http://127.0.0.1:5173)，在「模型与设置」中配置模型并保存。模型地址必须能从容器访问。
2. 在「知识中心」点击「新建知识库」，上传业务文档。系统使用已配置的模型自动整理知识页面，无需额外配置向量模型。
3. 在「业务域」中绑定知识库。问数时选择该业务域，Semora 会按需检索相关资料。

使用受信任的内网模型时，可在 `.env` 中通过 `SEMORA_KNOWLEDGE_MODEL_HOST_ALLOWLIST` 指定模型主机，再执行 `docker compose up -d semora-knowledge`。
