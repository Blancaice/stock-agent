# 在阿里云 + 宝塔面板上部署

先回答：**能用**。

但「宝塔 Linux」不是一种操作系统，它只是装在 Alibaba Cloud Linux / CentOS / Ubuntu 上的服务器管理面板。真正决定能不能跑的是：

- Python 3.12
- Node 20/22（只用于构建前端）
- Redis 7
- MySQL 8
- Nginx
- 服务器至少 2G 内存（MySQL 建议 4G）

宝塔一般都能装这些。**但不建议直接套用 `docker-compose.prod.yml`**：那套编排里的 Caddy 要占 80/443，而宝塔自己的 Nginx 通常已经占了，两个会冲突。

下面这条路线更适合宝塔：**宝塔 Nginx + 原生 Python/Node + 宝塔 Redis**。

---

## 目标架构

```text
公网 80/443
   │
宝塔 Nginx（SSL、静态文件、/api 反向代理、/chat 限流）
   ├── /            -> frontend-web/dist
   └── /api/        -> 127.0.0.1:8003（uvicorn，2 workers）
                         ├── Redis 127.0.0.1:6379
                         └── MySQL 127.0.0.1:3306 / aresearch
```

只有 Nginx 对外。uvicorn 绑定 `127.0.0.1`，Redis、MySQL 都不进公网。

---

## 一、宝塔软件商店装什么

在宝塔「软件商店」安装：

| 软件 | 版本 | 用途 |
|---|---|---|
| Nginx | 1.24+ | 静态站 + 反向代理 |
| Redis | 7.x | 缓存 + 分布式锁 |
| MySQL | 8.x | 用户/自选等业务数据 |
| Node.js 版本管理器 | Node 20 或 22 | 构建前端 |
| Python 项目管理器 | Python 3.12 | 运行 FastAPI |

如果 Python 项目管理器只有 3.8/3.10，先确认能不能装 3.12；不行就用 `uv` 或 pyenv 装 3.12。这个项目的 `langgraph>=1.0` 不适合老 Python。

装完确认：

```bash
python3.12 --version
node -v
redis-cli ping
nginx -v
```

---

## 二、上传代码

建议放：

```text
/www/wwwroot/aresearch
```

用宝塔「文件」上传，或 SSH `git clone`。

目录里应该有：

```text
src/
frontend-web/
requirements.txt
.env.example
```

不要上传本地的 `venv/`、`node_modules/`、`.env`、`data/app.db`（旧 SQLite 数据用迁移脚本处理）。

---

## 三、配置后端

### 3.1 创建 MySQL 数据库

宝塔 → 软件商店 → MySQL 8 → 设置：

- 设置 root 密码；
- 确认只监听 `127.0.0.1`；
- 不要开放 3306 到公网。

然后在宝塔「数据库」添加数据库：

```text
数据库名：aresearch
用户名：aresearch
密码：强密码
字符集：utf8mb4
```

也可以用 SQL：

```sql
CREATE DATABASE aresearch CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER 'aresearch'@'localhost' IDENTIFIED BY '你的密码';
GRANT ALL PRIVILEGES ON aresearch.* TO 'aresearch'@'localhost';
FLUSH PRIVILEGES;
```

验证：

```bash
mysql -u aresearch -p -h 127.0.0.1 aresearch -e "SELECT 1;"
```

### 3.2 安装 Python 依赖

```bash
cd /www/wwwroot/aresearch
python3.12 -m venv venv
venv/bin/pip install -r requirements.txt

cp .env.example .env
nano .env
```

`.env` 至少：

```env
HITHINK_FINANCE_API_KEY=...
OPENAI_API_KEY=...
OPENAI_BASE_URL=...
OPENAI_MODEL=...

REDIS_URL=redis://:你的Redis密码@127.0.0.1:6379/0
CACHE_ENABLED=true
CACHE_KEY_PREFIX=aresearch:v1
CACHE_LOCK_TTL=30
CACHE_LOCK_WAIT_SECONDS=20
CACHE_LOCK_POLL_SECONDS=0.2

# MySQL：先在宝塔创建 database 和用户，字符集选 utf8mb4
DATABASE_URL=mysql+pymysql://aresearch:你的MySQL密码@127.0.0.1:3306/aresearch?charset=utf8mb4
```

设置 `.env` 权限：

```bash
chmod 600 /www/wwwroot/aresearch/.env
chown www:www /www/wwwroot/aresearch/.env
```

先手动启动验证：

```bash
cd /www/wwwroot/aresearch
venv/bin/python -m uvicorn src.fund_agent.api:app --host 127.0.0.1 --port 8003
```

另开终端：

```bash
curl http://127.0.0.1:8003/health
curl http://127.0.0.1:8003/data-sources/status
```

状态里应该看到：

```text
cache.mode = redis
database.backend = mysql
```

如果之前有 SQLite 自选数据，可以迁移一次：

```bash
DATABASE_URL='mysql+pymysql://aresearch:密码@127.0.0.1:3306/aresearch?charset=utf8mb4' \
  venv/bin/python scripts/migrate_sqlite_to_mysql.py --sqlite data/app.db
```

### 用 systemd 常驻

创建 `/etc/systemd/system/aresearch-api.service`：

```ini
[Unit]
Description=A-Research FastAPI
After=network.target redis.service

[Service]
Type=simple
User=www
Group=www
WorkingDirectory=/www/wwwroot/aresearch
EnvironmentFile=/www/wwwroot/aresearch/.env
ExecStart=/www/wwwroot/aresearch/venv/bin/python -m uvicorn src.fund_agent.api:app --host 127.0.0.1 --port 8003 --workers 2 --proxy-headers
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```

