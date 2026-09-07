#!/usr/bin/env bash
# ============================================================
# 玻璃检测数据抓取脚本(Ubuntu 端)
# 定位:从大文件夹的所有子文件夹里挑出 5 个固定检测文件
#       (Diopter/Stress/Wave 图与两个 txt),按原目录结构汇集,
#       再发到云盘(rclone)或另一台 Windows 接收机(scp)。
# 用法:1) 填好下方「配置区」 2) bash grab_glass_files.sh
# 口径:文件名精确匹配(区分大小写);哪个子文件夹缺哪个文件
#       如实列出,绝不静默跳过。
# 踩坑:若脚本在 Windows 上编辑过,先跑 sed -i 's/\r$//' 本文件
#       去掉 CRLF 换行,否则 bash 报错。
# 2026-09-03 建;同日拍板:传输走云盘中转(rclone),云盘哪家未定,
#       故远端名留占位,任何 rclone 支持的云盘配好即用。
# ============================================================
#
# ---------- 云盘配置速查(2026-09-03 拍板:阿里云盘) ----------
# rclone 没有阿里云盘官方后端,不能直连;通行做法是本机架 OpenList
# (alist 原班团队的续作,活跃维护)把阿里云盘转成 WebDAV,rclone 走 WebDAV 上传。
# 一次性搭建(Ubuntu 端,照抄执行):
#   1) 装 OpenList 并起服务(默认端口 5244,管理账号 admin):
#      curl -fsSL https://github.com/OpenListTeam/OpenList-APT/releases/latest/download/install-apt.sh | bash
#      sudo apt install openlist -y
#      sudo openlist admin set 自定管理密码
#      sudo systemctl enable --now openlist
#   2) 浏览器开 http://127.0.0.1:5244 → admin 登录 → 存储 → 添加:
#      驱动选「阿里云盘 Open」,挂载路径填 /aliyun,ClientID/AppSecret 留空,
#      勾选「使用在线 API」并填 https://api.oplist.org/alicloud/renewapi;
#      刷新令牌:开 https://api.oplist.org 选阿里云盘扫码授权,把 Refresh Token 贴回来。
#   3) rclone config → n 新建远端:名字 alipan,类型 webdav,
#      url 填 http://127.0.0.1:5244/dav,vendor 选 other,
#      user 填 admin,密码填 OpenList 管理密码。
#   4) 试连(能列出阿里云盘顶层目录即通):rclone lsd alipan:aliyun
# 注意:阿里云盘对第三方接口限速,大量小文件很慢——保持 ARCHIVE=yes 打成
#   单个 tar.gz 正好规避;同一云盘账号不要多台机器同时授权使用。
# 备选(不想架桥时):坚果云天然支持 WebDAV,rclone 直连——url 填
#   https://dav.jianguoyun.com/dav/,密码用其网页端生成的「应用密码」。
#
# ---------- Windows 接收端取件 ----------
# 阿里云盘在 Windows 有官方客户端,不用架任何桥:
#   装官方客户端或开网页版 www.alipan.com,登录同一账号,
#   到「玻璃检测数据」文件夹直接下载 tar.gz。
# 解压 tar.gz:Win11 资源管理器右键可直接解压;或命令行 tar -xzf 文件名;或 7-Zip。
# ============================================================
set -euo pipefail

# ======================= 配置区(按需填写) =======================

# 1. 源:大文件夹路径(2026-09-03 拍板做死,如迁移再改这里)
SOURCE_DIR="/home/my_decision/project/front/src/data/furnace"

# 2. 传输方式,三选一(已拍板走云盘,默认 rclone):
#    rclone —— 发到云盘(跨网最省事;需先在本机 rclone config 配好远端,见文件头速查)
#    scp    —— 直发另一台 Windows(备用;对方需开 OpenSSH Server,
#              跨网需 Tailscale / VPN / 公网 IP 之一)
#    none   —— 只收集+打包,不传输(试跑核对,或之后用U盘/网页上传手动搬)
TRANSFER_MODE="rclone"

# 3a. rclone 方式:远端名:路径。
#     alipan  = rclone config 里建的 WebDAV 远端名(见文件头速查第 3 步)
#     aliyun  = OpenList 里给阿里云盘起的挂载路径(速查第 2 步)
#     玻璃检测数据 = 云盘内目标文件夹(不存在会自动建)
RCLONE_DEST="oss:mzy-trainingdata/玻璃检测数据"

# 3b. scp 方式:Windows 接收机信息
SSH_USER="TODO_windows用户名"
SSH_HOST="TODO_对方IP或Tailscale地址"
SSH_PORT="22"
WIN_DEST_DIR="C:/Users/TODO/Desktop/玻璃检测数据"   # 一律用正斜杠 /

# 4. 打包:yes = 打成单个 tar.gz 再传(文件多时更快、云盘更省事)
#          no  = 保持目录结构原样传
ARCHIVE="yes"

# 5. 本机暂存目录(收集结果先落这里,确认传输无误后可删)
STAGING_ROOT="/tmp/glass_grab"

# ================================================================

