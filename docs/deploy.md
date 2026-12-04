# 部署到服务器

这份文档把项目从「Windows 本地跑」变成「一台 Linux 服务器上长期运行」。

## 目标架构

```text
公网 80/443
   │
Caddy（自动 HTTPS、安全响应头、压缩）
   │
web（Nginx：React 静态文件 + /api 反向代理 + /chat 限流）
   │
api（FastAPI，2 个 worker，分布式单飞）
   ├── Redis（缓存 + 分布式锁，不暴露公网）
   └── MySQL 8（用户/自选等业务数据，named volume 持久化）
```

只有 **Caddy 的 80/443** 暴露到公网。API 的 8003、Redis 的 6379、MySQL 的 3306 都只在 Docker 内网。

---

## 一、用哪个服务器？

### 推荐配置

| 项目 | 建议 |
|---|---|
| 云厂商 | 阿里云 / 腾讯云 / 华为云的「轻量应用服务器」都行；海外 VPS 也可以 |
| 配置 | **2 核 2G 起步**（建议 2 核 4G，MySQL + 前端构建更从容）；2 核 4G 更稳 |
| 系统 | Ubuntu 22.04 / 24.04 LTS |
| 磁盘 | 40G 起（镜像 + 日志 + 备份） |
| 带宽 | 3–5 Mbps 足够个人研究使用 |
| 域名 | 可选；有域名才能自动 HTTPS |

### 国内还是海外？

- **国内服务器**：访问快，但绑定域名需要 **ICP 备案**；只用 IP + HTTP 可以先跑起来。
- **海外服务器**：不需要备案，但国内访问可能慢；Fuyao 数据源在境内，回源速度也会受影响。
- **不建议 Vercel / Netlify**：这个项目不是纯静态站，需要常驻 FastAPI、Redis、MySQL；它们不适合。
- Railway / Render 可以跑 Docker，但 MySQL 持久化和 Redis 要额外配置，成本与可控性不如一台 VPS。

### 如果没有服务器

买一台 **2 核 2G、Ubuntu 24.04 的轻量应用服务器** 即可。地域选离你近的（例如华东/华北），后面所有步骤都通用。

> 价格会随活动变化，这里不写具体金额，避免过期信息。

---

## 二、准备服务器

### 1. 登录并更新系统

```bash
ssh ubuntu@<服务器公网IP>

sudo apt update && sudo apt upgrade -y
```

### 2. 安装 Docker

官方脚本：

```bash
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER
newgrp docker
docker --version
docker compose version
```

如果国内拉镜像慢，配置镜像加速器（各云厂商控制台都有「容器镜像加速」地址）：

```bash
sudo mkdir -p /etc/docker
sudo tee /etc/docker/daemon.json <<'EOF'
{
  "registry-mirrors": ["https://<你的镜像加速地址>"]
}
EOF
sudo systemctl restart docker
```

### 3. 防火墙

只开放 SSH、HTTP、HTTPS：

```bash
sudo ufw allow OpenSSH
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw enable
sudo ufw status
```

> 不要开放 8003、6379、5173。

---

## 三、把代码放到服务器

### 方式 A：Git（推荐）

```bash
sudo apt install -y git
git clone <你的仓库地址> ~/fund-agent
cd ~/fund-agent
```

私有仓库用部署密钥（Deploy Key），不要把个人私钥传到服务器。

### 方式 B：本地上传

```bash
scp -r D:\codeproject\fund-agent ubuntu@<IP>:~/fund-agent
```

上传前确认 `.env` 没有被一起传上去；服务器上的 `.env` 要单独创建。

---

## 四、配置环境变量

```bash
cd ~/fund-agent
cp .env.example .env
nano .env
```

至少填这些：

```env
# 有域名：research.example.com
# 只有 IP：:80（纯 HTTP）
SITE_ADDRESS=:80

HITHINK_FINANCE_API_KEY=...
OPENAI_API_KEY=...
OPENAI_BASE_URL=https://api.deepseek.com/v1
OPENAI_MODEL=deepseek-chat

REDIS_URL=redis://redis:6379/0
CACHE_ENABLED=true
CACHE_KEY_PREFIX=aresearch:v1
CACHE_LOCK_TTL=30
CACHE_LOCK_WAIT_SECONDS=20
CACHE_LOCK_POLL_SECONDS=0.2

# MySQL（compose 会自动拼 DATABASE_URL；密码请换成强密码）
MYSQL_DATABASE=aresearch
MYSQL_USER=aresearch
MYSQL_PASSWORD=change-me
MYSQL_ROOT_PASSWORD=change-me-root

# 1.6G 内存机器建议 1 个 worker；4G 以上可设 2
API_WORKERS=1
```

注意：

