#!/usr/bin/env bash
# 第一次把网页版装到服务器（2026-11-01）：DEPLOY.md 第 1、2、3、5 步收成一份，在开发机的 Git Bash 里跑，经 ssh 做。
# **能重复跑**：做过的那一步再跑一遍不出错、不重复加东西（nginx 那一行先查有没有；单元文件照新的覆盖）。
#   bash web/deploy/first_install.sh <期望版本号，如 1.9.0>
#   COMPANIES="jxqc:8660" bash web/deploy/first_install.sh 1.9.0     # 只装锦绣前程那一家
#   WITH_LIBREDWG=1 bash web/deploy/first_install.sh 1.9.0           # 顺带在服务器上编 DWG 只读通道（LibreDWG 0.15，见 DEPLOY.md）
# 之后每次发版只用 publish_web.sh。改的都是对外的东西（服务器、插件方 443 站的 nginx），跑之前要用户点头。
#
# 每一步做什么、坏了怎么退，写在步骤旁边：
#   1 用户 brain-web、目录、本厂配置链到 /opt/erpf/private（只链真有的那几份：明之言测试版没有 company / plant）、文泉驿字体、venv
#   2 systemd 单元（先装上、不启用）
#   3 程序本体：publish_web.sh（打包 → 同步 → pip → 编译一遍 → 重启 → 逐家核版本）
#   4 开机自启
#   5 nginx：先备份插件方那个站的配置，在 include snippets/erpf_dist.conf; 下面加一行 include snippets/brain_web.conf;
#     按 cookie 挑进程的 map 放进 conf.d（2026-11-08 只有一个网址 /brain/；新加一家厂要在那份 map 里加一行）；
#     nginx -t 不过就把备份放回去、不 reload
#   6 每天的备份：开 timer、先手跑一次（传不上本厂私有桶时这一步照样往下走，结果看 backup.log）
#   7 （可选）LibreDWG 0.15 稳定版：核过哈希的源码在服务器上限着内存与 CPU 编，装到 /opt/brain-web/libredwg-0.15，dwg.yaml 指过去
#   8 冒烟：本机回环 + 经 nginx 的 https（带上 brain_company=<公司>，看 nginx 送对了进程）各问一次 /api/health
set -euo pipefail
HOST="${HOST:-root@106.15.230.133}"
COMPANIES="${COMPANIES:-jxqc:8660 mzy:8661}"
EXPECT="${1:?用法：first_install.sh <期望版本号>}"
WITH_LIBREDWG="${WITH_LIBREDWG:-0}"
# 2026-12-04 起服务器用 0.15 稳定版（0.14.8612 夜间版读 R13 / R14 / 2000 的图丢块属性、读不回来，见 bll/dwg/libredwg.py 文件头）。
# 源码包取自 ftp.gnu.org/gnu/libredwg/，GPG 签名与下面的哈希都核过；电脑版 Win7 包照旧是 0.14.8612（tools/fetch_libredwg.py）
LIBREDWG_SRC="${LIBREDWG_SRC:-D:/erpf7/cache/libredwg/libredwg-0.15.tar.xz}"
LIBREDWG_SHA256="fa24ad4798fcb68ac3432bc6658f037a58d094bde764fa2ca32d86a25266b48d"
LIBREDWG_DIR="/opt/brain-web/libredwg-0.15"
SITE="/etc/nginx/sites-enabled/erp-assistant-kernel-ip"
STAMP="$(date +%Y%m%d-%H%M%S)"
HERE="$(cd "$(dirname "$0")" && pwd)"
SIDS=""
for pair in $COMPANIES; do SIDS="$SIDS ${pair%%:*}"; done

