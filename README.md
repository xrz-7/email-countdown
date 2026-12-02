# Email Countdown

自托管的邮件倒计时图片服务：用 HTML/CSS 写模板，服务端用无头 Chromium 渲染成 PNG/GIF，邮件里只放一个 `<img>`。

## 为什么这样做

- 邮件客户端不执行 JavaScript，CSS 动画支持也不一致，真正的“活”计时器做不了。
- 服务端每次收到图片请求时按当前时间重新渲染，所以打开邮件那一刻显示的是准确剩余时间。
- 样式完全由模板文件控制，改字体、配色、圆角、背景、Logo 都不用碰 Python。

## 目录

```text
app/
  main.py                 FastAPI 路由（图片、预览、健康检查）
  renderer.py             Playwright 渲染 + 渲染缓存 + GIF 合成
  signing.py              HMAC 签名，防止链接被乱改
  params.py               参数校验
  timeutil.py             截止时间解析与倒计时计算
  templates/              你可以随意改的 HTML/CSS 模板
    bfcm.html             黑底白字，适合大促主视觉
    minimal.html          浅色/透明，适合正文内嵌
  ui/preview.html         可视化预览页
  static/fonts/           自带 Inter 字体（SIL OFL）
tools/make_url.py         命令行生成签名链接
tests/test_core.py        签名、时间、参数校验测试
```

## 快速开始（Docker）

```bash
cp .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(48))"   # 填进 TIMER_SECRET
docker compose up -d --build
```

打开 `http://服务器IP:8000/preview?key=你的PREVIEW_KEY` 就能调样式、生成链接。

正式环境把 `PUBLIC_BASE_URL` 改成你的图片域名（例如 `https://img.maxmake.com`），前面挂 Nginx 或 Caddy 做 HTTPS。

## 不用 Docker（Alibaba Cloud Linux 3）

如果服务器已经跑着 WordPress/MySQL，Docker 镜像会多占 2–3 GB。原生部署大约只占 500–700 MB（Python 依赖 + 系统 Chromium），更适合 40 GB 盘的小机器。

```bash
# 把整个 email-countdown 目录传到服务器，例如 /root/email-countdown
cd /root/email-countdown
sudo bash deploy/install-alinux3.sh
```

脚本会：

- 检测 Python 3.9+（没有就尝试 `dnf install python3.11`）
- 安装 Chromium（失败则装 Google Chrome）
- 建 `/opt/email-countdown`、虚拟环境、`countdown` 系统用户
- 生成 `/etc/email-countdown.env`（含随机 `TIMER_SECRET` 和 `PREVIEW_KEY`）
- 装好 `email-countdown.service` 并启动，只监听 `127.0.0.1:8010`

常用命令：

```bash
systemctl status email-countdown
journalctl -u email-countdown -f
systemctl restart email-countdown
```

预览页地址在脚本最后会打印出来。公网发布用 `deploy/nginx-img.conf` 做反代；宝塔面板可以直接“添加站点 → 反向代理 → http://127.0.0.1:8010”。

`systemd` 单元里已经限制为单 worker（`--workers 1`），因为每个 worker 都会启动一套 Chromium。需要更高并发时起多个容器/实例，而不是加 worker。

## 本地开发

```bash
python -m venv .venv
. .venv/bin/activate           # Windows: .venv\Scripts\activate
pip install -r requirements.txt
playwright install chromium
cp .env.example .env
uvicorn app.main:app --reload --port 8000
```

跑测试：

```bash
python -m unittest discover -s tests -v
```

## 生成链接

### 预览页

`/preview` 里填截止时间、模板、颜色、尺寸，点“生成预览”，右侧会给出图片和可直接粘贴的 HTML。

### 命令行

```bash
python tools/make_url.py \
  --end "2026-12-01T15:00:00+08:00" \
  --tpl bfcm \
  --title "ENDS IN" \
  --bg "#000000" --fg "#ffffff" --accent "#ffffff" \
  --width 600 --height 220 \
  --html
```

输出一条签名 URL 和一段 `<a><img ...></a>`。

## 放进 Klaviyo

