#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# macos_extract_key.sh — macOS 微信 4.x（含 4.1.x / 4.2.x）纯文字聊天记录一键提取脚本
#
# 核心原理:
#   基于开源项目 chatlog-keeper 的「私有调试副本 + 启动期密钥捕获」(--method active)
#   - 不修改 /Applications/WeChat.app 原程序
#   - 不需要 sudo 管理员权限，也不需要关闭 macOS SIP
#   - 全程本机离线解密，并自动按单聊/群聊拆分为 .txt 纯文本文件
#
# 用法:
#   ./macos_extract_key.sh check                 # 只读环境自检（不修改任何文件）
#   ./macos_extract_key.sh key                   # 提取并缓存数据库密钥
#   ./macos_extract_key.sh export --days 36500   # 导出 JSON/HTML 并自动拆分为 TXT
#   ./macos_extract_key.sh all --days 36500      # 自检 + 取密钥 + 导出 + 拆分 TXT 一条龙
#   ./macos_extract_key.sh clean                 # 清理临时调试副本、源码缓存与本机缓存密钥
# ---------------------------------------------------------------------------
set -euo pipefail

readonly SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly TOOL_NAME="chatlog-keeper"
readonly SRC_ZIP_URL="https://github.com/labazhou2024/chatlog-keeper/archive/refs/heads/main.zip"
readonly TEAM_ID="5A4RE8SF68"
readonly APP_ID="${TEAM_ID}.com.tencent.xinWeChat"
readonly WECHAT_APP="/Applications/WeChat.app"
readonly DEFAULT_DATA_ROOT="${HOME}/Library/Containers/com.tencent.xinWeChat/Data/Documents/xwechat_files"

WORKDIR="${HOME}/wx-macos-work"
DATA_ROOT=""
ACCOUNT=""
OUT_DIR=""
DAYS="36500"
PYTHON_BIN="/usr/bin/python3"
ASSUME_YES=0

C_G=$'\033[32m'; C_Y=$'\033[33m'; C_R=$'\033[31m'; C_B=$'\033[1m'; C_0=$'\033[0m'
[[ -t 1 ]] || { C_G=""; C_Y=""; C_R=""; C_B=""; C_0=""; }

log()  { printf '%s==>%s %s\n' "$C_B" "$C_0" "$*"; }
ok()   { printf '%s  ok%s %s\n' "$C_G" "$C_0" "$*"; }
warn() { printf '%s warn%s %s\n' "$C_Y" "$C_0" "$*" >&2; }
die()  { printf '%s fail%s %s\n' "$C_R" "$C_0" "$*" >&2; exit 1; }

usage() { sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }

CMD=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    check|key|export|all|clean) CMD="$1"; shift ;;
    --data-root) DATA_ROOT="${2:-}"; shift 2 ;;
    --account)   ACCOUNT="${2:-}"; shift 2 ;;
    --out)       OUT_DIR="${2:-}"; shift 2 ;;
    --days)      DAYS="${2:-}"; shift 2 ;;
    --workdir)   WORKDIR="${2:-}"; shift 2 ;;
    --python)    PYTHON_BIN="${2:-}"; shift 2 ;;
    --yes|-y)    ASSUME_YES=1; shift ;;
    -h|--help)   usage 0 ;;
    *) die "未知参数: $1（使用 --help 查看说明）" ;;
  esac
done
[[ -n "$CMD" ]] || usage 1
[[ "$(uname -s)" == "Darwin" ]] || die "本脚本仅支持 macOS"

DATA_ROOT="${DATA_ROOT:-$DEFAULT_DATA_ROOT}"
OUT_DIR="${OUT_DIR:-${WORKDIR}/export}"
SRC_DIR="${WORKDIR}/${TOOL_NAME}-main"
VENV="${WORKDIR}/venv"
PY="${VENV}/bin/python"

need_cmd() { command -v "$1" >/dev/null 2>&1 || die "缺少命令: $1"; }

app_version() {
  local short build
  short=$(defaults read "${WECHAT_APP}/Contents/Info.plist" CFBundleShortVersionString 2>/dev/null) \
    || die "无法读取微信版本，请确认 ${WECHAT_APP} 已安装"
  build=$(defaults read "${WECHAT_APP}/Contents/Info.plist" CFBundleVersion 2>/dev/null) \
    || die "无法读取 CFBundleVersion"
  printf '%s %s\n' "$short" "$build"
}

wechat_running() { pgrep -x WeChat >/dev/null 2>&1; }

check_app_signature() {
  local out id
  out=$(codesign -dv --verbose=4 "$WECHAT_APP" 2>&1 || true)
  id=$(printf '%s\n' "$out" | sed -n 's/^Identifier=//p' | head -1)
  [[ "$id" == "com.tencent.xinWeChat" ]] || die "微信签名标识异常: ${id:-<空>}"
  ok "微信官方签名校验通过"
}