启动：

```bash
systemctl daemon-reload
systemctl enable --now aresearch-api
systemctl status aresearch-api
journalctl -u aresearch-api -f
```

> 宝塔也有「Supervisor 管理器」，效果类似；systemd 更直接，重启机器也会自动拉起。

---

## 四、构建前端

```bash
cd /www/wwwroot/aresearch/frontend-web
npm ci
npm run build
```

产物在：

```text
/www/wwwroot/aresearch/frontend-web/dist
```

---

## 五、宝塔建站

宝塔面板 → 网站 → 添加站点：

- 域名：`research.example.com`（没有域名就填服务器 IP 或先用默认站点）
- 根目录：`/www/wwwroot/aresearch/frontend-web/dist`
- PHP：纯静态
- 数据库：不创建

然后在「设置 → 配置文件」里，把下面这段加到 `server { ... }` 中：

```nginx
client_max_body_size 2m;

location ^~ /api/ {
    proxy_pass http://127.0.0.1:8003/;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_read_timeout 180s;
}

location / {
    try_files $uri $uri/ /index.html;
}
```

如果要给 `/chat` 限流，在 `server` 外（vhost 文件顶部）加：

```nginx
limit_req_zone $binary_remote_addr zone=chat_limit:10m rate=6r/m;
```

在 `server` 内加：

```nginx
location = /api/chat {
    limit_req zone=chat_limit burst=3 nodelay;
    limit_req_status 429;

    proxy_pass http://127.0.0.1:8003/chat;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_read_timeout 180s;
}
```

保存后：

```bash
nginx -t
systemctl reload nginx
```

浏览器打开域名，检查：

- 首页有指数和涨跌家数
- `/api/health` 返回 `{"status":"ok"}`
- 用 `curl http://127.0.0.1:8003/data-sources/status` 确认 Redis 已连接（数据状态页已从产品前端移除，状态接口保留给运维）

---

## 六、Redis 设置

宝塔 → 软件商店 → Redis → 设置：

1. 设置 `requirepass` 密码；
2. 绑定地址保持 `127.0.0.1`；
3. 不要开放 6379 到公网；
4. 把密码写进 `.env` 的 `REDIS_URL`。

验证：

```bash
redis-cli -a '你的密码' ping
redis-cli -a '你的密码' --scan --pattern 'aresearch:v1:*'
```

---

## 七、SSL 和域名

宝塔站点 → SSL：

- Let's Encrypt，申请证书；
- 开启「强制 HTTPS」。

国内服务器绑定域名需要 **ICP 备案**，否则 80/443 可能被拦截。没有域名可以先用 IP + HTTP 测试。

如果前面再套 Cloudflare：

- Cloudflare SSL 模式选 **Full (strict)**；
- 宝塔也要有有效证书；
- 不建议 Flexible，容易出现重定向循环。

---

## 八、安全设置

- 宝塔面板端口不要用默认 8888，改端口并限制 IP；
- 宝塔面板开启二次验证；
- 阿里云安全组只放 22/80/443；
- 8003、6379 只绑定 `127.0.0.1`；
- `.env` 权限 600，属主 `www`；
- 不用 PHP、不用其他数据库就不要装，减少攻击面；
- 定期 `apt update && apt upgrade` 或宝塔「系统加固」。

---

## 九、更新流程

```bash
cd /www/wwwroot/aresearch
git pull

venv/bin/pip install -r requirements.txt

cd frontend-web
npm ci
npm run build
cd ..

systemctl restart aresearch-api
systemctl reload nginx
```

### 备份 MySQL

```bash
mkdir -p /www/backup
mysqldump -u aresearch -p --single-transaction --routines aresearch \
  | gzip > "/www/backup/aresearch-$(date +%F).sql.gz"
```

恢复：

```bash
gunzip -c /www/backup/aresearch-2026-11-24.sql.gz | mysql -u aresearch -p aresearch
```

---

## 十、常见问题

**502 Bad Gateway**

```bash
systemctl status aresearch-api
journalctl -u aresearch-api -n 100
curl http://127.0.0.1:8003/health
```

**前端刷新 404**

Nginx 少了 SPA 回退：

```nginx
location / {
    try_files $uri $uri/ /index.html;
}
```

**`/api` 请求 404**

`proxy_pass` 必须带尾斜杠：

```nginx
proxy_pass http://127.0.0.1:8003/;
```

这样 `/api/health` 才会变成 `/health`。

**Redis 连接失败**

检查 `.env` 密码、`bind 127.0.0.1`、Redis 是否启动：

```bash
systemctl status redis
redis-cli -a '密码' ping
```

**Python 版本不对**

```bash
python3.12 --version
venv/bin/python --version
```

两者都必须是 3.12；不是的话重建 venv。

---

## 和 Docker 方案怎么选

| | 宝塔原生 | Docker + Caddy |
|---|---|---|
| 适合 | 已经有宝塔、想用面板管理 | 想要环境一致、可复制 |
| 80/443 | 宝塔 Nginx | Caddy |
| 上手 | 简单，但要配 Nginx/systemd | 一条 compose，但要装 Docker |
| 冲突 | 不要同时开 Caddy | 不要同时开宝塔 Nginx |

**已经有宝塔：走本文原生方案。**
**空服务器、想一条命令起：走 `docker-compose.prod.yml`。**
