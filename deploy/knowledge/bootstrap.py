"""Initialize a new local knowledge deployment. Never replace an existing .env."""
import argparse
import json
import os
from pathlib import Path
import secrets
import subprocess
import time

ROOT = Path(__file__).resolve().parents[2]
ENV = ROOT / ".env"


def docker(*args, stdin=None):
    return subprocess.run(
        ["docker", *args], cwd=ROOT, check=True, text=True,
        input=stdin, stdout=subprocess.PIPE,
    ).stdout.strip()


def compose(*args):
    return docker("compose", *args)


def provision(container, credentials):
    def post(path, body, token=None):
        # Both the admin password and the temporary bearer token stay off argv.
        payload = json.dumps({"url": "http://127.0.0.1:8080/api/v1" + path,
                              "body": body, "token": token})
        return json.loads(docker("exec", "-i", container, "python3", "-c", """
import json, sys, urllib.request
args = json.load(sys.stdin)
headers = {'Content-Type': 'application/json'}
if args['token']:
    headers['Authorization'] = 'Bearer ' + args['token']
request = urllib.request.Request(args['url'], json.dumps(args['body']).encode(), headers)
with urllib.request.urlopen(request, timeout=30) as response:
    print(response.read().decode())
""", stdin=payload))

    post("/auth/register", {"username": "semora-admin", **credentials})
    session = post("/auth/login", credentials)
    tenant = session.get("active_tenant") or session["tenant"]
    issued = post(f"/tenants/{int(tenant['id'])}/api-keys", {
        "name": "Semora Integration", "role": "contributor", "full_access": True,
    }, session["token"])["data"]
    return issued.get("token") or issued["api_key"]


def main():
    parser = argparse.ArgumentParser()
    args = parser.parse_args()
    if ENV.exists() or os.getenv("COMPOSE_FILE"):
        raise SystemExit("检测到已有配置。本命令仅用于全新安装，请保留原配置并按迁移说明操作。")
    project = os.getenv("COMPOSE_PROJECT_NAME", "semora")
    if docker("volume", "ls", "-q", "--filter", f"label=com.docker.compose.project={project}"):
        raise SystemExit("检测到已有数据卷，请先核实原部署和备份。")
    email = "admin@semora.local"
    settings = {
        "COMPOSE_FILE": os.pathsep.join(("docker-compose.yml", "deploy/compose.knowledge.yml")),
        "COMPOSE_PROJECT_NAME": project,
        "INTERNAL_TOKEN": secrets.token_hex(32),
        "SEMORA_PG_ADMIN_PASSWORD": secrets.token_hex(24),
        "SEMORA_KNOWLEDGE_SETUP_EMAIL": email,
        **{"SEMORA_KNOWLEDGE_" + key: secrets.token_hex(16) for key in
           ("DB_PASSWORD", "AES_KEY", "JWT_SECRET", "REDIS_PASSWORD")},
    }
    settings["SEMORA_KNOWLEDGE_SETUP_PASSWORD"] = secrets.token_hex(15) + "A1"
    with os.fdopen(os.open(ENV, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as out:
        for key, value in settings.items():
            print(f"{key}={value}", file=out)

    compose("build", "semora-knowledge")
    compose("up", "-d", "--wait", "postgres", "semora-knowledge-redis", "semora-knowledge-docreader")
    # Only the short-lived engine on the internal network accepts registration.
    container = compose("run", "--rm", "-d", "--no-deps", "-e", "DISABLE_REGISTRATION=false",
                        "semora-knowledge")
    try:
        for _ in range(90):
            if docker("inspect", "-f", "{{.State.Health.Status}}", container) == "healthy":
                break
            time.sleep(1)
        else:
            raise SystemExit("知识服务初始化超时，请检查容器日志。")
        key = provision(container, {"email": email, "password": settings["SEMORA_KNOWLEDGE_SETUP_PASSWORD"]})
        with ENV.open("a") as out:
            print(f"SEMORA_WEKNORA_API_KEY='{key}'", file=out)
    finally:
        docker("stop", container)
    compose("up", "-d", "--wait", "semora-knowledge")
    print("知识服务已初始化。请保管好 .env，并执行 docker compose up -d --build 启动其余服务。")


if __name__ == "__main__":
    main()