check_entitlements() {
  local tmp
  tmp=$(mktemp -t wxent)
  codesign -d --entitlements :- --xml "$WECHAT_APP" 2>/dev/null | sed -n '/<?xml/,$p' > "$tmp" || true
  [[ -s "$tmp" ]] || { rm -f "$tmp"; die "无法读取微信 entitlement"; }
  if ! "${PYTHON_BIN:-python3}" - "$tmp" "$APP_ID" "$TEAM_ID" <<'PY'
import plistlib, sys
path, app_id, team = sys.argv[1], sys.argv[2], sys.argv[3]
e = plistlib.loads(open(path, "rb").read())
problems = []
if e.get("com.apple.application-identifier") != app_id:
    problems.append("application-identifier 不匹配")
if e.get("com.apple.security.app-sandbox") is not True:
    problems.append("缺少 app-sandbox=true")
if e.get("com.apple.security.application-groups") != [app_id]:
    problems.append("application-groups 不匹配")
t = e.get("com.apple.developer.team-identifier")
if t is not None and t != team:
    problems.append("team-identifier 不匹配")
bad = [k for k in e if k.startswith(("com.apple.private.", "com.apple.developer.")) and k != "com.apple.developer.team-identifier"]
bad += [k for k in e if "keychain" in k.lower()]
if bad:
    problems.append("包含未支持的受限声明: " + ", ".join(sorted(bad)))
if problems:
    for p in problems:
        print("  - " + p)
    sys.exit(1)
PY
  then
    rm -f "$tmp"
    die "微信 entitlement 结构不满足安全副本放行条件"
  fi
  rm -f "$tmp"
  ok "entitlement 结构匹配"
}