echo "== 1) 用户、目录、本厂配置、字体、venv =="
ssh "$HOST" "bash -s -- $COMPANIES" <<'SH'
set -euo pipefail
id brain-web >/dev/null 2>&1 || useradd --system --home /opt/brain-web --shell /usr/sbin/nologin brain-web
usermod -aG www-data brain-web
mkdir -p /opt/brain-web/app /opt/brain-web/backup
for pair in "$@"; do
  sid="${pair%%:*}"; port="${pair##*:}"
  [ -d "/opt/erpf/private/$sid" ] || { echo "   /opt/erpf/private/$sid 不在，停止"; exit 1; }
  mkdir -p "/opt/brain-web/data/$sid/config" "/opt/brain-web/data/$sid/web"
  for f in auth db oss company plant; do
    if [ -f "/opt/erpf/private/$sid/$f.yaml" ]; then
      ln -sfn "/opt/erpf/private/$sid/$f.yaml" "/opt/brain-web/data/$sid/config/$f.yaml"
    fi
  done
  ln -sfn /opt/erpf/private/llm.yaml "/opt/brain-web/data/$sid/config/llm.yaml"
  echo "BRAIN_WEB_PORT=$port" > "/opt/brain-web/data/$sid/web/port.env"
  # 这台 ECS 只有 1.6 GB（2026-11-01 装机当天整台卡死过一次）：重活一次一件、轻活两件；已有的 web.yaml 不动。
  # 账号服务连本机（2026-11-09 安全评估）：经 nginx 转一道，浏览器的地址会被换成本机地址，
  # 账号服务按地址锁登录时所有网页用户挤在一个计数里
  [ -f "/opt/brain-web/data/$sid/web/web.yaml" ] \
    || printf 'jobs:\n  heavy_workers: 1\n  light_workers: 2\nauth:\n  base_url: http://127.0.0.1:8630\n' \
         > "/opt/brain-web/data/$sid/web/web.yaml"
  chown -R brain-web:brain-web "/opt/brain-web/data/$sid"
  runuser -u brain-web -- test -r "/opt/brain-web/data/$sid/config/auth.yaml" \
    || { echo "   brain-web 读不到 $sid 的 auth.yaml，停止"; exit 1; }
  echo "   $sid：端口 $port，配置 $(ls /opt/brain-web/data/$sid/config | tr '\n' ' ')"
done
dpkg -s fonts-wqy-zenhei >/dev/null 2>&1 || DEBIAN_FRONTEND=noninteractive apt-get install -y -q fonts-wqy-zenhei >/dev/null
[ -x /opt/brain-web/app/.venv/bin/python ] || python3.10 -m venv /opt/brain-web/app/.venv
/opt/brain-web/app/.venv/bin/python -m pip install -q --upgrade pip
SH

echo "== 2) systemd 单元 =="
scp -q "$HERE/brain-web@.service" "$HERE/brain-web-backup@.service" "$HERE/brain-web-backup@.timer" "$HOST:/etc/systemd/system/"
ssh "$HOST" "systemctl daemon-reload"

echo "== 3) 程序本体 =="
COMPANIES="$COMPANIES" bash "$HERE/publish_web.sh" "$EXPECT"

echo "== 4) 开机自启 =="
for sid in $SIDS; do ssh "$HOST" "systemctl enable brain-web@$sid >/dev/null 2>&1 && echo '   brain-web@$sid 开机自启'"; done

echo "== 5) nginx（插件方的 443 站）=="
# 只有一个网址（2026-11-08）：片段进 snippets、按 cookie 挑进程的 map 进 conf.d（http 段）
scp -q "$HERE/nginx_brain_web.conf" "$HOST:/etc/nginx/snippets/brain_web.conf"
scp -q "$HERE/nginx_brain_web_map.conf" "$HOST:/etc/nginx/conf.d/brain_web_map.conf"
ssh "$HOST" "bash -s -- $SITE $STAMP" <<'SH'
set -euo pipefail
site="$1"; stamp="$2"
bak="/opt/brain-web/backup/$(basename "$site").$stamp.bak"
cp -a "$site" "$bak"
if ! grep -q 'snippets/brain_web.conf' "$site"; then
  grep -q 'include snippets/erpf_dist.conf;' "$site" || { echo "   那个站里找不到 include snippets/erpf_dist.conf; 不知道往哪儿加，停止"; exit 1; }
  sed -i 's#^\(\s*\)include snippets/erpf_dist.conf;#&\n\1\# 明言大脑网页版 /brain/（2026-11-01 加，片段在 web/deploy/nginx_brain_web.conf）\n\1include snippets/brain_web.conf;#' "$site"