- `.env` 已在 `.gitignore`，不要提交。
- 密钥只放在服务器，不进入前端构建。
- `SITE_ADDRESS` 只影响 Caddy；`REDIS_URL` 在 prod compose 里已被覆盖为 `redis://redis:6379/0`。
- MySQL 密码建议只用 URL 安全字符（字母、数字、`-`、`_`），否则需要先做 URL 编码。

---

## 五、启动

```bash
docker compose -f docker-compose.prod.yml up -d --build
```

第一次会构建前端和后端镜像，几分钟正常。

查看状态：

```bash
docker compose -f docker-compose.prod.yml ps
```

应该看到 `caddy`、`web`、`api`、`redis`、`mysql` 五个服务，`api`、`mysql` 是 healthy。

验证：

```bash
curl http://127.0.0.1/api/health
curl http://127.0.0.1/api/data-sources/status
```

浏览器打开：

```text
http://<服务器公网IP>/
```

### 有域名 + HTTPS

1. 在 DNS 添加 A 记录：`research.example.com -> 服务器 IP`；
2. 修改 `.env`：

```env
SITE_ADDRESS=research.example.com
```

3. 重启 Caddy：

```bash
docker compose -f docker-compose.prod.yml up -d caddy
```

Caddy 会自动申请 Let's Encrypt 证书。前提：

- 域名解析已生效；
- 80/443 可达；
- 国内服务器完成 ICP 备案，否则 80/443 可能被拦截。

---

## 六、常用运维命令

```bash
# 日志
docker compose -f docker-compose.prod.yml logs -f api
docker compose -f docker-compose.prod.yml logs -f caddy

# 重启
docker compose -f docker-compose.prod.yml restart

# 更新代码
git pull
docker compose -f docker-compose.prod.yml up -d --build

# 停止
docker compose -f docker-compose.prod.yml down

# 停止（named volume 不会删，MySQL/Redis 数据保留）
docker compose -f docker-compose.prod.yml down
```

### 备份 MySQL

```bash
mkdir -p backups
docker compose -f docker-compose.prod.yml exec -T mysql sh -c \
  'exec mysqldump -u root -p"$MYSQL_ROOT_PASSWORD" --single-transaction --routines --databases "$MYSQL_DATABASE"' \
  | gzip > "backups/mysql-$(date +%F).sql.gz"
```

恢复：

```bash
gunzip -c backups/mysql-2026-11-24.sql.gz | \
  docker compose -f docker-compose.prod.yml exec -T mysql sh -c \
  'exec mysql -u root -p"$MYSQL_ROOT_PASSWORD"'
```

> 第一次启动时 API 会用 `Base.metadata.create_all` 建表；当前没有 Alembic。
> 上线后如果表结构继续变化，下一步应补 Alembic 迁移，而不是依赖 `create_all`。

### Redis 检查

```bash
docker compose -f docker-compose.prod.yml exec redis redis-cli ping
docker compose -f docker-compose.prod.yml exec redis redis-cli --scan --pattern 'aresearch:v1:*'
```

---

## 七、上线前检查清单

- [ ] `.env` 不在 Git 里，权限 `chmod 600 .env`
- [ ] 只开放 22/80/443，8003/6379 不对外
- [ ] `OPENAI_API_KEY` 可用，`/chat` 有速率限制（Nginx `6r/m`）
- [ ] `SITE_ADDRESS` 正确，HTTPS 能自动续期
- [ ] `docker compose ps` 中 api 为 healthy
- [ ] `/api/data-sources/status` 显示 Redis 已连接
- [ ] 备份过 MySQL
- [ ] 域名已备案（国内服务器）
- [ ] 云厂商安全组与 UFW 一致

---

## 八、常见问题

**502 Bad Gateway**

```bash
docker compose -f docker-compose.prod.yml logs api
```

多半是 API 启动失败：检查 `.env` 里的 Key、依赖安装、内存是否不足。

**Caddy 证书申请失败**

- DNS 是否指向这台机器；
- 80/443 是否被安全组拦截；
- 国内域名是否备案；
- `docker compose logs caddy` 看 ACME 错误。

**构建时 OOM**

2G 内存构建前端可能吃紧。加 swap：

```bash
sudo fallocate -l 2G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
```

**Redis 一直不健康**

```bash
docker compose -f docker-compose.prod.yml logs redis
```

确认 6379 没有被其他进程占用，且没有把端口映射到公网。

---

## 九、我帮你部署需要什么

如果希望我直接给出可执行的部署命令或排查线上问题，需要：

1. 服务器系统与配置（例如 Ubuntu 24.04 / 2C2G）；
2. 是否有域名、是否备案；
3. 当前是空服务器还是已有 Nginx/其他服务占 80；
4. SSH 登录方式（建议用密钥，不要在对话里粘贴私钥或密码）。

拿到这些信息后，可以按你的实际环境把上面的命令具体化。
