#!/usr/bin/env bash
# 发网页版（2026-10-26 网页版第 0 期）：从**提交**打包（git archive HEAD，工作区里别的会话没提交的改动不会带上去）
# + 现打的前端产物 → 线上临时目录 → rsync --delete 进 /opt/brain-web/app → pip → 重启各家进程 → 逐家核版本
# → nginx 那两份（片段 + 按 cookie 挑进程的 map，2026-11-08 只有一个网址 /brain/）变了才换 → 经 nginx 逐家再问一遍。
#   bash web/deploy/publish_web.sh <期望版本号，如 1.7.0>
#   DRY_RUN=1 bash web/deploy/publish_web.sh 1.7.0   # 只列会新增 / 改动 / 删除哪些文件，不改线上、不重启
# 版本号就是电脑版的 bll/version.py：网页版与电脑版同一提交、同一版本号发（公司库结构跟着电脑版走）。
# 第一次装机见 web/deploy/DEPLOY.md。线上护住不动的：.venv/、各家 data/。
set -euo pipefail
HOST="${HOST:-root@106.15.230.133}"
REMOTE="/opt/brain-web/app"
COMPANIES="${COMPANIES:-jxqc:8660 mzy:8661}"
EXPECT="${1:?用法：publish_web.sh <期望版本号>}"
DRY_RUN="${DRY_RUN:-0}"
STAMP="$(date +%Y%m%d-%H%M%S)"
STAGE="/tmp/brain-web-deploy-$STAMP"
LOCAL="$(mktemp -d)"
trap 'rm -rf "$LOCAL"' EXIT

git show HEAD:bll/version.py | grep -q "VERSION = \"$EXPECT\"" \
  || { echo "HEAD 里 bll/version.py 的 VERSION 不是 $EXPECT，先对齐再发"; exit 1; }

echo "== 1) 前端打包（按提交里的 web/client 现打）=="
git archive HEAD web/client ui/assets | tar xf - -C "$LOCAL"
(cd "$LOCAL/web/client" && npm ci --no-audit --no-fund >/dev/null && npm run build >/dev/null)
[ -f "$LOCAL/web/client/dist/index.html" ] || { echo "   前端没打出来，停止"; exit 1; }

echo "== 2) 打包服务端（git archive HEAD）=="
# 服务端要的：bll、schemas、config 模板与提示词、activity 里两份纯数据、web/server、web/config、依赖清单，
# 外加两份手册（明言AI 答「怎么用」照它们：电脑版那一份 + 网页版只写不一样的那一份，第 8 期）
# 与 templates/：厂里那几种单据的空白版式（合同 / 订单 / 对账单 / 最终表…，`exports_contract.find_template` 先找
# <data_root>/templates 再找程序目录），不带的话网页上每一种版式都「找不到版式模板」灰着（2026-11-01 claude-0b 查出）
git archive --format=tar HEAD bll schemas config templates activity/__init__.py activity/nav_map.py activity/ui_actions.py \
  activity/home_actions.py web/__init__.py web/server web/config web/deploy requirements-web.txt \
  "docs/使用手册.md" "docs/使用手册_网页版.md" | tar xf - -C "$LOCAL"
# config 下的真配置不进 git，这里只会有模板与提示词；再保险一道
find "$LOCAL/config" -type f ! -name '*.example.yaml' ! -name 'prompt_*.md' -delete
mkdir -p "$LOCAL/pkg" && cp -a "$LOCAL/bll" "$LOCAL/schemas" "$LOCAL/config" "$LOCAL/templates" "$LOCAL/activity" "$LOCAL/requirements-web.txt" "$LOCAL/docs" "$LOCAL/pkg/"
mkdir -p "$LOCAL/pkg/web/client" && cp -a "$LOCAL/web/__init__.py" "$LOCAL/web/server" "$LOCAL/web/config" "$LOCAL/web/deploy" "$LOCAL/pkg/web/"
cp -a "$LOCAL/web/client/dist" "$LOCAL/pkg/web/client/dist"
# 7-Zip 的 Linux 静态版（2026-11-18：网页版解 rar / 7z 交给它，bll/archive.py 认 packaging/7zip/linux/7zzs）。
# 二进制不进 git：tools/fetch_7zip.py --linux 按钉死的 sha256 取回、核过才带上；README、许可证、LGPL 要的源码一起带
TOP="$(git rev-parse --show-toplevel)"
"${PYTHON:-$TOP/.venv/Scripts/python.exe}" "$TOP/tools/fetch_7zip.py" --linux >/dev/null \
  || { echo "   7-Zip（Linux 那份）没取回来，停止（python tools/fetch_7zip.py --linux 看原因）"; exit 1; }