fi
if nginx -t 2>/tmp/brain-web-nginx-t.log; then
  systemctl reload nginx && echo "   nginx 已 reload；改前的配置在 $bak"
else
  cp -a "$bak" "$site"; cat /tmp/brain-web-nginx-t.log; echo "   nginx -t 没过，已放回原配置、没 reload"; exit 1
fi
SH

echo "== 6) 每天的备份 =="
for sid in $SIDS; do
  ssh "$HOST" "systemctl enable --now brain-web-backup@$sid.timer >/dev/null 2>&1; systemctl start brain-web-backup@$sid.service || true; tail -1 /opt/brain-web/data/$sid/web/backup.log 2>/dev/null || echo '   $sid：还没有 backup.log'"
done

if [ "$WITH_LIBREDWG" = "1" ]; then
  echo "== 7) LibreDWG 0.15 =="
  [ -f "$LIBREDWG_SRC" ] || { echo "   源码包不在：$LIBREDWG_SRC"; exit 1; }
  echo "$LIBREDWG_SHA256  $LIBREDWG_SRC" | sha256sum -c --quiet - || { echo "   源码包哈希对不上：$LIBREDWG_SRC"; exit 1; }
  scp -q "$LIBREDWG_SRC" "$HOST:/tmp/libredwg-src.tar.xz"
  ssh "$HOST" "bash -s -- $LIBREDWG_DIR $SIDS" <<'SH'
set -euo pipefail
DIR="$1"; shift
if [ ! -x "$DIR/bin/dwg2dxf" ]; then
  DEBIAN_FRONTEND=noninteractive apt-get install -y -q build-essential pkg-config xz-utils >/dev/null
  rm -rf /tmp/libredwg-build && mkdir -p /tmp/libredwg-build
  tar xJf /tmp/libredwg-src.tar.xz -C /tmp/libredwg-build --strip-components=1
  cd /tmp/libredwg-build
  # 编的时候关进一个限了内存与 CPU 的 scope、最低优先级：2026-11-01 在那台还只有 1.6 GB 的机器上 make -j2 编，
  # 整台机器卡到 ssh 都连不上（全公司服务停了约 6 小时）。12-04 机器升到 15 GB、4 核之后这样编过一次，别的服务没受影响。
  # 只用一个核：out_dxfb.c / out_json.c 这几个文件编一个就要约 1.7 GB，12-04 先试 make -j2 + 3G，两个 cc1 一起撞上限被杀
  systemd-run --scope -q -p MemoryMax=4G -p MemorySwapMax=0 -p CPUQuota=100% nice -n 19 ionice -c3 bash -c \
    "./configure --prefix=$DIR --disable-bindings --disable-python --disable-docs --disable-werror >/tmp/libredwg-configure.log 2>&1 && make -j1 >/tmp/libredwg-make.log 2>&1 && make install >/tmp/libredwg-install.log 2>&1"
fi
"$DIR/bin/dwg2dxf" --version | head -1
for sid in "$@"; do
  f="/opt/brain-web/data/$sid/config/dwg.yaml"
  if [ ! -e "$f" ]; then
    sed "s#^libredwg_path: \"\"#libredwg_path: \"$DIR/bin/dwg2dxf\"#" /opt/brain-web/app/config/dwg.example.yaml > "$f"
    chown brain-web:brain-web "$f"
  fi
  grep -n '^libredwg_path' "$f"
done
SH
fi

echo "== 8) 冒烟 =="
for pair in $COMPANIES; do
  sid="${pair%%:*}"; port="${pair##*:}"
  ssh "$HOST" "echo \"   $sid 回环：\$(curl -s 127.0.0.1:$port/api/health)\"; echo \"   $sid https：\$(curl -sk -b brain_company=$sid https://106.15.230.133/brain/api/health)\""
done
echo "   完成。回滚：systemctl disable --now brain-web@* brain-web-backup@*.timer；nginx 那个站放回 /opt/brain-web/backup/ 里的 .$STAMP.bak 再 reload"
