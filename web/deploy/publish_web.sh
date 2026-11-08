#!/usr/bin/env bash
# 发网页版（2026-10-26 网页版第 0 期）：从**提交**打包（git archive HEAD，工作区里别的会话没提交的改动不会带上去）
# + 现打的前端产物 → 线上临时目录 → rsync --delete 进 /opt/brain-web/app → pip → 重启各家进程 → 逐家核版本。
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

echo "== 3) 传到线上临时目录 =="
ssh "$HOST" "rm -rf $STAGE && mkdir -p $STAGE"
tar czf - -C "$LOCAL/pkg" . | ssh "$HOST" "tar xzf - --no-same-owner -C $STAGE && chmod -R a+rX $STAGE"
ssh "$HOST" "grep -q 'VERSION = \"$EXPECT\"' $STAGE/bll/version.py && [ -f $STAGE/web/client/dist/index.html ]" \
  || { echo "   临时目录不完整，停止"; ssh "$HOST" "rm -rf $STAGE"; exit 1; }

# 前端带指纹的 assets/ 不跟着删（2026-11-08 用户报「侧边栏根本没法用」查出）：开着的标签页、浏览器缓存着的旧首页还要取上一版的
# 页面脚本，同步时删光了它们就全是 404。留下的在第 4 步之后按改动时间删掉两周前的（每次发布现打的产物改动时间都是当天）
RSYNC="rsync -a --delete --itemize-changes --exclude=/.venv/ --exclude=__pycache__/ '--filter=P_/web/client/dist/assets/*'"
if [ "$DRY_RUN" = "1" ]; then
  ssh "$HOST" "mkdir -p $REMOTE && $RSYNC -n $STAGE/ $REMOTE/ | grep -E '^(>f|\*deleting)' || echo '   没有文件内容变化'; rm -rf $STAGE"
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
echo "   回滚点 $STAMP（/opt/brain-web/backup/app-$STAMP.tgz）"
