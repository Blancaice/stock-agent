# 用 Cloudflare 暴露本机服务

先纠正一个常见误解：**Cloudflare 不是一台可以跑 FastAPI + Redis + SQLite 的服务器**。

Cloudflare 能提供的是：

- **Cloudflare Tunnel**：把本机/内网的服务安全地映射到公网域名，不需要公网 IP、不用开路由器端口；
- **Cloudflare Access**：给这个域名加登录保护；
- **Pages**：只托管静态前端；
- **Workers / D1 / KV**：无服务器运行时，但这套 Python + LangGraph + Redis + SQLite 不能原样搬过去。

所以“直接用 Cloudflare”最现实的方式是：

```text
浏览器 -> Cloudflare 边缘 -> Tunnel -> 本机 5173 或本机 Docker 的 80
```

也就是：**应用仍然跑在你这台电脑上**，Cloudflare 只负责公网入口、HTTPS 和访问控制。电脑关机/休眠，网站就打不开。

---

## 方案选择

| 方案 | 需要域名 | 需要电脑常开 | 适合 |
|---|---|---|---|
| Quick Tunnel（临时域名） | 否 | 是 | 5 分钟演示 |
| Named Tunnel + 自己的域名 | 是 | 是 | 长期个人使用、可加登录 |
| Pages + 另一台后端 | 是 | 后端要常开 | 前端静态托管 |
| Workers 全量重写 | 是 | 否 | 需要重写，不建议 |

---

## 方案 A：Quick Tunnel（最快，5 分钟）

适合先看看公网效果，不需要域名。

### 1. 启动本地服务

后端：

```powershell
cd D:\codeproject\fund-agent
.\venv\Scripts\activate
python -m uvicorn src.fund_agent.api:app --port 8003
```

前端：

```powershell
cd D:\codeproject\fund-agent\frontend-web
npm run dev
```

### 2. 安装 cloudflared

Windows：

```powershell
winget install --id Cloudflare.cloudflared
```

或从 Cloudflare 官网下载 `cloudflared-windows-amd64.exe`。

### 3. 启动临时隧道

```powershell
cloudflared tunnel --url http://localhost:5173
```

终端会输出一个：

```text
https://random-words-1234.trycloudflare.com
```

这就是公网地址，HTTPS 自动可用。

### 4. 注意

- 这个地址是**临时**的，进程关掉就失效；
- 不要长期用 Quick Tunnel 暴露带 API Key 的 `/chat`，没有访问控制，别人可以消耗你的 LLM 额度；
- 只适合自己验证，不适合发给别人长期使用。

---

## 方案 B：Named Tunnel + 自己的域名（推荐）

需要：

- 一个域名；
- 域名已经接入 Cloudflare（NS 指向 Cloudflare）；
- 电脑保持开机。

### 1. 登录并创建隧道

```powershell
cloudflared tunnel login
cloudflared tunnel create a-research
```

记下输出的 Tunnel UUID，例如：

```text
Created tunnel a-research with id 6f1c2d3e-...
```

凭证文件通常在：

```text
C:\Users\<你>\.cloudflared\<UUID>.json
```

### 2. 写配置

创建 `C:\Users\<你>\.cloudflared\config.yml`：

```yaml
tunnel: <TUNNEL_UUID>
credentials-file: C:\Users\<你>\.cloudflared\<TUNNEL_UUID>.json

ingress:
  - hostname: research.example.com
    service: http://localhost:5173
  - service: http_status:404
```

说明：

- `hostname` 换成你自己的域名；
- `service` 指向本机前端端口；
- 最后一条 `http_status:404` 是兜底，必须有。

如果前端用 Docker 生产编排（Caddy 在本机 80 端口）：

```yaml
    service: http://localhost:80
```

### 3. 绑定 DNS

```powershell
cloudflared tunnel route dns a-research research.example.com
```

这会在 Cloudflare 里自动创建一条 CNAME，指向隧道。

### 4. 启动

```powershell
cloudflared tunnel run a-research
```

浏览器打开：

```text
https://research.example.com
```

### 5. 安装成 Windows 服务（可选）

让隧道开机自启：

```powershell
cloudflared service install
```

如果不确定服务账户读取配置的路径，先用“任务计划程序”在登录时运行：

```text
cloudflared tunnel run a-research
```

也完全够用。

---

## 方案 C：Docker 里跑 cloudflared（推荐给 Docker 用户）

如果本机已经用生产编排：

```powershell
docker compose -f docker-compose.prod.yml up -d --build
```

仓库里有一个可选覆盖文件 `docker-compose.tunnel.yml`：

```yaml
services:
  cloudflared:
    image: cloudflare/cloudflared:latest
    command: tunnel --no-autoupdate run --token ${CLOUDFLARE_TUNNEL_TOKEN}
    restart: unless-stopped
    networks: [internal]
```

`.env` 增加：

```env
CLOUDFLARE_TUNNEL_TOKEN=...
```

启动：

```powershell
docker compose -f docker-compose.prod.yml -f docker-compose.tunnel.yml up -d
```

Tunnel Token 在 Cloudflare Zero Trust → Networks → Tunnels → 你的隧道 → Configure 里获取。

然后在 Zero Trust 的隧道配置里添加 Public Hostname：

```text
Subdomain: research
Domain: example.com
Service: http://web:80
```

`web` 是 Compose 内部的服务名，cloudflared 和它在同一个网络里，所以直接写 `http://web:80` 即可。

---

## 一定要加 Cloudflare Access

如果域名公开，任何人打开都能调用 `/chat`，会消耗你的 LLM 额度。

步骤：

1. Cloudflare Dashboard → Zero Trust；
2. Access → Applications → Add an application → Self-hosted；
3. 域名填 `research.example.com`；
4. 新建策略：Allow，条件用 Emails，填你自己的邮箱；
5. 保存。

之后访问域名会先要求邮箱验证码登录。免费版 Access 对个人足够。

---

## 用 Cloudflare 仍然绕不开的限制

1. **电脑必须开机**
   Tunnel 只是入口，不提供算力。电脑睡眠、断网，网站就 502。

2. **Cloudflare 免费版有 100 秒源站超时**
   `/chat` 的 Agent 调用可能超过 100 秒，会看到 524。当前前端超时是 180 秒，但 Cloudflare 边缘先断。
   解决方向：把单次回答控制在 100 秒内、改成流式输出，或使用支持更长超时的方案。

3. **国内访问不一定快**
   Cloudflare 免费节点主要在境外；国内用户可能慢。国内正式产品仍建议国内服务器 + 备案。

4. **Cloudflare 不能替代服务器**
   它没有给你一台常驻 Linux 机器。要 24 小时稳定在线，还是需要一台 VPS、迷你主机或常开的电脑。

5. **API Key 仍在本机**
   `.env` 里的 Fuyao / OpenAI Key 不会上传到 Cloudflare，但本机被入侵仍然会泄露；做好系统更新和访问控制。

---

## 推荐路径

- **只想马上给别人看**：Quick Tunnel，5 分钟。
- **想长期个人用**：Named Tunnel + 自己的域名 + Cloudflare Access。
- **想 24 小时稳定、国内访问快**：还是买一台 2C2G 的国内轻量服务器，Cloudflare 只做 DNS/CDN/防护。

Cloudflare Tunnel 的价值是“不用公网 IP、不用开端口、自动 HTTPS、可加登录”，不是“不用服务器”。
