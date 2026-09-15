#!/bin/sh
# 服务器侧「按公司分发私有配置」落地脚本（2026-09-14）。
#
# 干什么：把 /opt/erpf/private/ 下扁平的 auth|db|oss.yaml 搬进 <公司>/ 子目录，
# 并把 nginx 的 /erpf-private/ 改成按 glassauth 回的公司标识选目录。
# 对应 docs/账号系统上线_管理员落地.md 第 2、3 节；nginx 那段在 1.27 与 1.18 上都实跑验证过。
#
# **第一家（jxqc）不是这个脚本落的**（2026-09-15 手工落，见文档 0.6 节）。这里按那次的真机
# 情况把三处默认值改对了，本脚本的用途因此变成「接下一家公司」：
#   · /erpf-private/ 配在 snippets/erpf_dist.conf（被 sites-enabled/annot include），不是 conf.d/erpf.conf；
#   · map 必须另放一个文件进 conf.d/（nginx.conf 的 include conf.d/*.conf 在 http{} 里，
#     而那个 snippet 是在 server{} 里被 include 的，map 放不进去）；
#   · 鉴权子请求早就存在，叫 /_erpf_auth_check —— 别再另起一个 /_glassauth_check，
#     一个 server 里两个同义 location 只会让下一个人猜哪个在生效。
#
# 怎么用（在服务器上，root）：
#     sh setup_private_routing.sh jxqc            # 只演练，什么都不改，把要做的事打出来
#     sh setup_private_routing.sh jxqc --apply    # 真做
#
# 三条口径：
# - **默认只演练**。生产上一条命令改 nginx 加搬配置，不给人看一眼的机会是不负责任的。
# - **动之前先备份**：nginx 配置与整个 private 目录各留一份带时间戳的副本，回滚就是 cp 回去。
# - **nginx -t 不过就不 reload**，且脚本自己退非零——半截配置比旧配置危险得多。
#
# 这个脚本**不做**发号（第 4 节）、不改 glassauth（第 1 节）、不碰 RDS 口令（第 5 节第 3 步）。
set -eu

SID="${1:-}"
APPLY="${2:-}"
PRIVATE_DIR="/opt/erpf/private"
NGINX_CONF="${NGINX_CONF:-/etc/nginx/snippets/erpf_dist.conf}"
MAP_CONF="${MAP_CONF:-/etc/nginx/conf.d/erpf_company_map.conf}"
AUTH_LOC="${AUTH_LOC:-/_erpf_auth_check}"
STAMP="$(date +%Y%m%d-%H%M%S)"

if [ -z "$SID" ]; then
    echo "用法: sh $0 <公司标识> [--apply]"
    echo "  公司标识 = glassauth 名册里的 server_id，例如 jxqc"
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

# ---------------------------------------------------------------- 2 搬配置
echo "2. 把三份私有配置搬进 $PRIVATE_DIR/$SID/"
run "mkdir -p '$PRIVATE_DIR/$SID'"
for f in auth.yaml db.yaml oss.yaml; do
    if [ -f "$PRIVATE_DIR/$SID/$f" ]; then
        say "$f 已经在公司目录里了，不动（重复跑本脚本是安全的）"
    elif [ -f "$PRIVATE_DIR/$f" ]; then
        run "mv '$PRIVATE_DIR/$f' '$PRIVATE_DIR/$SID/$f'"
    else
        say "两个位置都没有 $f —— 需要人工放一份进 $PRIVATE_DIR/$SID/"
        [ "$f" = "auth.yaml" ] && say "  （auth.yaml 是新增的，内容见管理员文档第 2 节；cloud_secret 取名册里这家的 secret）"
    fi
done
say "llm.yaml 保持扁平不动（模型密钥全公司统一）"
run "chown -R root:www-data '$PRIVATE_DIR'"
run "chmod 750 '$PRIVATE_DIR/$SID'"
run "find '$PRIVATE_DIR' -name '*.yaml' -exec chmod 640 {} +"

# ---------------------------------------------------------------- 3 nginx
echo "3. nginx 按公司标识选目录"
say "map 写进 $MAP_CONF（http 段）；location 写进 $NGINX_CONF（server 段）："
echo "  ── $MAP_CONF（http 段）──"
echo "  map \$erpf_sid \$erpf_dir {"
echo "      default  \"_unbound\";"
echo "      \"$SID\"   \"$SID\";"
echo "  }"
cat <<NGINX

  ── $NGINX_CONF（server 段）──
  # $AUTH_LOC 与 llm.yaml 那两个 location 真机上早就有了，这里只是照录，别重复贴。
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
  location ~ ^/erpf-private/(auth|db|oss)\.yaml\$ {
      auth_request      $AUTH_LOC;
      auth_request_set  \$erpf_sid \$upstream_http_x_glassauth_server_id;
      alias /opt/erpf/private/\$erpf_dir/\$1.yaml;
      charset utf-8;
  }
NGINX
say ""
say "**这一段本脚本不替你自动写入**——$NGINX_CONF 里还有安装包下载页等别的 location，"
say "机器改配置容易把它们弄坏。请手工改完再回来跑第 4 步。"
if [ -f "$MAP_CONF" ]; then
    say "注意：$MAP_CONF 已经存在（前面已经接过公司了）。**只在它的 map 里加上面那一行**，"
    say "      别拿上面整块覆盖——覆盖会把已接的公司挤成 _unbound，那家立刻取不到配置。"
fi
say "（每接一家新公司：在 $MAP_CONF 的 map 里加一行「\"<sid>\"  \"<sid>\";」+ 建同名目录，"
say "  location 那一段一个字都不用动——它对所有公司是同一份。）"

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

=== 接下来手工验这三条（管理员文档第 3.4 节）===
拿一个已绑定 $SID 的账号登录得到 \$TOKEN，一个没绑公司的账号得到 \$TOKEN2：

  curl -s -o /dev/null -w "%{http_code}\\n" http://127.0.0.1/erpf-private/auth.yaml          # 期望 401
  curl -s -H "X-Token: \$TOKEN"  http://127.0.0.1/erpf-private/auth.yaml | head -3            # 期望 200，且是 $SID 那份
  curl -s -o /dev/null -w "%{http_code}\\n" -H "X-Token: \$TOKEN2" http://127.0.0.1/erpf-private/db.yaml   # 期望 404

第二条**要看内容不能只看状态码**——取到别家公司的文件同样是 200。

出了问题回滚：
  cp -a '${NGINX_CONF}.bak.$STAMP' '$NGINX_CONF' && nginx -t && nginx -s reload
  rm -rf '$PRIVATE_DIR' && mv '${PRIVATE_DIR}.bak.$STAMP' '$PRIVATE_DIR'
EOF