1. 邮件编辑器里拖一个 **HTML block**（不要用 Image block）。
2. 粘贴预览页给的整段 `<a><img ...></a>`。
3. 发测试到 Gmail / Outlook / Apple Mail 各看一遍。

注意：**不要把图片下载后再上传到 Klaviyo 图片库**，那会变成静态图。必须保留服务端 URL。

## 模板变量

模板是 Jinja2 文件，放在 `app/templates/*.html`，保存后下一次请求立即生效（无需重启）。

| 变量 | 说明 |
| --- | --- |
| `{{ dd }} {{ hh }} {{ mm }} {{ ss }}` | 补零的天/时/分/秒 |
| `{{ days }} {{ hours }} {{ minutes }} {{ seconds }}` | 数字形式 |
| `{{ total_hours }}` | 总小时数（补零） |
| `{{ ended }}` | 是否已截止 |
| `{{ end_local }}` | 截止时间文本，含时区，例如 `Dec 1, 2026 3:00 PM (UTC+08:00)` |
| `{{ end_iso }}` / `{{ now_iso }}` | ISO 时间戳 |
| `{{ title }} {{ sub }} {{ foot }}` | URL 传入的文案 |
| `{{ bg }} {{ fg }} {{ accent }}` | URL 传入的 `#RRGGBB` 颜色，可能为 `None` |
| `{{ logo }}` | 白名单内的 Logo URL，可能为 `None` |
| `{{ width }} {{ height }} {{ lang }} {{ transparent }}` | 画布信息 |
| `{{ font_face('inter-latin-900-normal.woff2', 'TimerSans', 900)|safe }}` | 内嵌字体 CSS |
| `{{ asset('img/foo.png') }}` | 把 `app/static` 下的文件转成 data URI |

URL 参数：

| 参数 | 说明 |
| --- | --- |
| `e` | 必填，ISO-8601 且必须带时区，如 `2026-12-01T15:00:00+08:00` |
| `tpl` | 模板名，默认 `bfcm` |
| `w` / `h` | 画布尺寸，默认 600×220，上限由环境变量控制 |
| `tr=1` | 透明背景（PNG） |
| `bg` / `fg` / `accent` | `#RRGGBB` |
| `title` / `sub` / `foot` | 文案，最长 120 字符 |
| `logo` | HTTPS 图片，必须在 `ALLOWED_IMAGE_HOSTS` 白名单 |
| `frames` / `step` | GIF 帧数与每帧秒数 |
| `cb` / `u` | 不参与签名，仅用于破缓存 |

输出固定按 2 倍像素渲染（DPR=2），所以 `w=600` 实际生成 1200px 宽的图，邮件里 `width="600"` 显示更清晰。

## 改样式

复制一份 `bfcm.html` 改成 `my-sale.html`，直接改里面的 CSS 即可。建议：

- 字体：把 `.woff2` 丢进 `app/static/fonts/`，用 `font_face(...)` 引入。
- 尺寸：尽量用 `calc(var(--h) * 0.3)` 这种相对写法，模板就能适配不同 `w/h`。
- 预览：改完刷新 `/preview`，把模板切到新文件看效果。
- 已截止状态：模板里用 `{% if ended %}` 显示 “ENDED”，避免出现负数。

## 缓存与真实度（重要）

- 服务端有 20 秒渲染缓存（`CACHE_SECONDS`），群发时同一张图不会被打爆；显示精度到分钟足够。
- 想再省带宽，把 `EDGE_CACHE_SECONDS=30`，图片会返回 `Cache-Control: public, max-age=30`，Cloudflare/Nginx 可以在这 30 秒内只回源一次。
- 客户端会缓存图片：Gmail 走图片代理，用户再次打开可能还是第一次加载的画面；Outlook 桌面版默认拦截图片，点“显示图片”时才请求，反而最准。
- Apple Mail 的隐私保护会在投递时预加载，倒计时可能提前冻住。模板里始终保留 `end_local` 文案兜底。
- 想按收件人破缓存，在 URL 末尾加 `&u=收件人唯一值`（不参与签名）。不确定 Klaviyo 变量语法时，至少每个 campaign 用一个固定的 `&cb=camp123`。

