# 明言大脑网页版 · 第一次装到服务器上（2026-10-26 起草，2026-11-01 收成一份脚本）

**第 1、2、3、5 步收成了 `web/deploy/first_install.sh`**（开发机 Git Bash 里跑、经 ssh 做、能重复跑）：
`bash web/deploy/first_install.sh 1.9.0`；只装一家 `COMPANIES="jxqc:8660"`；顺带编 DWG 只读通道 `WITH_LIBREDWG=1`。
下面几节是它每一步做的事，出了岔子对着查。

服务器：现有那台阿里云 ECS（Ubuntu 22.04、Python 3.10、nginx 1.18；与账号服务、销售端服务器、插件同一台）。
一家厂一个进程：`brain-web@jxqc`（端口 8660）、`brain-web@mzy`（8661）。之后每次发版用 `web/deploy/publish_web.sh`。
**对外只有一个网址 `https://106.15.230.133/brain/`**（2026-11-08 起，进哪家由账号定）：nginx 按 cookie `brain_company` 挑进程，登录时服务端按账号把会话建在那一家（`web/server/peers.py`）。

**这几步都要用户点头才做**（改服务器、改别家的 nginx、改账号服务都是对外动作）。

## 1. 用户与目录

```bash
useradd --system --home /opt/brain-web --shell /usr/sbin/nologin brain-web
usermod -aG www-data brain-web          # 读 /opt/erpf/private/<公司>/*.yaml（640 root:www-data）
mkdir -p /opt/brain-web/app /opt/brain-web/backup
for sid in jxqc mzy; do
  mkdir -p /opt/brain-web/data/$sid/config /opt/brain-web/data/$sid/web
  chown -R brain-web:brain-web /opt/brain-web/data/$sid
done
```

## 2. Python 环境与系统包

```bash
apt install -y python3.10-venv fonts-wqy-zenhei fonts-noto-cjk
# 中文字体：服务器没有宋体。文泉驿正黑是 TrueType 轮廓，出 PDF 的 reportlab 认得；Noto CJK 是 CFF 轮廓，
# 只给图纸画成 PDF 那条用（bll/fonts.py 按先后找）。fonts-noto-cjk 这台机器上本来就有。
python3.10 -m venv /opt/brain-web/app/.venv
```

DWG 只读通道：**Ubuntu 22.04 的软件源里没有 `libredwg-tools`**（2026-11-01 `apt-cache policy` 查过），自己编。
**2026-12-04 起用 LibreDWG 0.15 稳定版**，装在 `/opt/brain-web/libredwg-0.15`，各家 `config/dwg.yaml` 的 `libredwg_path` 指它的 `bin/dwg2dxf`
（用户：「服务器需要能读所有CAD文件。」）。源码包 `D:\erpf7\cache\libredwg\libredwg-0.15.tar.xz`（取自 ftp.gnu.org/gnu/libredwg/，
GPG 签名核过，sha256 `fa24ad47…66b48d` 写在 `first_install.sh` 里）。`first_install.sh` 的 `WITH_LIBREDWG=1` 在服务器上编：
关进 `systemd-run --scope`（4G 内存、一个核、最低优先级），`make -j1`（单个源文件编一个就要约 1.7 GB，`-j2` + 3G 时 cc1 撞上限被杀过）。为什么换、拿哪些图对过：`bll/dwg/libredwg.py` 文件头末段。
R12（AC1009）的图照旧读不了（LibreDWG 把块属性整个丢光，程序拦下、说人话），R13 起都读得与 ODA 一样。
**原先那一版 0.14.8612（与电脑版 Win7 包同一份）留在 `/opt/brain-web/libredwg`**：回退就把两家 `dwg.yaml` 的 `libredwg_path` 改回
`/opt/brain-web/libredwg/bin/dwg2dxf`、`systemctl restart brain-web@jxqc brain-web@mzy`。
**历史**：2026-11-01 在那台当时只有 1.6 GB 的 ECS 上 `make -j2` 编，编到一半整台机器卡死（ssh、https、账号服务、ERP 插件全连不上）；
11-14 改在别处编好拷上去。12-04 机器已是 15 GB、4 核，照上面那样限着编，别的服务没受影响。
**不装 ODA**：非会员只许非商业用途。

## 3. 本厂配置：链到私有目录，不复制

