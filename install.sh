#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
AGENTS="auto"
HOME_OVERRIDE=""
LANG_MODE="auto"
DRY_RUN=0
KEEP_SYNC_MANAGED=0
HAD_FAILURE=0
SHOW_HELP=0

resolve_ui_lang() {
  local raw
  raw="$(printf '%s' "$1" | tr '[:upper:]' '[:lower:]')"
  case "$raw" in
    ""|auto)
      local loc
      loc="$(printf '%s' "${LC_ALL:-${LC_MESSAGES:-${LANG:-}}}" | tr '[:upper:]' '[:lower:]')"
      case "$loc" in
        zh*) UI_LANG="zh" ;;
        *) UI_LANG="en" ;;
      esac
      ;;
    en|en-*|en_*) UI_LANG="en" ;;
    zh|zh-*|zh_*) UI_LANG="zh" ;;
    *)
      echo "[ERROR] Invalid --lang value: '$1' (expected: auto, en, zh)" >&2
      exit 2
      ;;
  esac
}

msg() {
  if [ "$UI_LANG" = "en" ]; then
    printf '%s' "$2"
  else
    printf '%s' "$1"
  fi
}

usage() {
  if [ "$UI_LANG" = "en" ]; then
    cat <<'EOF'
engineering-habits-kit -- macOS / Linux / Git Bash Installer Usage:
  bash install.sh [options]

Options:
  --lang auto|en|zh            UI language and core rules file (auto=locale, en=AGENTS.core.en.md, zh=AGENTS.core.md)
  --dry-run                    Read-only preview of detected agents and target paths (no file changes)
  --agents auto|all|codex,...  Target agents (default: auto; rules defined in agents-map.json)
  --home <path>                Override target user home directory
  --keep-sync-managed          Skip files managed by external sync.py markers instead of replacing
  -h, --help                   Show this help message
EOF
  else
    cat <<'EOF'
工程纪律与排障技能套件 —— macOS / Linux / Git Bash 安装器用法：
  bash install.sh [参数]

常用参数：
  --lang auto|en|zh            输出语言与写入的核心规则版本（auto=按系统区域，en=英文规则，zh=中文规则）
  --dry-run                    仅预览探测结果与拟写入路径，不修改文件
  --agents auto|all|codex,...  指定目标 Agent（默认 auto，规则见 agents-map.json）
  --home <路径>                覆盖默认目标用户主目录
  --keep-sync-managed          保留外部 sync.py 托管块不覆盖（默认扫出所有旧规则并完全覆盖）
  -h, --help                   显示帮助
EOF
  fi
}

require_value() {
  local opt="$1"
  local remaining="$2"
  if [ "$remaining" -lt 2 ]; then
    echo "[ERROR] Missing value for $opt / 参数 $opt 缺少取值。" >&2
    exit 2
  fi
}

while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRY_RUN=1; shift ;;
    --agents) require_value "$1" "$#"; AGENTS="$2"; shift 2 ;;
    --home) require_value "$1" "$#"; HOME_OVERRIDE="$2"; shift 2 ;;
    --lang) require_value "$1" "$#"; LANG_MODE="$2"; shift 2 ;;
    --keep-sync-managed) KEEP_SYNC_MANAGED=1; shift ;;
    -h|--help) SHOW_HELP=1; shift ;;
    *) echo "[ERROR] Unknown argument: $1 (use --help) / 无法识别的参数: $1" >&2; exit 2 ;;
  esac
done

UI_LANG="en"
resolve_ui_lang "$LANG_MODE"

if [ "$SHOW_HELP" -eq 1 ]; then
  usage
  exit 0
fi

TARGET_HOME="${HOME_OVERRIDE:-$HOME}"
TS="$(date +%Y%m%d-%H%M%S)_$$"
BACKUP_ROOT="$TARGET_HOME/.ai-habits-kit/backup/$TS"
if [ "$UI_LANG" = "en" ]; then
  CORE_RULE_REL="standalone-rules/AGENTS.core.en.md"
else
  CORE_RULE_REL="standalone-rules/AGENTS.core.md"
fi
CORE_RULE_FILE="$REPO_ROOT/$CORE_RULE_REL"
if [ ! -f "$CORE_RULE_FILE" ]; then
  echo "$(msg "[错误] 缺少核心规则文件: $CORE_RULE_FILE" "[ERROR] Missing core rules file: $CORE_RULE_FILE")" >&2
  exit 1
fi
AGENTS_MAP_FILE="$REPO_ROOT/agents-map.json"
VERSION_FILE="$REPO_ROOT/VERSION"
SKILLS_SRC="$REPO_ROOT/skills"
MANAGED_MARKER_RE='CORE-RULES-SYNC-BEGIN|BEGIN:[[:space:]]*engineering-habits|BEGIN:[[:space:]]*ai-habits|AI-HABITS(-RULES)?-BEGIN|rules-sync-begin|managed-by-sync|由 sync\.py 生成|由 sync\.py 维护'
CORE_COMMITTED=0
ROLLBACK_FAILED=0
ROLLBACK_REPORTED=0
TX_LOG_FILE=""
TX_SEP=$'\x1f'

shell_quote_single() {
  local s="$1"
  local out="'"
  local i=0 ch=""
  while [ "$i" -lt "${#s}" ]; do
    ch="${s:$i:1}"
    if [ "$ch" = "'" ]; then
      out="${out}'\\''"
    else
      out="${out}${ch}"
    fi
    i=$((i + 1))
  done
  printf '%s' "${out}'"
}