# 要抓取的 5 个文件(精确文件名;若仪器输出的大小写不同,在此改)
TARGET_FILES=(
  "Diopter_glass.png"
  "diopter_range.txt"
  "Stress_glass.png"
  "Wave_glass.png"
  "wave_map_region.txt"
)

die() { echo "错误:$1" >&2; exit 1; }

[[ -d "$SOURCE_DIR" ]] || die "源文件夹不存在:$SOURCE_DIR(请检查配置区 SOURCE_DIR)"
command -v rsync >/dev/null || die "本机缺 rsync,先执行:sudo apt install rsync"

timestamp=$(date +%Y%m%d_%H%M%S)
staging="$STAGING_ROOT/grab_$timestamp"
mkdir -p "$staging"

echo "== 第 1 步:从 $SOURCE_DIR 收集目标文件 =="
includes=()
for f in "${TARGET_FILES[@]}"; do includes+=(--include="$f"); done
rsync -a --prune-empty-dirs --include='*/' "${includes[@]}" --exclude='*' \
  "$SOURCE_DIR"/ "$staging"/

total=0
for f in "${TARGET_FILES[@]}"; do
  n=$(find "$staging" -type f -name "$f" | wc -l)
  total=$((total + n))
  printf '  %-24s %s 个\n' "$f" "$n"
done
[[ "$total" -gt 0 ]] || die "一个目标文件都没找到,请核对 SOURCE_DIR 与文件名大小写"
echo "  合计 $total 个文件,已按原目录结构汇集到:$staging"

echo "== 第 2 步:核对每个子文件夹是否五件齐全 =="
incomplete=0
while IFS= read -r -d '' d; do
  present=0
  missing=()
  for f in "${TARGET_FILES[@]}"; do
    if [[ -f "$d/$f" ]]; then present=$((present + 1)); else missing+=("$f"); fi
  done
  # 只对「有部分目标文件」的目录报缺;一件都没有的是中间层目录,不算
  if (( present > 0 && present < ${#TARGET_FILES[@]} )); then
    incomplete=$((incomplete + 1))
    echo "  不齐全:${d#"$staging"/} 缺 ${missing[*]}"
  fi
done < <(find "$staging" -type d -print0)
if (( incomplete == 0 )); then
  echo "  全部齐全"
else
  echo "  共 $incomplete 个子文件夹不齐全(已如实列出,文件仍照常收集)"
fi

payload="$staging"
if [[ "$ARCHIVE" == "yes" ]]; then
  echo "== 第 3 步:打包 =="
  archive_file="$STAGING_ROOT/glass_$timestamp.tar.gz"
  tar -czf "$archive_file" -C "$staging" .
  payload="$archive_file"
  echo "  已打包:$archive_file($(du -h "$archive_file" | cut -f1))"
else
  echo "== 第 3 步:跳过打包(ARCHIVE=no) =="
fi

echo "== 第 4 步:传输(方式:$TRANSFER_MODE) =="
case "$TRANSFER_MODE" in
  rclone)
    command -v rclone >/dev/null \
      || die "本机缺 rclone,安装:sudo apt install rclone,再 rclone config 配置云盘远端"
    # 断网续传:rclone copy 幂等,失败后重跑下面这条命令即可(已传完的自动跳过);
    # 注意是重跑 rclone 命令、不是重跑整个脚本——脚本重跑会按新时间戳另起一份。
    rclone_flags=(--progress --transfers 4 --checkers 8 --retries 5)
    if [[ "$ARCHIVE" == "yes" ]]; then
      echo "  上传命令(断网可原样重跑):rclone copy \"$payload\" \"$RCLONE_DEST\""
      rclone copy "$payload" "$RCLONE_DEST" "${rclone_flags[@]}"
    else
      echo "  上传命令(断网可原样重跑):rclone copy \"$staging\" \"$RCLONE_DEST/grab_$timestamp\""
      rclone copy "$staging" "$RCLONE_DEST/grab_$timestamp" "${rclone_flags[@]}"
    fi
    echo "  已上传到云盘:$RCLONE_DEST"
    ;;
  scp)
    echo "  确保 Windows 接收目录存在:$WIN_DEST_DIR"
    ssh -p "$SSH_PORT" "$SSH_USER@$SSH_HOST" \
      "powershell -NoProfile -Command \"New-Item -ItemType Directory -Force -Path '$WIN_DEST_DIR' | Out-Null\""
    if [[ "$ARCHIVE" == "yes" ]]; then
      scp -P "$SSH_PORT" "$payload" "$SSH_USER@$SSH_HOST:$WIN_DEST_DIR/"
    else
      scp -P "$SSH_PORT" -r "$staging" "$SSH_USER@$SSH_HOST:$WIN_DEST_DIR/"
    fi
    echo "  已发送到 $SSH_HOST 的 $WIN_DEST_DIR"
    ;;
  none)
    echo "  不传输。收集结果在:$payload"
    echo "  可用U盘拷走,或到网盘网页手动上传"
    ;;
  *)
    die "TRANSFER_MODE 只能填 rclone / scp / none,当前是:$TRANSFER_MODE"
    ;;
esac

echo "== 完成 =="
echo "暂存目录:$staging(确认接收无误后可整目录删除)"