mkdir -p "$LOCAL/pkg/packaging/7zip/linux" "$LOCAL/pkg/packaging/7zip/source"
cp "$TOP/packaging/7zip/README.txt" "$LOCAL/pkg/packaging/7zip/"
cp "$TOP/packaging/7zip/linux/7zzs" "$TOP/packaging/7zip/linux/License.txt" "$LOCAL/pkg/packaging/7zip/linux/"
cp "$TOP"/packaging/7zip/source/*.7z "$LOCAL/pkg/packaging/7zip/source/"

echo "== 3) 传到线上临时目录 =="
ssh "$HOST" "rm -rf $STAGE && mkdir -p $STAGE"
tar czf - -C "$LOCAL/pkg" . | ssh "$HOST" "tar xzf - --no-same-owner -C $STAGE && chmod -R a+rX $STAGE && chmod 755 $STAGE/packaging/7zip/linux/7zzs"
ssh "$HOST" "grep -q 'VERSION = \"$EXPECT\"' $STAGE/bll/version.py && [ -f $STAGE/web/client/dist/index.html ]" \
  || { echo "   临时目录不完整，停止"; ssh "$HOST" "rm -rf $STAGE"; exit 1; }

# 前端带指纹的 assets/ 不跟着删（2026-11-08 用户报「侧边栏根本没法用」查出）：开着的标签页、浏览器缓存着的旧首页还要取上一版的
# 页面脚本，同步时删光了它们就全是 404。留下的在第 4 步之后按改动时间删掉两周前的（每次发布现打的产物改动时间都是当天）
RSYNC="rsync -a --delete --itemize-changes --exclude=/.venv/ --exclude=__pycache__/ '--filter=P_/web/client/dist/assets/*'"
if [ "$DRY_RUN" = "1" ]; then
  ssh "$HOST" "mkdir -p $REMOTE && $RSYNC -n $STAGE/ $REMOTE/ | grep -E '^(>f|\*deleting)' || echo '   没有文件内容变化'"
  # systemd 单元与 nginx 那两份（第 5、6 步会照新的换）：只说变没变
  ssh "$HOST" "for f in 'web/deploy/brain-web@.service:/etc/systemd/system/brain-web@.service' 'web/deploy/brain-web-backup@.service:/etc/systemd/system/brain-web-backup@.service' 'web/deploy/nginx_brain_web.conf:/etc/nginx/snippets/brain_web.conf' 'web/deploy/nginx_brain_web_map.conf:/etc/nginx/conf.d/brain_web_map.conf'; do \
    src=\"$STAGE/\${f%%:*}\"; dst=\"\${f##*:}\"; cmp -s \"\$src\" \"\$dst\" && echo \"   \$dst 不变\" || echo \"   \$dst 会换成新的\"; done; rm -rf $STAGE"
  echo "   DRY_RUN 到此为止：没改线上、没重启"; exit 0
fi

echo "== 4) 备份 + 同步 =="
ssh "$HOST" "mkdir -p /opt/brain-web/backup && (tar czf /opt/brain-web/backup/app-$STAMP.tgz -C $REMOTE --exclude=./.venv --exclude=__pycache__ . 2>/dev/null || true)"
ssh "$HOST" "$RSYNC $STAGE/ $REMOTE/ > /opt/brain-web/backup/sync-$STAMP.log; rm -rf $STAGE"
ssh "$HOST" "find $REMOTE/web/client/dist/assets -type f -mtime +14 -delete"

echo "== 5) 依赖 + 重启 + 核版本 =="
ssh "$HOST" "cd $REMOTE && .venv/bin/pip install -q -r requirements-web.txt"
# 上线闸门：服务器那一版 Python（3.10）把服务端整个编译一遍，语法不认的当场停（进程用户写不了程序目录，
# 顺带把 __pycache__ 先编好，省得每次起进程现编）
ssh "$HOST" "cd $REMOTE && .venv/bin/python -m compileall -q bll schemas web/server >/dev/null"   || { echo "   服务器上的 Python 编译不过，没重启；回滚：ssh $HOST 'cd /opt/brain-web/app && tar xzf ../backup/app-$STAMP.tgz'"; exit 1; }
# systemd 单元跟着程序走（2026-11-08 只有一个网址：--root-path 从 /brain/<公司> 改成 /brain）：变了才换、换前留一份
# 备份那个单元一起（2026-11-09 安全评估：两份单元的隔开写法要一致，原先只换主单元，备份单元停在装机那天）
for unit in brain-web@.service brain-web-backup@.service; do
  ssh "$HOST" "src=$REMOTE/web/deploy/$unit; dst=/etc/systemd/system/$unit; \
    if ! cmp -s \$src \$dst; then cp -a \$dst /opt/brain-web/backup/$unit.$STAMP.bak 2>/dev/null || true; \
    cp \$src \$dst && systemctl daemon-reload && echo '   systemd 单元 $unit 换成了新的（旧的在 /opt/brain-web/backup/$unit.$STAMP.bak）'; fi"
done
for pair in $COMPANIES; do
  sid="${pair%%:*}"; port="${pair##*:}"
  ssh "$HOST" "systemctl restart brain-web@$sid"
  ssh "$HOST" "bash -s -- $EXPECT $port $sid" <<'SH' || { echo "   $sid 没起来，回滚：ssh $HOST 'cd /opt/brain-web/app && tar xzf ../backup/app-$STAMP.tgz && systemctl restart brain-web@*'"; exit 1; }
for i in $(seq 1 15); do
  h="$(curl -s 127.0.0.1:$2/api/health || true)"
  case "$h" in *"\"version\":\"$1\""*"\"company\":\"$3\""*) echo "   $3：$h"; exit 0;; esac
  sleep 2
done
echo "   $3：30 秒内没等到 $1，最后一次回的是：${h:-（无响应）}"; exit 1
SH
done

echo "== 6) nginx：只有一个网址 /brain/，按 cookie brain_company 挑进程（片段 + map；变了才换，nginx -t 不过放回原样）=="
ssh "$HOST" "bash -s -- $REMOTE $STAMP" <<'SH' || { echo "   nginx 那一步没成（程序本体已经发了，网址照旧那一份）"; exit 1; }
set -euo pipefail
remote="$1"; stamp="$2"; changed=0
for pair in "nginx_brain_web.conf:/etc/nginx/snippets/brain_web.conf" "nginx_brain_web_map.conf:/etc/nginx/conf.d/brain_web_map.conf"; do
  src="$remote/web/deploy/${pair%%:*}"; dst="${pair##*:}"
  cmp -s "$src" "$dst" && continue
  [ -f "$dst" ] && cp -a "$dst" "/opt/brain-web/backup/$(basename "$dst").$stamp.bak"
  cp "$src" "$dst"; changed=1
done
[ "$changed" = "1" ] || { echo "   nginx 那两份不变"; exit 0; }
if nginx -t 2>/tmp/brain-web-nginx-t.log; then
  systemctl reload nginx && echo "   nginx 已 reload（改前的在 /opt/brain-web/backup/*.$stamp.bak）"
else
  for dst in /etc/nginx/snippets/brain_web.conf /etc/nginx/conf.d/brain_web_map.conf; do
    bak="/opt/brain-web/backup/$(basename "$dst").$stamp.bak"
    if [ -f "$bak" ]; then cp -a "$bak" "$dst"; else rm -f "$dst"; fi
  done
  cat /tmp/brain-web-nginx-t.log; echo "   nginx -t 没过，已放回原样、没 reload"; exit 1
fi
SH

echo "== 7) 经 nginx 逐家问一遍（带上 brain_company，看 map 送对了进程）=="
for pair in $COMPANIES; do
  sid="${pair%%:*}"
  h="$(ssh "$HOST" "curl -sk -b brain_company=$sid https://106.15.230.133/brain/api/health || true")"
  case "$h" in *"\"company\":\"$sid\""*) echo "   $sid：$h";; *) echo "   $sid：nginx 没送到这一家（回的是：${h:-（无响应）}）——看 /etc/nginx/conf.d/brain_web_map.conf 里有没有它";; esac
done
echo "   回滚点 $STAMP（/opt/brain-web/backup/app-$STAMP.tgz）"
