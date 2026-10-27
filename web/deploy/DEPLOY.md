# 明言大脑网页版 · 第一次装到服务器上（2026-10-26 起草，**还没在服务器上做过**）

服务器：现有那台阿里云 ECS（Ubuntu 22.04、Python 3.10、nginx 1.18；与账号服务、销售端服务器、插件同一台）。
一家厂一个进程：`brain-web@jxqc`（端口 8660）、`brain-web@mzy`（8661）。之后每次发版用 `web/deploy/publish_web.sh`。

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
apt install -y python3.10-venv fonts-wqy-zenhei fonts-noto-cjk libredwg-tools
# 中文字体：服务器没有宋体。文泉驿正黑是 TrueType 轮廓，出 PDF 的 reportlab 认得；Noto CJK 是 CFF 轮廓，
# 只给图纸画成 PDF 那条用（bll/fonts.py 按先后找）。libredwg-tools = DWG 只读通道
python3.10 -m venv /opt/brain-web/app/.venv
```

`libredwg-tools` 的版本若不是电脑版钉的 0.14 夜间版，读图结果可能与电脑版不同（`docs/claude/平台/14-图纸与CAD.md`「Win7 读图」），
到做图纸那一期再量。**不装 ODA**：非会员只许非商业用途。

## 3. 本厂配置：链到私有目录，不复制

```bash
for sid in jxqc mzy; do
  for f in auth db oss company plant; do
    ln -sf /opt/erpf/private/$sid/$f.yaml /opt/brain-web/data/$sid/config/$f.yaml
  done
  ln -sf /opt/erpf/private/llm.yaml /opt/brain-web/data/$sid/config/llm.yaml
done
echo BRAIN_WEB_PORT=8660 > /opt/brain-web/data/jxqc/web/port.env
echo BRAIN_WEB_PORT=8661 > /opt/brain-web/data/mzy/web/port.env
```

可选：`/opt/brain-web/data/<公司>/web/web.yaml` 写要改的参数（模板 `web/config/web.example.yaml`），比如
`auth: {base_url: "http://127.0.0.1:8630"}`（同一台机器上的账号服务，不绕 nginx）。

## 4. 账号服务认网页版（要用户点头）

网页版登录时报 `client: "web"` 与 `client_version`（= 电脑版版本号）。账号服务 `server/accounts.py` 的 `_CLIENTS`
没有 `web`（只是会话表里那一格存成空串、不拒），**但 2026-10-20 的限制补丁对不认得限制的客户端一律 403**——
有限制的账号（王德石那种）要等账号服务把 `web` 加进名单、按版本放行才登得进来。改动照 10-20 那次的做法打在 `/opt/glassauth`，
并把补丁并回 `D:\GlassApp\server`。

## 5. systemd 与 nginx

```bash
cp /opt/brain-web/app/web/deploy/brain-web@.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now brain-web@jxqc brain-web@mzy
cp /opt/brain-web/app/web/deploy/nginx_brain_web.conf /etc/nginx/snippets/brain_web.conf
# 在插件方的 443 站（sites-enabled/erp-assistant-kernel-ip）的 server{} 里加一行：include snippets/brain_web.conf;
nginx -t && systemctl reload nginx
```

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
curl -sk https://106.15.230.133/brain/jxqc/api/health
```

浏览器开 `https://106.15.230.133/brain/jxqc/`，用公司账号登录，设置页「账号与权限」看身份、看价、维护权限、所属公司是否与电脑版一致。
