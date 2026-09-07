#!/usr/bin/env bash
# ============================================================
# 玻璃检测数据每日增量抓取脚本(Ubuntu 端,配 cron 定时跑)
# 定位:每天把 furnace 大文件夹里新增的 5 类检测文件增量上传到 OSS,
#       云端保持与源一致的目录结构。
# 原理:rclone copy 天然增量——逐个比对云端已有文件(大小+修改时间),
#       只上传新增/变化的;云端就是台账,本地不用记「传过哪些」。
#       某天没跑(关机/断网),下次运行自动补上,无需人工干预。
# 范围:只传最近 MAX_AGE_DAYS 天内生成的文件,部署前的历史存量
#       不上云(2026-09-04 拍板「只传新数据,存量不传」)。
# 用法:手动试跑 bash grab_glass_daily.sh;定时见文件尾「cron 配置」。
# 口径:文件名精确匹配;子文件夹五件不齐如实列出(当天正在生成的
#       文件夹可能暂缺,属正常,次日自动补传)。
# 2026-09-04 建。一次性全量+打包版见同目录 grab_glass_files.sh。
# ============================================================
set -euo pipefail

# ======================= 配置区 =======================

# 源:大文件夹路径(与一次性脚本一致,已拍板做死)
SOURCE_DIR="/home/my_decision/project/front/src/data/furnace"

# 目的:OSS 远端:bucket/云端文件夹(rclone config 里远端名为 oss)
RCLONE_DEST="oss:mzy-trainingdata/玻璃检测数据"

# 日志:每次运行的过程与结果都追加到这里
LOG_FILE="$HOME/glass_grab_daily.log"

# 保护期:忽略最近 N 分钟内刚生成/修改的文件,防止抓到写了一半的;
# 被跳过的文件下一天自动补传
MIN_AGE="10m"

# 只看最近 N 天内生成的文件,更早的存量一律不传(2026-09-04 拍板:
# 部署前的一千多个历史文件不上云)。注意:机器连续停机超过 N 天,
# 停机期间的数据会漏——回来后把这里临时调大(如 30)手动跑一次即可补上。
MAX_AGE_DAYS=7

# ======================================================

# 要抓取的 5 个文件(精确文件名,与一次性脚本保持一致)
TARGET_FILES=(
  "Diopter_glass.png"
  "diopter_range.txt"
  "Stress_glass.png"
  "Wave_glass.png"
  "wave_map_region.txt"
)

die() { echo "错误:$1" >&2; exit 1; }

# 输出去向:终端手动跑时屏幕+日志双写,cron 跑时只进日志
if [ -t 1 ]; then
  exec > >(tee -a "$LOG_FILE") 2>&1
else
  exec >>"$LOG_FILE" 2>&1
fi

# 防重入:上一次还没跑完(比如网络极慢)时,本次直接退出
exec 9>"/tmp/glass_grab_daily.lock"
flock -n 9 || die "上一次抓取仍在进行中,本次跳过(锁:/tmp/glass_grab_daily.lock)"

echo ""
echo "======== $(date '+%Y-%m-%d %H:%M:%S') 每日增量抓取开始 ========"

[[ -d "$SOURCE_DIR" ]] || die "源文件夹不存在:$SOURCE_DIR"
command -v rclone >/dev/null || die "本机缺 rclone"

echo "-- 齐全性核对(仅提示,不拦截;只看最近 $MAX_AGE_DAYS 天有产出的文件夹) --"
name_expr=()
for f in "${TARGET_FILES[@]}"; do name_expr+=(-name "$f" -o); done
unset 'name_expr[${#name_expr[@]}-1]'   # 去掉末尾多余的 -o
incomplete=0
while IFS= read -r -d '' d; do
  # 老文件夹不再天天报缺,与上传范围保持同一口径
  find "$d" -maxdepth 1 -type f \( "${name_expr[@]}" \) -mtime -"$MAX_AGE_DAYS" -print -quit \
    | grep -q . || continue
  present=0
  missing=()
  for f in "${TARGET_FILES[@]}"; do
    if [[ -f "$d/$f" ]]; then present=$((present + 1)); else missing+=("$f"); fi
  done
  # 只对「有部分目标文件」的目录报缺;一件都没有的是中间层目录,不算
  if (( present > 0 && present < ${#TARGET_FILES[@]} )); then
    incomplete=$((incomplete + 1))
    echo "  不齐全:${d#"$SOURCE_DIR"/} 缺 ${missing[*]}"
  fi
done < <(find "$SOURCE_DIR" -type d -print0)
(( incomplete == 0 )) && echo "  全部齐全" || echo "  共 $incomplete 个子文件夹不齐全(当天生成中的次日自动补齐)"

echo "-- 增量上传到 $RCLONE_DEST --"
filters=()
for f in "${TARGET_FILES[@]}"; do filters+=(--include "$f"); done
# --include 之外的一律排除;-v 会把本次实际上传了哪些文件逐条写进日志
# --fast-list:对 OSS 一次拉全量清单代替逐文件夹询问,子文件夹多时明显更快
rclone copy "$SOURCE_DIR" "$RCLONE_DEST" \
  "${filters[@]}" --exclude '*' \
  --min-age "$MIN_AGE" --max-age "${MAX_AGE_DAYS}d" \
  -v --stats 0 --fast-list \
  --transfers 8 --checkers 16 --retries 5

echo "======== $(date '+%Y-%m-%d %H:%M:%S') 本次抓取完成 ========"

# ============================================================
# cron 配置(只做一次):终端执行 crontab -e,在末尾加一行——
#   30 20 * * * bash /home/my_decision/grab_glass_daily.sh
# 表示每天 20:30 自动跑一次(时间自选,挑机器肯定开着、仪器
# 不在密集出数的时段)。crontab -l 可查看已生效的定时任务。
# 机器当天没开机则当天不跑,次日运行时自动把积压的补传上去。
# 查看运行记录:tail -n 50 ~/glass_grab_daily.log
# ============================================================