## 5 Mbps 带宽怎么办

一张 600×220（2 倍图）PNG 大约 30–40 KB。5 Mbps ≈ 625 KB/s，理论 15–20 张/秒，正常开信速度够用；怕的是群发后的集中打开。

- 同一封 campaign 只用**一条**图片 URL，不要按收件人拼 `u=`，这样 CDN 才能复用。
- `EDGE_CACHE_SECONDS=30` 配合 Cloudflare 的图片缓存，能把回源压到每 30 秒一次。
- 实在吃紧就把 `w/h` 降到 480×176，或者只在主视觉放一次倒计时，正文用文字写截止时间。

### 到底能顶多少人

真实请求量 ≈ 打开数 × 没被客户端缓存的概率。Gmail 会走图片代理缓存，Apple Mail 会在投递时预取一次，所以**不是每次打开都打到你**。真正的高峰是发送后的 Apple 预取，而不是之后几天的零散打开。

以 5 万封、40% 是 Apple Mail 为例：

- 预取：约 2 万次请求集中在 5–10 分钟，≈ 33 次/秒，36 KB/张 ≈ 1.2 MB/s ≈ **9.6 Mbps**，单机 5 Mbps 会顶不住。
- 开 CDN 缓存 30 秒后：同一张图每个边缘节点每 30 秒只回源 1 次，源站总共几十次请求，带宽压力基本消失。
- 渲染：服务端 `CACHE_SECONDS=20` 让同一张图 20 秒只渲染一次；单次渲染约 0.3–0.8 秒，4 vCPU 完全够。
- 内存：Chromium 常驻约 200 MB，4 并发峰值约 0.8–1 GB，8 GB 机器很宽裕。

所以要点只有三个：同一封邮件用**同一条 URL**、开 `EDGE_CACHE_SECONDS=30`、前面挂 Cloudflare（免费版就够）。按收件人拼 `u=` 会让缓存命中率掉到接近 0，等于自己放弃 CDN。

## GIF 模式

`kind=gif` 会渲染多帧并合成 GIF：每帧差 `step` 秒，播完循环回第一帧。适合秒级“跳动感”，不适合长时间准确倒计时；文件也更大。大促主视觉建议用 PNG。

## 安全

- `TIMER_SECRET` 必须保密；泄露后别人可以伪造任意截止时间。
- `/preview` 用 `PREVIEW_KEY` 保护，公网部署务必设置，最好再用 Nginx 限制来源 IP。
- `logo` 只允许白名单域名，避免 SSRF。
- 服务只读模板和字体，不写磁盘；容器建议以非 root 运行并限制出站网络。
- 公网建议在 Nginx/Cloudflare 层加限流，例如 `limit_req zone=countdown burst=20 nodelay;`。

## Nginx 示例

```nginx
server {
    listen 443 ssl http2;
    server_name img.maxmake.com;

    location /t/ {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        add_header Cache-Control "no-store" always;
    }

    location /preview {
        allow 203.0.113.10;   # 换成你的办公 IP
        deny all;
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
    }

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
    }
}
```

如果前面用 Cloudflare，给 `/t/*` 建一条 **Bypass cache** 规则，否则 CDN 会把倒计时图片缓存住。

## 扩容

单个容器只跑 1 个 uvicorn worker（浏览器实例在进程内）。流量大时横向起多个容器，前面用 Nginx 轮询即可；不要把 `--workers` 调大，否则每个 worker 都会启动一套 Chromium。

## 常见问题

**图片 404**：签名不匹配。参数被改过，或 `TIMER_SECRET` 换过；用预览页/CLI 重新生成。

**图片是空白**：模板 CSS 尺寸写死超出画布，或字体文件路径不对。先用 `/preview` 对比 `minimal` 模板排查。

**时间差 8 小时**：`e` 没带时区，或写成了本地时间却没加 `+08:00`。

**Klaviyo 里不刷新**：正常，邮件客户端缓存。换 `&u=` / `&cb=` 或重新群发。