normalize_link_target() {
  local link_path="$1"
  local raw_target="$2"
  if [ -z "$raw_target" ]; then
    return 1
  fi
  local clean_raw="${raw_target//\\//}"
  local combined=""
  local prefix=""
  if [[ "$clean_raw" =~ ^[A-Za-z]:/ ]]; then
    prefix="${clean_raw:0:3}"
    combined="${clean_raw:3}"
  elif [[ "$clean_raw" == //* && "$clean_raw" != ///* ]]; then
    prefix="//"
    combined="${clean_raw:2}"
  elif [[ "$clean_raw" == /* ]]; then
    prefix="/"
    combined="${clean_raw:1}"
  else
    local parent_dir
    parent_dir="$(cd "$(dirname "$link_path")" && pwd -P)" || return 1
    local clean_parent="${parent_dir//\\//}"
    if [[ "$clean_parent" =~ ^[A-Za-z]:/ ]]; then
      prefix="${clean_parent:0:3}"
      combined="${clean_parent:3}/${clean_raw}"
    elif [[ "$clean_parent" == //* && "$clean_parent" != ///* ]]; then
      prefix="//"
      combined="${clean_parent:2}/${clean_raw}"
    else
      prefix="/"
      combined="${clean_parent#/}/${clean_raw}"
    fi
  fi

  local IFS='/'
  local parts=()
  read -r -a parts <<< "$combined"
  local stack=()
  local seg
  if [ ${#parts[@]} -gt 0 ]; then
    for seg in "${parts[@]}"; do
      if [ -z "$seg" ] || [ "$seg" = "." ]; then
        continue
      elif [ "$seg" = ".." ]; then
        if [ ${#stack[@]} -gt 0 ]; then
          unset "stack[$(( ${#stack[@]} - 1 ))]"
          if [ ${#stack[@]} -gt 0 ]; then
            stack=("${stack[@]}")
          else
            stack=()
          fi
        fi
      else
        stack+=("$seg")
      fi
    done
  fi

  local joined=""
  local idx=0
  if [ ${#stack[@]} -gt 0 ]; then
    for seg in "${stack[@]}"; do
      if [ "$idx" -eq 0 ]; then
        joined="$seg"
      else
        joined="${joined}/${seg}"
      fi
      idx=$((idx + 1))
    done
  fi
  printf '%s%s\n' "$prefix" "$joined"
}

create_symlink_strict() {
  local target="$1"
  local dst="$2"
  case "${OSTYPE:-}" in
    msys*|cygwin*|mingw*)
      MSYS="winsymlinks:nativestrict${MSYS:+ $MSYS}" ln -s "$target" "$dst"
      ;;
    *)
      ln -s "$target" "$dst"
      ;;
  esac
}

restore_reparse_link() {
  local dst="$1"
  local link_target="$2"
  local q_tgt q_dst
  q_tgt="$(shell_quote_single "$link_target")"
  q_dst="$(shell_quote_single "$dst")"
  if ! safe_remove_target "$dst"; then
    ROLLBACK_FAILED=1
    echo "[回滚错误] 无法清理新目录以恢复原符号链接 (SymbolicLink): $dst -> $link_target" >&2
    echo "[手工恢复命令] 原链接目标路径: $link_target | 请在具备相应权限的终端执行: rm -rf $q_dst && ln -s $q_tgt $q_dst" >&2
    return 1
  fi
  local parent_dir ln_err=""
  parent_dir="$(dirname "$dst")"
  if ! mkdir -p "$parent_dir" 2>/dev/null || ! ln_err="$(create_symlink_strict "$link_target" "$dst" 2>&1)" || [ ! -L "$dst" ]; then
    ROLLBACK_FAILED=1
    safe_remove_target "$dst" 2>/dev/null || true
    echo "[回滚错误] 无法自动重建原符号链接 (SymbolicLink): $dst -> $link_target${ln_err:+ ($ln_err)}" >&2
    echo "[手工恢复命令] 原链接目标路径: $link_target | 请在具备相应权限的终端执行: ln -s $q_tgt $q_dst" >&2
    return 1
  fi
  return 0
}

tx_record() {
  [ -n "$TX_LOG_FILE" ] || return 0
  local kind="$1"
  local dst="$2"
  local bak="${3:-}"
  printf '%s%s%s%s%s\n' "$kind" "$TX_SEP" "$dst" "$TX_SEP" "$bak" >> "$TX_LOG_FILE"
}

tx_rollback() {
  if [ ! -n "$TX_LOG_FILE" ] || [ ! -f "$TX_LOG_FILE" ] || [ ! -s "$TX_LOG_FILE" ]; then
    if [ "$ROLLBACK_FAILED" -ne 0 ] && [ "$ROLLBACK_REPORTED" -eq 0 ]; then
      ROLLBACK_REPORTED=1
      echo "[回滚失败] 存在符号链接或备份未能自动恢复，请执行上方输出的手工恢复命令！" >&2
      return 1
    fi
    return 0
  fi
  echo "[事务回滚] 核心安装未完成，正在逆序回滚改动..." >&2
  local lines=()
  while IFS= read -r ln; do
    [ -n "$ln" ] && lines+=("$ln")
  done < "$TX_LOG_FILE"
  local i=$(( ${#lines[@]} - 1 ))
  while [ "$i" -ge 0 ]; do
    local kind="" dst="" bak=""
    IFS="$TX_SEP" read -r kind dst bak <<< "${lines[$i]}"
    case "$kind" in
      restore_link)
        if ! restore_reparse_link "$dst" "$bak"; then
          ROLLBACK_FAILED=1
        fi
        ;;
      restore_dir)
        if ! safe_remove_target "$dst"; then
          ROLLBACK_FAILED=1
          echo "[回滚错误] 清理目录失败: $dst" >&2
        elif [ -n "$bak" ] && [ -d "$bak" ]; then
          if ! mkdir -p "$(dirname "$dst")" || ! mv "$bak" "$dst"; then
            ROLLBACK_FAILED=1
            echo "[回滚错误] 还原目录失败: $dst (备份位于: $bak)" >&2
          fi
        fi
        ;;
      restore_file)
        if [ -L "$dst" ] || [ -d "$dst" ]; then
          if ! safe_remove_target "$dst"; then
            ROLLBACK_FAILED=1
          fi
        fi
        if [ -n "$bak" ] && [ -f "$bak" ]; then
          if ! mkdir -p "$(dirname "$dst")" || ! cp -p "$bak" "$dst"; then
            ROLLBACK_FAILED=1
            echo "[回滚错误] 还原文件失败: $dst (备份位于: $bak)" >&2
          fi
        fi
        ;;
      remove_new)
        if ! safe_remove_target "$dst"; then
          ROLLBACK_FAILED=1
          echo "[回滚错误] 清理新建项失败: $dst" >&2
        fi
        ;;
      remove_empty_dir)
        [ -d "$dst" ] && [ ! -L "$dst" ] && rmdir "$dst" 2>/dev/null || true
        ;;
    esac
    i=$((i - 1))
  done
  : > "$TX_LOG_FILE"
  if [ "$ROLLBACK_FAILED" -ne 0 ]; then
    if [ "$ROLLBACK_REPORTED" -eq 0 ]; then
      ROLLBACK_REPORTED=1
      echo "[回滚失败] 事务回滚存在未恢复项，请执行上方输出的手工恢复命令！" >&2
    fi
    return 1
  fi
  return 0
}

cleanup_tx() {
  local rc=$?
  if [ "$rc" -ne 0 ] && [ "$CORE_COMMITTED" -eq 0 ] && [ "$DRY_RUN" -eq 0 ]; then
    if ! tx_rollback; then
      ROLLBACK_FAILED=1
    fi
  fi
  if [ -n "$TX_LOG_FILE" ]; then
    rm -f "$TX_LOG_FILE"
  fi
  if [ "$ROLLBACK_FAILED" -ne 0 ]; then
    if [ "$ROLLBACK_REPORTED" -eq 0 ]; then
      ROLLBACK_REPORTED=1
      echo "[回滚失败] 存在符号链接或备份未能自动恢复，请执行上方输出的手工恢复命令！" >&2
    fi
    if [ "$rc" -eq 0 ] || [ "$rc" -eq 1 ]; then
      rc=2
    fi
  fi
  exit "$rc"
}
trap cleanup_tx EXIT

if [ ! -f "$CORE_RULE_FILE" ] || [ ! -f "$AGENTS_MAP_FILE" ] || [ ! -d "$SKILLS_SRC" ]; then
  echo "[错误] 仓库文件不完整，请在仓库根目录执行本脚本。" >&2
  exit 1
fi

PY_BIN=""
for cand in python3 python; do
  if command -v "$cand" >/dev/null 2>&1 && "$cand" -c "import sys" >/dev/null 2>&1; then
    PY_BIN="$(command -v "$cand")"
    break
  fi
done
PY_LABEL="${PY_BIN:+$(basename "$PY_BIN")}"
PY_LABEL="${PY_LABEL:-python3}"

APP_VER="2.3.0"
if [ -f "$VERSION_FILE" ]; then
  APP_VER="$(tr -d '[:space:]' < "$VERSION_FILE")"
fi
echo "$(msg "=== 工程纪律与排障技能套件安装报告 (v${APP_VER}) ===" "=== engineering-habits-kit Installer Report (v${APP_VER}) ===")"
MODE_TXT="$([ "$DRY_RUN" -eq 1 ] && msg 'DryRun 只读预览' 'DryRun (read-only)' || msg '执行安装' 'Install')"
echo "$(msg "模式: ${MODE_TXT} | 语言: ${UI_LANG} (${CORE_RULE_REL}) | 目标主目录: ${TARGET_HOME}" "Mode: ${MODE_TXT} | Lang: ${UI_LANG} (${CORE_RULE_REL}) | Target Home: ${TARGET_HOME}")"

# 解析 agents-map.json 并按真实标志路径 / 可执行命令 / 非空目录严格探测
SELECTED_ROWS=()
if [ -n "$PY_BIN" ]; then
  while IFS= read -r line; do
    line="${line%$'\r'}"
    [ -n "$line" ] && SELECTED_ROWS+=("$line")
  done < <("$PY_BIN" - "$AGENTS_MAP_FILE" "$TARGET_HOME" "$AGENTS" "$HOME_OVERRIDE" "$UI_LANG" <<'PYEOF'
import json, os, shutil, sys

map_path, target_home, agents_arg, home_override, ui_lang = sys.argv[1:6]
is_en = ui_lang == "en"
data = json.load(open(map_path, "r", encoding="utf-8"))
want = [x.strip().lower() for x in agents_arg.split(",") if x.strip()] or ["auto"]

def resolve_base(d):
    env_k = d.get("envHome") or ""
    if env_k and not home_override and os.environ.get(env_k):
        return os.environ[env_k]
    if d.get("defaultHome"):
        return os.path.join(target_home, d["defaultHome"])
    return target_home

def detect_reason(d, base):
    for rp in d.get("probePaths") or []:
        full = os.path.join(base, rp)
        if os.path.exists(full):
            if os.path.isdir(full):
                try:
                    if not any(os.scandir(full)):
                        continue
                except OSError:
                    continue
            return f"probe path: {full}" if is_en else f"标志路径: {full}"
    if not home_override:
        for cmd in d.get("probeCmds") or []:
            hit = shutil.which(cmd)
            if hit:
                return f"command: {hit}" if is_en else f"命令: {hit}"
    nd = d.get("probeNonEmptyDir") or ""
    if nd:
        full_d = os.path.join(base, nd)
        if os.path.isdir(full_d):
            try:
                if any(os.scandir(full_d)):
                    return f"non-empty dir: {full_d}" if is_en else f"非空目录: {full_d}"
            except OSError:
                pass
    return ""

for d in data.get("agents") or []:
    aid = str(d["id"])
    base = resolve_base(d)
    rule_p = os.path.join(base, d["rulePath"])
    skill_p = os.path.join(base, d["skillDir"])
    reason = detect_reason(d, base)
    if "all" in want or aid in want:
        default_why = "explicitly selected" if is_en else "用户显式指定"
        why = (reason or default_why).replace("\t", " ")
        print(f"{aid}\t{d['name']}\t{d['ruleKind']}\t{rule_p}\t{skill_p}\t{why}")
    elif "auto" in want and reason:
        print(f"{aid}\t{d['name']}\t{d['ruleKind']}\t{rule_p}\t{skill_p}\t{reason.replace(chr(9), ' ')}")
PYEOF
  )
else
  echo "[提示] 未检测到可用 Python，跳过自动探测；仅向通用目录 ~/.agents/skills 部署 Skill。"
fi

echo "$(msg "探测结果（目标 ${#SELECTED_ROWS[@]} 个）:" "Detected targets (${#SELECTED_ROWS[@]}):")"
if [ ${#SELECTED_ROWS[@]} -eq 0 ]; then
  echo "$(msg "  未自动探测到满足标志条件的已安装 Agent；仅向通用目录 ~/.agents/skills/ 部署 Skill。" "  No installed agent matched probe markers; deploying skills only to ~/.agents/skills/.")"
else
  for row in "${SELECTED_ROWS[@]}"; do
    IFS=$'\t' read -r aid aname akind arule askill areason <<< "$row"
    echo "  - $aid ($aname) [$areason]"
  done
fi

if [ "$DRY_RUN" -eq 1 ]; then
  echo "$(msg "[预览] 将同步通用技能目录: $TARGET_HOME/.agents/skills" "[PREVIEW] Common skills dir: $TARGET_HOME/.agents/skills")"
  for row in "${SELECTED_ROWS[@]}"; do
    IFS=$'\t' read -r aid aname akind arule askill areason <<< "$row"
    echo "$(msg "[预览] $aid -> 规则: $arule | 技能: $askill" "[PREVIEW] $aid -> Rule: $arule | Skills: $askill")"
    if [ -n "$PY_BIN" ]; then
      "$PY_BIN" - "$arule" "$KEEP_SYNC_MANAGED" "$UI_LANG" <<'PYEOF'
import os, re, sys
rule_p, keep_sync, ui_lang = sys.argv[1], sys.argv[2] == "1", sys.argv[3]
is_en = ui_lang == "en"
MARKER_RE = re.compile(r"CORE-RULES-SYNC-BEGIN|BEGIN:\s*engineering-habits|BEGIN:\s*ai-habits|AI-HABITS(?:-RULES)?-BEGIN|rules-sync-begin|managed-by-sync|由 sync\.py 生成|由 sync\.py 维护", re.I)
LEGACY_NAME_RE = re.compile(r"^(?:00-machine-rules|00-core-rules|00-ai-habits|00-habits|ai-habits.*|engineering-habits.*|core-rules.*|rules-sync.*)\.(?:md|mdc)$", re.I)
if os.path.isfile(rule_p):
    txt = open(rule_p, "r", encoding="utf-8", errors="replace").read()
    if MARKER_RE.search(txt):
        if is_en:
            lbl = "skip (--keep-sync-managed)" if keep_sync else "strip legacy rule blocks and write single updated block"
            print(f"[PREVIEW:legacy] {lbl}: {rule_p}")
        else:
            lbl = "跳过（--keep-sync-managed）" if keep_sync else "拟剥离所有旧规则块并覆盖写入唯一新块"
            print(f"[预览·旧规则] {lbl}: {rule_p}")
d = os.path.dirname(rule_p)
if os.path.isdir(d):
    cur_abs = os.path.abspath(rule_p)
    for fn in sorted(os.listdir(d)):
        if not fn.lower().endswith((".md", ".mdc")):
            continue
        fp = os.path.join(d, fn)
        if not os.path.isfile(fp) or os.path.abspath(fp) == cur_abs:
            continue
        by_name = bool(LEGACY_NAME_RE.match(fn))
        by_marker = False
        if not by_name:
            try:
                by_marker = bool(MARKER_RE.search(open(fp, "r", encoding="utf-8", errors="replace").read()))
            except Exception:
                pass
        if by_name or by_marker:
            if is_en:
                why = "legacy name+marker" if (by_name and by_marker) else ("legacy marker" if by_marker else "legacy filename")
                print(f"[PREVIEW:cleanup] ({why}) {fp}")
            else:
                why = "旧文件名+旧标记" if (by_name and by_marker) else ("旧规则标记" if by_marker else "旧规则文件名")
                print(f"[预览·拟清理旧规则文件] ({why}) {fp}")
PYEOF
    fi
  done
  exit 0
fi

TX_LOG_FILE="$(mktemp "${TMPDIR:-/tmp}/ehk_tx.XXXXXX" 2>/dev/null || echo "${TARGET_HOME}/.ehk_tx.$$")"
: > "$TX_LOG_FILE"

safe_remove_target() {
  local target="$1"
  if [ -z "$target" ] || [ "$target" = "/" ] || [ "$target" = "$TARGET_HOME" ]; then
    echo "[错误] 拒绝移除异常目标路径: $target" >&2
    return 1
  fi
  if [ -L "$target" ]; then
    rm -f "$target"
  elif [ -e "$target" ]; then
    rm -rf "$target"
  fi
}

rotate_backups() {
  local keep="${1:-4}"
  local base="$TARGET_HOME/.ai-habits-kit/backup"
  [ -d "$base" ] || return 0
  local count=0
  while IFS= read -r d; do
    [ -n "$d" ] || continue
    count=$((count + 1))
    if [ "$count" -gt "$keep" ]; then
      safe_remove_target "$d"
    fi
  done < <(find "$base" -mindepth 1 -maxdepth 1 -type d -name '[0-9]*-[0-9]*' | sort -r)
}

backup_dir_before_replace() {
  local dst="$1"
  LAST_BAK_DST=""
  LAST_BAK_FILE=""
  [ -e "$dst" ] || return 0
  if [ -L "$dst" ]; then
    echo "[错误] 符号链接应由 copy_dir_clean 记录目标后切换，拒绝直接无备份删除: $dst" >&2
    return 1
  fi
  if [ -d "$dst" ]; then
    local had_entries=0
    if [ -n "$(ls -A "$dst" 2>/dev/null || true)" ]; then
      had_entries=1
    fi
    local dir_bak_base="$BACKUP_ROOT/dirs"
    mkdir -p "$dir_bak_base"
    local flat
    flat="$(echo "$dst" | sed 's#[/:\\]#_#g; s/^_*//')"
    local bak_dst="$dir_bak_base/$flat"
    [ -e "$bak_dst" ] && bak_dst="${bak_dst}_$$"
    mv "$dst" "$bak_dst"
    if [ "$had_entries" -eq 1 ] && [ -z "$(ls -A "$bak_dst" 2>/dev/null || true)" ]; then
      echo "[错误] 备份目录校验为空，拒绝覆盖: $dst -> $bak_dst" >&2
      return 1
    fi
    LAST_BAK_DST="$bak_dst"
  else
    backup_file "$dst"
    rm -f "$dst"
  fi
}

copy_dir_clean() {
  local src="$1"
  local dst="$2"
  local record_tx="${3:-0}"
  local parent_dir
  parent_dir="$(dirname "$dst")"
  mkdir -p "$parent_dir"

  # 1. 断开前先只读记录原符号链接目标并规范化保存（此时不删除原链接）
  local was_link=0
  local orig_link_target=""
  local existed_as_dir=0
  local existed_as_file=0
  if [ -L "$dst" ]; then
    was_link=1
    local raw_target=""
    if ! raw_target="$(readlink "$dst")" || [ -z "$raw_target" ]; then
      echo "[错误] 无法读取原符号链接目标，拒绝覆盖以防丢链: $dst" >&2
      return 1
    fi
    if ! orig_link_target="$(normalize_link_target "$dst" "$raw_target")" || [ -z "$orig_link_target" ]; then
      echo "[错误] 无法规范化原符号链接目标 ($raw_target)，拒绝覆盖以防丢链: $dst" >&2
      return 1
    fi
  elif [ -d "$dst" ]; then
    existed_as_dir=1
  elif [ -e "$dst" ]; then
    existed_as_file=1
  fi

  # 2. 先将新内容完整复制到同级临时暂存目录并校验非空（防顺链接污染外部真实目录）
  local base_name
  base_name="$(basename "$dst")"
  local stage_dir="${parent_dir}/.ehk_stage_${base_name}_$$_${RANDOM:-0}"
  rm -rf "$stage_dir" 2>/dev/null || true
  if ! cp -R "${src%/}" "$stage_dir"; then
    rm -rf "$stage_dir" 2>/dev/null || true
    return 1
  fi
  find "$stage_dir" \( -name "__pycache__" -o -name "*.pyc" -o -name ".DS_Store" \) -exec rm -rf {} + 2>/dev/null || true
  if [ -z "$(ls -A "$stage_dir" 2>/dev/null || true)" ]; then
    echo "[错误] 暂存目录复制校验为空，拒绝切换覆盖: $src -> $stage_dir" >&2
    rm -rf "$stage_dir" 2>/dev/null || true
    return 1
  fi

  # 3. 移除原符号链接（或备份原目录/文件）并将暂存目录原子重命名至目标路径
  LAST_BAK_DST=""
  LAST_BAK_FILE=""
  if [ "$was_link" -eq 1 ]; then
    if ! rm -f "$dst"; then
      rm -rf "$stage_dir" 2>/dev/null || true
      echo "[错误] 无法移除原符号链接: $dst" >&2
      return 1
    fi
    if ! mv "$stage_dir" "$dst"; then
      rm -rf "$stage_dir" 2>/dev/null || true
      if restore_reparse_link "$dst" "$orig_link_target"; then
        echo "[已回滚] 覆盖切换失败，已自动恢复原符号链接: $dst -> $orig_link_target" >&2
      fi
      return 1
    fi
    if [ "$record_tx" -eq 1 ]; then
      tx_record "restore_link" "$dst" "$orig_link_target"
    fi
  else
    if ! backup_dir_before_replace "$dst"; then
      rm -rf "$stage_dir" 2>/dev/null || true
      return 1
    fi
    if ! mv "$stage_dir" "$dst"; then
      rm -rf "$stage_dir" 2>/dev/null || true
      if [ "$existed_as_dir" -eq 1 ] && [ -n "${LAST_BAK_DST:-}" ] && [ -d "$LAST_BAK_DST" ]; then
        safe_remove_target "$dst" || true
        if mv "$LAST_BAK_DST" "$dst"; then
          echo "[已回滚] 切换失败，已从备份自动恢复原目录: $dst" >&2
        else
          ROLLBACK_FAILED=1
          echo "[回滚错误] 切换失败且自动回滚失败，原目录已保留在备份: $LAST_BAK_DST" >&2
        fi
      elif [ "$existed_as_file" -eq 1 ] && [ -n "${LAST_BAK_FILE:-}" ] && [ -f "$LAST_BAK_FILE" ]; then
        safe_remove_target "$dst" || true
        if cp -p "$LAST_BAK_FILE" "$dst"; then
          echo "[已回滚] 切换失败，已从备份自动恢复原文件: $dst" >&2
        else
          ROLLBACK_FAILED=1
          echo "[回滚错误] 切换失败且自动回滚失败，原文件已保留在备份: $LAST_BAK_FILE" >&2
        fi
      fi
      return 1
    fi
    if [ "$record_tx" -eq 1 ]; then
      if [ "$existed_as_dir" -eq 1 ] && [ -n "${LAST_BAK_DST:-}" ]; then
        tx_record "restore_dir" "$dst" "$LAST_BAK_DST"
      elif [ "$existed_as_file" -eq 1 ] && [ -n "${LAST_BAK_FILE:-}" ]; then
        tx_record "restore_file" "$dst" "$LAST_BAK_FILE"
      else
        tx_record "remove_new" "$dst" ""
      fi
    fi
  fi
}

backup_file() {
  local src="$1"
  LAST_BAK_FILE=""
  if [ -f "$src" ]; then
    mkdir -p "$BACKUP_ROOT"
    local flat
    flat="$(echo "$src" | sed 's#[/:\\]#_#g; s/^_*//')"
    local dst="$BACKUP_ROOT/$flat"
    cp -p "$src" "$dst"
    LAST_BAK_FILE="$dst"
  fi
}

clean_legacy_siblings_and_target() {
  local rule_path="$1"
  local agent_name="$2"
  local mode="$3" # "siblings" | "ag_global"
  if [ -z "$PY_BIN" ]; then
    return 0
  fi
  local out
  out="$(PYTHONUTF8=1 "$PY_BIN" - "$rule_path" "$BACKUP_ROOT" "$KEEP_SYNC_MANAGED" "$mode" <<'PYEOF'
import os, re, shutil, sys

rule_p, bak_root, keep_sync, mode = sys.argv[1], sys.argv[2], sys.argv[3] == "1", sys.argv[4]
MARKER_RE = re.compile(r"CORE-RULES-SYNC-BEGIN|BEGIN:\s*engineering-habits|BEGIN:\s*ai-habits|AI-HABITS(?:-RULES)?-BEGIN|rules-sync-begin|managed-by-sync|由 sync\.py 生成|由 sync\.py 维护", re.I)
BLOCK_PATS = [
    re.compile(r"<!--\s*CORE-RULES-SYNC-BEGIN[^>]*-->[\s\S]*?<!--\s*CORE-RULES-SYNC-END[^>]*-->\n?", re.I),
    re.compile(r"<!--\s*BEGIN:\s*engineering-habits(?:-core)?[^>]*-->[\s\S]*?<!--\s*END:\s*engineering-habits(?:-core)?[^>]*-->\n?", re.I),
    re.compile(r"<!--\s*BEGIN:\s*ai-habits[^>]*-->[\s\S]*?<!--\s*END:\s*ai-habits[^>]*-->\n?", re.I),
    re.compile(r"<!--\s*AI-HABITS(?:-RULES)?-BEGIN[^>]*-->[\s\S]*?<!--\s*AI-HABITS(?:-RULES)?-END[^>]*-->\n?", re.I),
    re.compile(r"<!--\s*rules-sync-begin[^>]*-->[\s\S]*?<!--\s*rules-sync-end[^>]*-->\n?", re.I),
]
OPEN_RE = re.compile(r"<!--\s*(?:CORE-RULES-SYNC-BEGIN|BEGIN:\s*engineering-habits(?:-core)?|BEGIN:\s*ai-habits|AI-HABITS(?:-RULES)?-BEGIN|rules-sync-begin)[^>]*-->", re.I)
HDR_RE = re.compile(r"^(?:<!--\s*(?:managed-by-sync|本文件由\s*sync\.py\s*自动生成|由\s*sync\.py\s*(?:生成|维护))[^>]*-->|#\s*本文件由\s*sync\.py\s*自动生成.*)\s*\n?", re.I | re.M)
LEGACY_NAME_RE = re.compile(r"^(?:00-machine-rules|00-core-rules|00-ai-habits|00-habits|ai-habits.*|engineering-habits.*|core-rules.*|rules-sync.*)\.(?:md|mdc)$", re.I)

def strip_blocks(text, label):
    norm = text.replace("\r\n", "\n")
    removed = 0
    for pat in BLOCK_PATS:
        norm, n = pat.subn("", norm)
        removed += n
    if OPEN_RE.search(norm):
        print(f"[错误] 目标文件存在未闭合的旧规则开始标记，拒绝盲删个人内容: {label}", file=sys.stderr)
        sys.exit(1)
    norm, n = HDR_RE.subn("", norm)
    removed += n
    kept = []
    for ln in norm.split("\n"):
        if re.match(r"^(?:生成时间|入口路由|症状索引|规则总入口)[：:]", ln):
            removed += 1
            continue
        kept.append(ln)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip(), removed

def clean_one(fp, strict_name=False):
    if not os.path.isfile(fp):
        return None
    old = open(fp, "r", encoding="utf-8", errors="replace").read()
    has_marker = bool(MARKER_RE.search(old))
    if not has_marker and not strict_name:
        return None
    if keep_sync and has_marker:
        return ("SKIPPED_SYNC", fp, "")
    cleaned, removed = strip_blocks(old, fp)
    if removed == 0 and not strict_name:
        return None
    leg_dir = os.path.join(bak_root, "legacy-rules")
    os.makedirs(leg_dir, exist_ok=True)
    safe = re.sub(r"[:/\\]+", "_", fp).strip("_")
    bak_p = os.path.join(leg_dir, safe)
    shutil.copy2(fp, bak_p)
    if not cleaned or (strict_name and not has_marker):
        os.remove(fp)
        return ("MOVED_LEGACY", fp, bak_p)
    tmp = f"{fp}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(cleaned + "\n")
    os.replace(tmp, fp)
    return ("CLEANED_LEGACY", fp, bak_p)

results = []
if mode == "ag_global":
    r = clean_one(rule_p, strict_name=False)
    if r:
        results.append(r)
else:
    d = os.path.dirname(rule_p)
    if os.path.isdir(d):
        cur_abs = os.path.abspath(rule_p)
        for fn in sorted(os.listdir(d)):
            if not fn.lower().endswith((".md", ".mdc")):
                continue
            fp = os.path.join(d, fn)
            if not os.path.isfile(fp) or os.path.abspath(fp) == cur_abs:
                continue
            r = clean_one(fp, strict_name=bool(LEGACY_NAME_RE.match(fn)))
            if r:
                results.append(r)
for st, fp, bp in results:
    print(f"{st}\t{fp}\t{bp}")
PYEOF
  )" || return 1
  local st fp bp
  while IFS=$'\t' read -r st fp bp; do
    st="${st%$'\r'}"
    [ -n "$st" ] || continue
    bp="${bp%$'\r'}"
    if [ "$st" = "MOVED_LEGACY" ]; then
      tx_record "restore_file" "$fp" "$bp"
      echo "[已清理] $agent_name 旧规则文件（已备份并移出加载目录）: $fp"
    elif [ "$st" = "CLEANED_LEGACY" ]; then
      tx_record "restore_file" "$fp" "$bp"
      echo "[已清理] $agent_name 旧规则区块（已保留个人正文）: $fp"
    elif [ "$st" = "SKIPPED_SYNC" ]; then
      echo "[已跳过] $agent_name 旧规则文件（--keep-sync-managed）: $fp"
    fi
  done <<< "$out"
}

upsert_marker_block() {
  local target="$1"
  local core_file="$2"
  if [ "$KEEP_SYNC_MANAGED" -eq 1 ] && [ -f "$target" ] && grep -Eq "$MANAGED_MARKER_RE" "$target" 2>/dev/null; then
    echo "SKIPPED_SYNC"
    return 0
  fi
  mkdir -p "$(dirname "$target")"
  local existed=0
  if [ -f "$target" ]; then
    existed=1
    backup_file "$target"
  fi

  local begin_tag="<!-- BEGIN: engineering-habits-core -->"
  local end_tag="<!-- END: engineering-habits-core -->"

  if [ -n "$PY_BIN" ]; then
    local py_out
    py_out="$(PYTHONUTF8=1 "$PY_BIN" - "$target" "$core_file" "$begin_tag" "$end_tag" <<'PYEOF'
import os, re, sys
target, core_path, btag, etag = sys.argv[1:5]
core = open(core_path, "r", encoding="utf-8").read().replace("\r\n", "\n").strip()
block = f"{btag}\n{core}\n{etag}\n"
BLOCK_PATS = [
    re.compile(r"<!--\s*CORE-RULES-SYNC-BEGIN[^>]*-->[\s\S]*?<!--\s*CORE-RULES-SYNC-END[^>]*-->\n?", re.I),
    re.compile(r"<!--\s*BEGIN:\s*engineering-habits(?:-core)?[^>]*-->[\s\S]*?<!--\s*END:\s*engineering-habits(?:-core)?[^>]*-->\n?", re.I),
    re.compile(r"<!--\s*BEGIN:\s*ai-habits[^>]*-->[\s\S]*?<!--\s*END:\s*ai-habits[^>]*-->\n?", re.I),
    re.compile(r"<!--\s*AI-HABITS(?:-RULES)?-BEGIN[^>]*-->[\s\S]*?<!--\s*AI-HABITS(?:-RULES)?-END[^>]*-->\n?", re.I),
    re.compile(r"<!--\s*rules-sync-begin[^>]*-->[\s\S]*?<!--\s*rules-sync-end[^>]*-->\n?", re.I),
]
OPEN_RE = re.compile(r"<!--\s*(?:CORE-RULES-SYNC-BEGIN|BEGIN:\s*engineering-habits(?:-core)?|BEGIN:\s*ai-habits|AI-HABITS(?:-RULES)?-BEGIN|rules-sync-begin)[^>]*-->", re.I)
HDR_RE = re.compile(r"^(?:<!--\s*(?:managed-by-sync|本文件由\s*sync\.py\s*自动生成|由\s*sync\.py\s*(?:生成|维护))[^>]*-->|#\s*本文件由\s*sync\.py\s*自动生成.*)\s*\n?", re.I | re.M)
if os.path.exists(target):
    old = open(target, "r", encoding="utf-8").read().replace("\r\n", "\n")
    removed = 0
    norm = old
    for pat in BLOCK_PATS:
        norm, n = pat.subn("", norm)
        removed += n
    if OPEN_RE.search(norm):
        print(f"[错误] 目标文件存在未闭合的旧规则开始标记，拒绝改写: {target}", file=sys.stderr)
        sys.exit(1)
    norm, n = HDR_RE.subn("", norm)
    removed += n
    kept = [ln for ln in norm.split("\n") if not re.match(r"^(?:生成时间|入口路由|症状索引|规则总入口)[：:]", ln)]
    removed += (len(norm.split("\n")) - len(kept))
    cleaned = re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()
    sep = (cleaned + "\n\n") if cleaned else ""
    new = sep + block
    status = f"REPLACED_LEGACY({removed})" if removed > 0 else "APPENDED"
else:
    new = block
    status = "CREATED"
tmp = f"{target}.tmp.{os.getpid()}"
with open(tmp, "w", encoding="utf-8", newline="\n") as f:
    f.write(new)
os.replace(tmp, target)
print(status)
PYEOF
    )" || return 1
    py_out="${py_out%$'\r'}"
    if [ "$existed" -eq 1 ]; then
      tx_record "restore_file" "$target" "$LAST_BAK_FILE"
    else
      tx_record "remove_new" "$target" ""
    fi
    echo "$py_out"
  else
    if [ -f "$target" ] && grep -Eq "$MANAGED_MARKER_RE" "$target" 2>/dev/null; then
      if grep -q "$begin_tag" "$target" 2>/dev/null && ! grep -q "$end_tag" "$target" 2>/dev/null; then
        echo "[错误] 目标文件存在未闭合的开始标记，拒绝改写: $target" >&2
        return 1
      fi
      local tmp="${target}.tmp.$$"
      awk -v b="$begin_tag" -v e="$end_tag" '
        /CORE-RULES-SYNC-BEGIN|BEGIN: engineering-habits|BEGIN: ai-habits|AI-HABITS(-RULES)?-BEGIN|rules-sync-begin/ {skip=1; next}
        /CORE-RULES-SYNC-END|END: engineering-habits|END: ai-habits|AI-HABITS(-RULES)?-END|rules-sync-end/ {skip=0; next}
        $0==b {skip=1; next}
        $0==e {skip=0; next}
        /managed-by-sync|本文件由 sync\.py 自动生成/ {next}
        !skip {print}
      ' "$target" > "$tmp"
      mv "$tmp" "$target"
    fi
    {
      if [ -s "$target" ]; then
        printf "\n\n"
      fi
      printf "%s\n" "$begin_tag"
      cat "$core_file"
      printf "\n%s\n" "$end_tag"
    } >> "$target"
    if [ "$existed" -eq 1 ]; then
      tx_record "restore_file" "$target" "$LAST_BAK_FILE"
    else
      tx_record "remove_new" "$target" ""
    fi
    echo "UPDATED"
  fi
}

write_standalone_rule() {
  local target="$1"
  if [ "$KEEP_SYNC_MANAGED" -eq 1 ] && [ -f "$target" ] && grep -Eq "$MANAGED_MARKER_RE" "$target" 2>/dev/null; then
    echo "SKIPPED_SYNC"
    return 0
  fi
  mkdir -p "$(dirname "$target")"
  local existed=0
  if [ -f "$target" ]; then
    existed=1
    backup_file "$target"
  fi
  local tmp="${target}.tmp.$$"
  cp "$CORE_RULE_FILE" "$tmp"
  mv "$tmp" "$target"
  if [ "$existed" -eq 1 ]; then
    tx_record "restore_file" "$target" "$LAST_BAK_FILE"
  else
    tx_record "remove_new" "$target" ""
  fi
  echo "WRITTEN"
}

# 1. 部署全量 Skill
SKILL_TARGETS=("$TARGET_HOME/.agents/skills")
for row in "${SELECTED_ROWS[@]}"; do
  IFS=$'\t' read -r aid aname akind arule askill areason <<< "$row"
  seen=0
  for s in "${SKILL_TARGETS[@]}"; do
    [ "$s" = "$askill" ] && seen=1
  done
  [ "$seen" -eq 0 ] && SKILL_TARGETS+=("$askill")
done

for sd in "${SKILL_TARGETS[@]}"; do
  if [ ! -d "$sd" ]; then
    mkdir -p "$sd"
    tx_record "remove_empty_dir" "$sd" ""
  fi
  cnt=0
  for sdir in "$SKILLS_SRC"/*/; do
    sname="$(basename "$sdir")"
    copy_dir_clean "${sdir%/}" "$sd/$sname" 1
    [ -f "$sd/$sname/SKILL.md" ] && cnt=$((cnt + 1))
  done
  echo "$(msg "[已确认] 技能集 (${cnt} 个): $sd" "[OK] Skills (${cnt}): $sd")"
done

# 2. 清理同目录旧规则并落地各 Agent 常驻规则（所有客户端一视同仁）
for row in "${SELECTED_ROWS[@]}"; do
  IFS=$'\t' read -r aid aname akind arule askill areason <<< "$row"
  clean_legacy_siblings_and_target "$arule" "$aname" "siblings"
  if [ "$akind" = "standalone" ]; then
    res="$(write_standalone_rule "$arule")"
  else
    res="$(upsert_marker_block "$arule" "$CORE_RULE_FILE")"
  fi
  if [ "$res" = "SKIPPED_SYNC" ]; then
    echo "$(msg "[已跳过] $aname 硬规则（--keep-sync-managed）: $arule" "[SKIPPED] $aname rule (--keep-sync-managed): $arule")"
  elif [ -f "$arule" ]; then
    echo "$(msg "[已确认] $aname 硬规则 ($res): $arule" "[OK] $aname rule ($res): $arule")"
  else
    echo "$(msg "[已失败] $aname 硬规则写入失败: $arule" "[FAILED] $aname rule write failed: $arule")"
    HAD_FAILURE=1
  fi
done

# 核心安装阶段全部成功则提交事务；否则立刻回滚退出
if [ "$HAD_FAILURE" -ne 0 ]; then
  if ! tx_rollback; then
    exit 2
  fi
  exit 1
fi
CORE_COMMITTED=1

echo ""
if [ "$HAD_FAILURE" -ne 0 ]; then
  echo "$(msg "=== 安装完成（存在失败项，请检查上方 [已失败] 记录） ===" "=== Installation finished with errors (see [FAILED] lines above) ===")"
else
  echo "$(msg "=== 安装完成 ===" "=== Installation complete ===")"
fi
rotate_backups 4
[ -d "$BACKUP_ROOT" ] && echo "$(msg "  - 自动备份位置：$BACKUP_ROOT（最多保留最近 4 份）" "  - Backup directory: $BACKUP_ROOT (keeps latest 4 snapshots)")"

exit "$HAD_FAILURE"
