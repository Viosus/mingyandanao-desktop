#!/bin/sh
# 服务器侧「按公司分发私有配置」落地脚本（2026-09-14 立；2026-10-10 改成「接下一家公司」的样子）。
#
# 干什么：给一家公司在 /opt/erpf/private/<公司>/ 下备好目录与权限、逐份检查五份私有配置在不在，
# 并把 nginx 要加的那一行（map 名单）与 location 的现状打出来给人核对。
# 对应 docs/账号系统上线_管理员落地.md 第 2、3、7、8 节与 docs/明之言测试版_独立RDS与OSS落地.md；
# nginx 那段在 1.27 与 1.18 上都实跑验证过。
#
# **第一家（jxqc）不是这个脚本落的**（2026-09-15 手工落，见文档 0.6 节）。真机情况：
#   · /erpf-private/ 配在 snippets/erpf_dist.conf（被 sites-enabled/annot include），不是 conf.d/erpf.conf；
#   · map 在 conf.d/erpf_company_map.conf（nginx.conf 的 include conf.d/*.conf 在 http{} 里，
#     而那个 snippet 是在 server{} 里被 include 的，map 放不进去）；
#   · 鉴权子请求早就存在，叫 /_erpf_auth_check —— 别再另起一个 /_glassauth_check；
#   · 按公司目录的那个 location 现在放行五份：auth|db|oss|company|plant（2026-09-28 加 company、
#     2026-09-29 加 plant）。llm.yaml 保持扁平、全公司统一。
#
# 怎么用（在服务器上，root）：
#     sh setup_private_routing.sh mzy            # 只演练，什么都不改，把要做的事打出来
#     sh setup_private_routing.sh mzy --apply    # 真做（建目录、收权限、nginx -t 过了才 reload）
#
# 三条口径：
# - **默认只演练**。生产上一条命令改 nginx 加动配置，不给人看一眼的机会是不负责任的。
# - **动之前先备份**：nginx 配置与整个 private 目录各留一份带时间戳的副本，回滚就是 cp 回去。
# - **nginx -t 不过就不 reload**，且脚本自己退非零——半截配置比旧配置危险得多。
#
# 这个脚本**不做**发号（文档第 4 节）、不改 glassauth、不碰 RDS 口令、**不替你写那五份 yaml**
# （auth.yaml 的 cloud_secret 来自 server-add 打印的密钥；db / oss 填这家自己的库与桶；company / plant 可选）。
set -eu

SID="${1:-}"
APPLY="${2:-}"
PRIVATE_DIR="/opt/erpf/private"
NGINX_CONF="${NGINX_CONF:-/etc/nginx/snippets/erpf_dist.conf}"
MAP_CONF="${MAP_CONF:-/etc/nginx/conf.d/erpf_company_map.conf}"
AUTH_LOC="${AUTH_LOC:-/_erpf_auth_check}"
STAMP="$(date +%Y%m%d-%H%M%S)"
# 按公司目录分发的五份；前三份必须有，后两份可选（没有时客户端只多一行「服务器上还没有」）
REQUIRED_FILES="auth.yaml db.yaml oss.yaml"
OPTIONAL_FILES="company.yaml plant.yaml"

if [ -z "$SID" ]; then
    echo "用法: sh $0 <公司标识> [--apply]"
    echo "  公司标识 = glassauth 名册里的 server_id，例如 jxqc、mzy"
    exit 2
fi
# 公司标识直接拼进文件路径，这里先卡死字符集（同 nginx 那头的精确名单，双保险）
if ! printf '%s' "$SID" | grep -Eq '^[A-Za-z0-9_-]+$'; then
    echo "拒绝：公司标识「$SID」含有字母数字下划线连字符以外的字符。"
    echo "      这个值会被拼进文件路径，带斜杠或点就能指到别的目录去。"
    exit 2
fi

say() { echo "  $*"; }
run() {
    if [ "$APPLY" = "--apply" ]; then
        eval "$@"
    else
        echo "  [演练] $*"
    fi
}

echo "=== 目标公司：$SID    模式：$([ "$APPLY" = "--apply" ] && echo 真做 || echo 只演练) ==="

# ---------------------------------------------------------------- 1 备份
echo "1. 备份"
run "cp -a '$PRIVATE_DIR' '${PRIVATE_DIR}.bak.$STAMP'"
if [ -f "$NGINX_CONF" ]; then
    run "cp -a '$NGINX_CONF' '${NGINX_CONF}.bak.$STAMP'"
    [ -f "$MAP_CONF" ] && run "cp -a '$MAP_CONF' '${MAP_CONF}.bak.$STAMP'"
else
    say "注意：找不到 $NGINX_CONF —— 用 NGINX_CONF=<路径> 指定，或先确认 /erpf-private/ 现在配在哪个文件里。"
    say "      先别 --apply。"
fi

# ---------------------------------------------------------------- 2 公司目录与五份配置
echo "2. $PRIVATE_DIR/$SID/ 下的五份私有配置"
run "mkdir -p '$PRIVATE_DIR/$SID'"
MISSING=0
for f in $REQUIRED_FILES; do
    if [ -f "$PRIVATE_DIR/$SID/$f" ]; then
        say "$f 在"
    else
        MISSING=$((MISSING + 1))
        say "$f **没有** —— 必须人工放一份进 $PRIVATE_DIR/$SID/（照 config/$(printf '%s' "$f" | sed 's/\.yaml$/.example.yaml/') 填这家自己的真值）"
        [ "$f" = "auth.yaml" ] && say "  （cloud_secret 取 server-add 打印的密钥；server_id 写 $SID；enabled 必须 true）"
    fi