```bash
for sid in jxqc mzy; do
  for f in auth db oss company plant; do   # 只链真有的：明之言测试版没有 company / plant
    [ -f /opt/erpf/private/$sid/$f.yaml ] && ln -sfn /opt/erpf/private/$sid/$f.yaml /opt/brain-web/data/$sid/config/$f.yaml
  done
  # 模型密钥 2026-11-15 起按公司：<公司>/llm.yaml（锦绣前程那份是指回共用 llm.yaml 的链接，明之言是自己的 key）
  ln -sf /opt/erpf/private/$sid/llm.yaml /opt/brain-web/data/$sid/config/llm.yaml
done
echo BRAIN_WEB_PORT=8660 > /opt/brain-web/data/jxqc/web/port.env
echo BRAIN_WEB_PORT=8661 > /opt/brain-web/data/mzy/web/port.env
```

`/opt/brain-web/data/<公司>/web/web.yaml` 写要改的参数（模板 `web/config/web.example.yaml`）。**`auth: {base_url: "http://127.0.0.1:8630"}`
这一格必须有**（`first_install.sh` 新建时写上）：留空就用本厂 auth.yaml 的公网地址、经 nginx 转一道，浏览器的地址被换成本机地址，
账号服务按地址锁登录时所有网页用户挤在一个计数里（2026-11-09 查出，锦绣前程与明之言两份当天补上）。

## 4. 账号服务：不用改（2026-11-01 查实，2026-11-08 再核）

网页版登录时报 `client: "web"`、`client_version`（= 电脑版版本号）。
账号服务 2026-10-20 的限制补丁（`server/limits.require_desktop`）**只拦 `client == "desktop"` 的老版本**，网页版不受它管
（网页版恒是最新的那一份代码，认得令牌里的 `l`）；会话表的 `_CLIENTS` 不认 `web`，那一格存成空串、不拒。
所以账号服务一个字不用动。只有一个网址之后（2026-11-08）：登录先**不点名公司**（账号服务签账号的「默认那家」），再问
`GET /api/auth/companies`（2026-09-18 就有）这个号能进哪几家；能进几家网页版的号（明之言内部那几个）先挑一家，挑了才带 `server_id` 点名再登一次。
点名了而这个号没有这家的权限，账号服务回 403「这个账号没有该公司的访问权限」，网页照说。

## 5. systemd 与 nginx

```bash
cp /opt/brain-web/app/web/deploy/brain-web@.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now brain-web@jxqc brain-web@mzy
cp /opt/brain-web/app/web/deploy/nginx_brain_web.conf /etc/nginx/snippets/brain_web.conf
# 按 cookie 挑进程的那份 map 要在 http 段（map 不能写在 server{} 里）：
cp /opt/brain-web/app/web/deploy/nginx_brain_web_map.conf /etc/nginx/conf.d/brain_web_map.conf
# 在插件方的 443 站（sites-enabled/erp-assistant-kernel-ip）的 server{} 里加一行：include snippets/brain_web.conf;
nginx -t && systemctl reload nginx
```

**加一家厂**：照第 1、3 步给它建数据盘根与 `port.env`、`systemctl enable --now brain-web@<公司>`，再在 `/etc/nginx/conf.d/brain_web_map.conf`
里加一行 `<公司> <端口>;`（`nginx -t` 过了再 reload）。进程之间认得出对方，靠的是数据盘根旁边那几家的 `port.env`，不用另配。
之后 `publish_web.sh` 每次发版会照仓库里那两份换 nginx 片段与 map（变了才换），所以 map 要改在仓库里那一份。

改插件方那个站之前先备份那份配置、给插件方留话（证书续期归他们）。域名备案下来之后挪到域名的 server{}。

每天的备份（第 8 期，`web/server/backup.py`）：服务器上按人存的那几样（外观、手写待办、对话名单、新手引导看过没有）
打成一个包传到本厂私有桶 `erpf/web-backup/<公司>/<日期>.tgz`，留 `backup.keep_days`（缺省 14）天；会话表（登录令牌）不备份。

```bash
cp /opt/brain-web/app/web/deploy/brain-web-backup@.service /opt/brain-web/app/web/deploy/brain-web-backup@.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now brain-web-backup@jxqc.timer brain-web-backup@mzy.timer
systemctl start brain-web-backup@jxqc.service && tail -1 /opt/brain-web/data/jxqc/web/backup.log   # 先手跑一次看结果
```

本厂 `oss.yaml` 那把 RAM 子账号要有往 `erpf/web-backup/` 写、删的权限（与 `erpf/blobs/` 同一个桶）。

## 6. 冒烟

```bash
curl -s 127.0.0.1:8660/api/health          # {"ok":true,"version":"…","company":"jxqc"}
curl -sk -b brain_company=jxqc https://106.15.230.133/brain/api/health   # 经 nginx：带着哪家的 cookie 就该回哪家
curl -sk -b brain_company=mzy  https://106.15.230.133/brain/api/health
```

浏览器开 `https://106.15.230.133/brain/`，用公司账号登录，设置页「账号与权限」看身份、看价、维护权限、所属公司是否与电脑版一致。