check_data_root() {
  [[ -d "$DATA_ROOT" ]] || die "未找到微信数据目录: $DATA_ROOT"
  local accounts
  accounts=$(for d in "$DATA_ROOT"/*/; do [[ -d "${d}db_storage" ]] && basename "$d"; done | sort)
  [[ -n "$accounts" ]] || die "在 $DATA_ROOT 下未找到已登录的账号目录"
  if [[ -z "$ACCOUNT" ]]; then
    local n; n=$(printf '%s\n' "$accounts" | wc -l | tr -d ' ')
    if [[ "$n" -eq 1 ]]; then
      ACCOUNT="$accounts"
      ok "已自动识别唯一账号目录"
    else
      warn "检测到多个账号目录，请使用 --account <目录名> 指定其中一个"
      die "缺少 --account 参数"
    fi
  else
    printf '%s\n' "$accounts" | grep -qx "$ACCOUNT" || die "指定的账号目录不存在于 $DATA_ROOT"
    ok "已定位指定账号目录"
  fi
  local dbs; dbs=$(find "${DATA_ROOT}/${ACCOUNT}/db_storage" -name '*.db' 2>/dev/null | wc -l | tr -d ' ')
  [[ "${dbs:-0}" -gt 0 ]] || die "db_storage 下未找到加密数据库文件"
  ok "检测到加密数据库数量: ${dbs}"
}

check_clt() {
  clang --version >/dev/null 2>&1 || die "未检测到 clang，请先运行 xcode-select --install"
  ok "clang: $(clang --version | head -1)"
}

do_check() {
  log "环境只读自检（不修改任何文件）"
  check_clt
  local v; v=$(app_version); ok "微信版本: $v"
  check_app_signature
  check_entitlements
  check_data_root
  wechat_running && warn "微信正在运行（提取密钥前需正常退出微信）" || ok "微信当前未运行"
  log "自检通过"
}

ensure_source() {
  if [[ -f "${SRC_DIR}/chatlog_keeper/cli.py" ]]; then return; fi
  need_cmd curl; need_cmd unzip
  mkdir -p "$WORKDIR"
  local zip="${WORKDIR}/ck-main.zip"
  log "下载 chatlog-keeper 源码..."
  curl -fL --max-time 180 --retry 2 -o "$zip" "$SRC_ZIP_URL"
  unzip -q -o "$zip" -d "$WORKDIR"
  [[ -d "$SRC_DIR" ]] || die "解压源码失败"
  ok "源码准备就绪"
}

patch_whitelist() {
  local v build target="${SRC_DIR}/chatlog_keeper/macos_debug_app.py"
  read -r v build <<<"$(app_version)"
  [[ -f "$target" ]] || die "未找到 $target"
  "$PYTHON_BIN" - "$target" "$v" "$build" <<'PY'
import re, sys
path, ver, build = sys.argv[1], sys.argv[2], sys.argv[3]
src = open(path, encoding="utf-8").read()
pair_re = re.compile(r'\(\s*["\']%s["\']\s*,\s*["\']%s["\']\s*\)' % (re.escape(ver), re.escape(build)))
if pair_re.search(src):
    sys.exit(0)
if "_WECHAT_AD_HOC_POLICIES" in src:
    new_line = f'    ("{ver}", "{build}"): _WeChatAdHocPolicy(True, True),\n'
    matches = list(re.finditer(r'^\s*\("[^"]+",\s*"[^"]+"\):\s*_WeChatAdHocPolicy\([^\n]*\),\n', src, re.M))
    if not matches:
        sys.exit(1)
    last = matches[-1]
    src = src[:last.end()] + new_line + src[last.end():]
    open(path, "w", encoding="utf-8").write(src)
PY
  ok "已适配当前微信版本白名单: $v ($build)"
}

ensure_venv() {
  if [[ ! -x "$PY" ]]; then
    log "创建 Python 虚拟环境: $VENV"
    "$PYTHON_BIN" -m venv "$VENV"
  fi
  if ! "$PY" -c 'import Crypto, numpy, zstandard' >/dev/null 2>&1; then
    log "安装本地解密依赖 (pycryptodome / numpy / zstandard)..."
    env -u HTTP_PROXY -u HTTPS_PROXY -u http_proxy -u https_proxy -u ALL_PROXY -u all_proxy \
      "$VENV/bin/pip" install -q --disable-pip-version-check \
      -i "${PIP_INDEX_URL:-https://pypi.tuna.tsinghua.edu.cn/simple}" \
      pycryptodome numpy zstandard
  fi
  ok "Python 运行环境就绪"
}

ck() { ( cd "$SRC_DIR" && "$PY" -m chatlog_keeper.cli "$@" ); }

key_cached() {
  local out
  out=$(ck probe 2>/dev/null || true)
  printf '%s' "$out" | "$PY" -c '
import json, sys
try: d = json.load(sys.stdin)["wechat"]
except Exception: sys.exit(2)
sys.exit(0 if d.get("available") and d.get("needs_key") is False else 1)' 2>/dev/null
}

do_key() {
  ensure_source
  ensure_venv
  check_entitlements
  patch_whitelist

  if key_cached; then
    ok "检测到已缓存的可用密钥，跳过重复提取"
    return 0
  fi

  if wechat_running; then
    if [[ "$ASSUME_YES" -eq 0 ]]; then
      warn "提取密钥需要先正常退出当前运行的微信"
      read -r -p "是否现在退出微信？[y/N] " ans
      [[ "$ans" =~ ^[Yy]$ ]] || die "用户已取消"
    fi
    osascript -e 'tell application "WeChat" to quit' >/dev/null 2>&1 || true
    for _ in $(seq 1 20); do wechat_running || break; sleep 1; done
    wechat_running && die "微信仍在运行，请先从菜单手动退出微信"
  fi

  log "启动临时私有副本提取密钥（如弹出 macOS「访问其他 App 的数据」请点击允许，并在弹出的微信窗口点击进入微信）..."
  local out
  if ! out=$(ck extract-key --source wechat --method active --data-root "$DATA_ROOT" 2>&1); then
    printf '%s\n' "$out" >&2
    die "密钥提取未完成（若刚点完系统权限弹窗，直接重新运行一次即可）"
  fi
  printf '%s\n' "$out" | "$PY" -c '
import json, sys
raw = sys.stdin.read()
start = raw.find("{")
d = json.loads(raw[start:]) if start >= 0 else {}
if not d.get("ok"):
    print(raw[:400]); sys.exit(1)
' || die "密钥校验未通过"
  ok "数据库密钥提取成功并已缓存在本机"
}

do_export() {
  ensure_source
  ensure_venv
  check_data_root
  mkdir -p "$OUT_DIR"
  log "正在解密并导出最近 ${DAYS} 天的聊天记录 → $OUT_DIR"
  ck wechat --days "$DAYS" --out "$OUT_DIR" --data-root "$DATA_ROOT" --account "$ACCOUNT" >/dev/null
  [[ -f "${OUT_DIR}/wechat_messages.json" ]] || die "未生成 wechat_messages.json"
  ok "JSON / HTML 导出完成"

  if [[ -f "${SCRIPT_DIR}/export_to_txt.py" ]]; then
    log "正在按单聊/群聊拆分为 .txt 纯文本聊天记录..."
    "$PY" "${SCRIPT_DIR}/export_to_txt.py" --json "${OUT_DIR}/wechat_messages.json" --out "$OUT_DIR"
  fi
}

do_clean() {
  log "清理临时调试副本、缓存密钥及构建环境..."
  rm -rf "${HOME}/Library/Application Support/chatlog-keeper" \
         "${WORKDIR}/ck-main.zip" \
         "${SRC_DIR}" \
         "${VENV}"
  ok "清理完成（已保留导出结果目录: ${OUT_DIR}）"
}

case "$CMD" in
  check)  do_check ;;
  key)    do_key ;;
  export) do_export ;;
  clean)  do_clean ;;
  all)
    do_check
    do_key
    do_export
    ;;
esac