done
for f in $OPTIONAL_FILES; do
    if [ -f "$PRIVATE_DIR/$SID/$f" ]; then
        say "$f 在（可选）"
    else
        say "$f 没有（可选：没有时客户端那一行只写「服务器上还没有」，单据上本厂那几格空着 / 收件箱判断不了设备）"
    fi
done
say "llm.yaml 保持扁平不动（模型密钥全公司统一）"
run "chown -R root:www-data '$PRIVATE_DIR'"
run "chmod 750 '$PRIVATE_DIR/$SID'"
run "find '$PRIVATE_DIR' -name '*.yaml' -exec chmod 640 {} +"
if [ "$MISSING" -gt 0 ]; then
    say "** 必有的三份缺 $MISSING 份：放齐之前这家登录只会取到一半配置、整趟停下（auth.yaml 必须第一个取到）。"
fi

# ---------------------------------------------------------------- 3 nginx
echo "3. nginx 按公司标识选目录"
say "map 在 $MAP_CONF（http 段）：**只在它的 map 里加一行**，别拿整块覆盖——"
say "覆盖会把已接的公司挤成 _unbound，那家立刻取不到配置。"
echo "  ── $MAP_CONF 里要加的那一行 ──"
echo "      \"$SID\"   \"$SID\";"
if [ -f "$MAP_CONF" ]; then
    if grep -Eq "^[[:space:]]*\"$SID\"[[:space:]]+\"$SID\";" "$MAP_CONF"; then
        say "（$MAP_CONF 里已经有 $SID 这一行了，不用再加）"
    else
        say "（$MAP_CONF 里还没有 $SID 这一行）"
    fi
else
    say "注意：$MAP_CONF 不存在——这台机器还没接过任何公司？先按文档第 3 节把 map 与 location 整段落好。"
fi
cat <<NGINX

  ── $NGINX_CONF（server 段）现状应当是这样，**对所有公司是同一份、接新公司一个字都不用动** ──
  location = $AUTH_LOC {
      internal;
      proxy_pass              http://127.0.0.1:8630/api/auth/profile;
      proxy_pass_request_body off;
      proxy_set_header        Content-Length "";
      proxy_set_header        X-Token \$http_x_token;
  }
  location = /erpf-private/llm.yaml {
      auth_request $AUTH_LOC;
      alias /opt/erpf/private/llm.yaml;
      charset utf-8;
  }
  location ~ ^/erpf-private/(auth|db|oss|company|plant)\.yaml\$ {
      auth_request      $AUTH_LOC;
      auth_request_set  \$erpf_sid \$upstream_http_x_glassauth_server_id;
      alias /opt/erpf/private/\$erpf_dir/\$1.yaml;
      charset utf-8;
  }
NGINX
if [ -f "$NGINX_CONF" ]; then
    if grep -q 'auth|db|oss|company|plant' "$NGINX_CONF"; then
        say "（$NGINX_CONF 里的 location 已经放行五份，不用动）"
    else
        say "** $NGINX_CONF 里的 location 还没放行五份（company / plant）——照上面那一行改，改完 nginx -t。"
    fi
fi
say "**map 那一行本脚本不替你写**——$MAP_CONF 里列着别家公司，机器改配置容易把它们弄坏。请手工加完再回来跑第 4 步。"

# ---------------------------------------------------------------- 4 验
echo "4. 校验与生效"
if [ "$APPLY" = "--apply" ]; then
    if nginx -t; then
        echo "  nginx -t 通过，reload"
        nginx -s reload || systemctl reload nginx
    else
        echo "  nginx -t 没过，**没有 reload**（现在跑的还是旧配置）。"
        echo "  回滚：cp -a '${NGINX_CONF}.bak.$STAMP' '$NGINX_CONF'"
        exit 1
    fi
else
    say "[演练] nginx -t && reload"
fi

# ---------------------------------------------------------------- 5 冒烟
cat <<EOF

=== 接下来手工验这几条（管理员文档第 3.4 节；**要看内容不能只看状态码**——取到别家公司的文件同样是 200）===
拿一个已绑定 $SID 的账号登录得到 \$TOKEN，一个没绑公司的账号得到 \$TOKEN2：

  for f in auth db oss company plant llm; do   # 不带令牌：全部 401
    curl -s -o /dev/null -w "\$f %{http_code}\\n" http://127.0.0.1/erpf-private/\$f.yaml
  done
  for f in auth db oss company plant; do       # 带令牌：200 且 sha256 等于 $PRIVATE_DIR/$SID/ 下那一份
    curl -s -H "X-Token: \$TOKEN" http://127.0.0.1/erpf-private/\$f.yaml | sha256sum; sha256sum $PRIVATE_DIR/$SID/\$f.yaml
  done
  curl -s -o /dev/null -w "%{http_code}\\n" -H "X-Token: \$TOKEN2" http://127.0.0.1/erpf-private/db.yaml   # 期望 404
  curl -s -o /dev/null -w "%{http_code}\\n" http://127.0.0.1/erpf/                                      # 下载页没弄坏：200

出了问题回滚：
  cp -a '${NGINX_CONF}.bak.$STAMP' '$NGINX_CONF' && [ -f '${MAP_CONF}.bak.$STAMP' ] && cp -a '${MAP_CONF}.bak.$STAMP' '$MAP_CONF'; nginx -t && nginx -s reload
  rm -rf '$PRIVATE_DIR' && mv '${PRIVATE_DIR}.bak.$STAMP' '$PRIVATE_DIR'
EOF
