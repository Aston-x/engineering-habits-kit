#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MIRROR="direct"
PLUGINS=""
AGENTS="auto"
HOME_OVERRIDE=""
OPEN_PORTAL=0
DRY_RUN=0
HAD_FAILURE=0

usage() {
  cat <<'EOF'
工程纪律与排障技能套件 —— macOS / Linux / Git Bash 安装器用法：
  bash install.sh [参数]

常用参数：
  --dry-run                              仅预览探测结果与拟写入路径，不修改文件
  --mirror direct|gh-proxy|ghproxy-net   拉取选装插件路线（默认 direct）
  --plugins id1,id2                      额外安装选装开源插件（仅命中 Antigravity 时写入 .gemini）
  --agents auto|all|antigravity,doubao   指定目标 Agent（默认 auto，规则见 agents-map.json）
  --home <路径>                          覆盖默认目标用户主目录
  --open-portal                          安装完成后尝试打开离线插件选装页
  -h, --help                             显示帮助
EOF
}

require_value() {
  local opt="$1"
  local remaining="$2"
  if [ "$remaining" -lt 2 ]; then
    echo "[错误] 参数 $opt 缺少取值。" >&2
    exit 2
  fi
}

while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRY_RUN=1; shift ;;
    --mirror) require_value "$1" "$#"; MIRROR="$2"; shift 2 ;;
    --plugins) require_value "$1" "$#"; PLUGINS="$2"; shift 2 ;;
    --agents) require_value "$1" "$#"; AGENTS="$2"; shift 2 ;;
    --home) require_value "$1" "$#"; HOME_OVERRIDE="$2"; shift 2 ;;
    --open-portal) OPEN_PORTAL=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "[错误] 无法识别的参数: $1（使用 --help 查看用法）" >&2; exit 2 ;;
  esac
done

# 镜像取值将在加载 Python 与 plugins-catalog.json 后动态校验（禁止硬编码前缀）

TARGET_HOME="${HOME_OVERRIDE:-$HOME}"
TS="$(date +%Y%m%d-%H%M%S)_$$"
BACKUP_ROOT="$TARGET_HOME/.ai-habits-kit/backup/$TS"
CORE_RULE_FILE="$REPO_ROOT/standalone-rules/AGENTS.core.md"
AGENTS_MAP_FILE="$REPO_ROOT/agents-map.json"
CATALOG_FILE="$REPO_ROOT/plugins-catalog.json"
PLUGIN_SRC="$REPO_ROOT/antigravity-plugin/engineering-habits-kit"
SKILLS_SRC="$REPO_ROOT/skills"
MANAGED_MARKER_RE='CORE-RULES-SYNC-BEGIN|managed-by-sync|由 sync\.py 生成|由 sync\.py 维护'
CORE_COMMITTED=0
TX_LOG_FILE=""

tx_record() {
  [ -n "$TX_LOG_FILE" ] || return 0
  local kind="$1"
  local dst="$2"
  local bak="${3:-}"
  printf '%s\t%s\t%s\n' "$kind" "$dst" "$bak" >> "$TX_LOG_FILE"
}

tx_rollback() {
  [ -n "$TX_LOG_FILE" ] && [ -f "$TX_LOG_FILE" ] && [ -s "$TX_LOG_FILE" ] || return 0
  echo "[事务回滚] 核心安装未完成，正在逆序回滚改动..." >&2
  local lines=()
  while IFS= read -r ln; do
    [ -n "$ln" ] && lines+=("$ln")
  done < "$TX_LOG_FILE"
  local i=$(( ${#lines[@]} - 1 ))
  while [ "$i" -ge 0 ]; do
    IFS=$'\t' read -r kind dst bak <<< "${lines[$i]}"
    case "$kind" in
      restore_dir)
        safe_remove_target "$dst"
        if [ -n "$bak" ] && [ -d "$bak" ]; then
          mkdir -p "$(dirname "$dst")"
          mv "$bak" "$dst" || echo "[回滚警告] 还原目录失败: $dst" >&2
        fi
        ;;
      restore_file)
        if [ -n "$bak" ] && [ -f "$bak" ]; then
          mkdir -p "$(dirname "$dst")"
          cp -p "$bak" "$dst" || echo "[回滚警告] 还原文件失败: $dst" >&2
        fi
        ;;
      remove_new)
        safe_remove_target "$dst" || echo "[回滚警告] 清理新建项失败: $dst" >&2
        ;;
      remove_empty_dir)
        [ -d "$dst" ] && rmdir "$dst" 2>/dev/null || true
        ;;
    esac
    i=$((i - 1))
  done
  : > "$TX_LOG_FILE"
}

cleanup_tx() {
  local rc=$?
  if [ "$rc" -ne 0 ] && [ "$CORE_COMMITTED" -eq 0 ] && [ "$DRY_RUN" -eq 0 ]; then
    tx_rollback
  fi
  [ -n "$TX_LOG_FILE" ] && rm -f "$TX_LOG_FILE"
}
trap cleanup_tx EXIT

is_valid_plugin_dir() {
  local d="$1"
  [ -d "$d" ] && [ -f "$d/plugin.json" ] || return 1
  if [ -n "$PY_BIN" ]; then
    "$PY_BIN" -c 'import json,sys; o=json.load(open(sys.argv[1], encoding="utf-8")); sys.exit(0 if isinstance(o, dict) and isinstance(o.get("name"), str) and o["name"].strip() else 1)' "$d/plugin.json" 2>/dev/null
    return $?
  fi
  grep -Eq '"name"[[:space:]]*:[[:space:]]*"[^"]+"' "$d/plugin.json" 2>/dev/null
}

GIT_SSL_ARGS=()
case "$(uname -s 2>/dev/null || echo unknown)" in
  MINGW*|MSYS*|CYGWIN*) GIT_SSL_ARGS=(-c http.sslBackend=openssl -c http.version=HTTP/1.1) ;;
esac

if [ ! -f "$CORE_RULE_FILE" ] || [ ! -f "$AGENTS_MAP_FILE" ] || [ ! -d "$PLUGIN_SRC" ] || [ ! -f "$CATALOG_FILE" ]; then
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

APP_VER="2.0.2"
if [ -n "$PY_BIN" ]; then
  APP_VER="$("$PY_BIN" -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8")).get("version", "2.0.2"))' "$CATALOG_FILE" 2>/dev/null || echo "2.0.2")"
fi

MIRROR_PREFIX=""
if [ -n "$PY_BIN" ]; then
  MIRROR_OUT="$("$PY_BIN" - "$CATALOG_FILE" "$MIRROR" <<'PYEOF'
import json, sys
cat = json.load(open(sys.argv[1], "r", encoding="utf-8"))
want = sys.argv[2]
mirrors = cat.get("mirrors") or []
for m in mirrors:
    if m.get("id") == want:
        print(m.get("prefix") or "")
        sys.exit(0)
opts = "|".join(str(m.get("id")) for m in mirrors if m.get("id"))
print(f"[错误] 不支持的 --mirror 取值: {want}（可选: {opts}）", file=sys.stderr)
sys.exit(2)
PYEOF
  )" || exit 2
  MIRROR_PREFIX="${MIRROR_OUT%$'\r'}"
elif [ "$MIRROR" != "direct" ]; then
  echo "[错误] 未检测到 Python，无法从 plugins-catalog.json 解析镜像路线: $MIRROR" >&2
  exit 2
fi
echo "=== 工程纪律与排障技能套件安装报告 (v${APP_VER}) ==="
echo "模式: $([ "$DRY_RUN" -eq 1 ] && echo 'DryRun 只读预览' || echo '执行安装') | 目标主目录: $TARGET_HOME"

# 解析 agents-map.json 并按真实标志路径 / 可执行命令 / 非空目录严格探测
SELECTED_ROWS=()
if [ -n "$PY_BIN" ]; then
  while IFS= read -r line; do
    line="${line%$'\r'}"
    [ -n "$line" ] && SELECTED_ROWS+=("$line")
  done < <("$PY_BIN" - "$AGENTS_MAP_FILE" "$TARGET_HOME" "$AGENTS" "$HOME_OVERRIDE" <<'PYEOF'
import json, os, shutil, sys

map_path, target_home, agents_arg, home_override = sys.argv[1:5]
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
            return f"标志路径: {full}"
    if not home_override:
        for cmd in d.get("probeCmds") or []:
            hit = shutil.which(cmd)
            if hit:
                return f"命令: {hit}"
    nd = d.get("probeNonEmptyDir") or ""
    if nd:
        full_d = os.path.join(base, nd)
        if os.path.isdir(full_d):
            try:
                if any(os.scandir(full_d)):
                    return f"非空目录: {full_d}"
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
        why = (reason or "用户显式指定").replace("\t", " ")
        print(f"{aid}\t{d['name']}\t{d['ruleKind']}\t{rule_p}\t{skill_p}\t{why}")
    elif "auto" in want and reason:
        print(f"{aid}\t{d['name']}\t{d['ruleKind']}\t{rule_p}\t{skill_p}\t{reason.replace(chr(9), ' ')}")
PYEOF
  )
else
  echo "[提示] 未检测到可用 Python，跳过自动探测；仅向通用目录 ~/.agents/skills 部署 Skill。"
fi

HAS_ANTIGRAVITY=0
echo "探测结果（目标 ${#SELECTED_ROWS[@]} 个）:"
if [ ${#SELECTED_ROWS[@]} -eq 0 ]; then
  echo "  未自动探测到满足标志条件的已安装 Agent；仅向通用目录 ~/.agents/skills/ 部署 Skill。"
else
  for row in "${SELECTED_ROWS[@]}"; do
    IFS=$'\t' read -r aid aname akind arule askill areason <<< "$row"
    echo "  - $aid ($aname) [$areason]"
    [ "$aid" = "antigravity" ] && HAS_ANTIGRAVITY=1
  done
fi

if [ "$DRY_RUN" -eq 1 ]; then
  echo "[预览] 将同步通用技能目录: $TARGET_HOME/.agents/skills"
  for row in "${SELECTED_ROWS[@]}"; do
    IFS=$'\t' read -r aid aname akind arule askill areason <<< "$row"
    echo "[预览] $aid -> 规则: $arule | 技能: $askill"
  done
  if [ "$HAS_ANTIGRAVITY" -eq 1 ]; then
    echo "[预览] 将部署 Antigravity 本体插件: $TARGET_HOME/.gemini/config/plugins/engineering-habits-kit"
  else
    echo "[预览] 未命中 Antigravity，跳过创建 .gemini/config/plugins/"
  fi
  [ -n "$PLUGINS" ] && echo "[预览] 选装插件参数: $PLUGINS（镜像: $MIRROR）"
  exit 0
fi

TX_LOG_FILE="$(mktemp "${TMPDIR:-/tmp}/ehk_tx.XXXXXX" 2>/dev/null || echo "${TARGET_HOME}/.ehk_tx.$$")"
: > "$TX_LOG_FILE"

safe_remove_target() {
  local target="$1"
  if [ -z "$target" ] || [ "$target" = "/" ] || [ "$target" = "$TARGET_HOME" ]; then
    echo "[错误] 拒绝移除异常目标路径: $target" >&2
    exit 1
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
  [ -e "$dst" ] || [ -L "$dst" ] || return 0
  if [ -L "$dst" ]; then
    rm -f "$dst"
    return 0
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
      exit 1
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
  local existed_as_dir=0
  [ -d "$dst" ] && [ ! -L "$dst" ] && existed_as_dir=1
  backup_dir_before_replace "$dst"
  mkdir -p "$(dirname "$dst")"
  if ! cp -R "${src%/}" "$dst"; then
    if [ -n "${LAST_BAK_DST:-}" ] && [ -d "$LAST_BAK_DST" ]; then
      safe_remove_target "$dst"
      if mv "$LAST_BAK_DST" "$dst"; then
        echo "[已回滚] 复制失败，已从备份自动恢复原目录: $dst" >&2
      else
        echo "[错误] 复制失败且自动回滚失败，原目录已保留在备份: $LAST_BAK_DST" >&2
      fi
    fi
    return 1
  fi
  if [ "$record_tx" -eq 1 ]; then
    if [ "$existed_as_dir" -eq 1 ] && [ -n "${LAST_BAK_DST:-}" ]; then
      tx_record "restore_dir" "$dst" "$LAST_BAK_DST"
    else
      tx_record "remove_new" "$dst" ""
    fi
  fi
  find "$dst" \( -name "__pycache__" -o -name "*.pyc" -o -name ".DS_Store" \) -exec rm -rf {} + 2>/dev/null || true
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

upsert_marker_block() {
  local target="$1"
  local core_file="$2"
  if [ -f "$target" ] && grep -Eq "$MANAGED_MARKER_RE" "$target" 2>/dev/null; then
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
if os.path.exists(target):
    old = open(target, "r", encoding="utf-8").read().replace("\r\n", "\n")
    pat = re.escape(btag) + r"[\s\S]*?" + re.escape(etag) + r"\n?"
    if re.search(pat, old):
        new = re.sub(pat, lambda _m: block, old)
        status = "UPDATED"
    elif btag in old:
        print(f"[错误] 目标文件存在未闭合的开始标记，拒绝改写: {target}", file=sys.stderr)
        sys.exit(1)
    else:
        sep = (old.rstrip() + "\n\n") if old.strip() else ""
        new = sep + block
        status = "APPENDED"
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
    if [ -f "$target" ] && grep -q "$begin_tag" "$target" 2>/dev/null; then
      if ! grep -q "$end_tag" "$target" 2>/dev/null; then
        echo "[错误] 目标文件存在未闭合的开始标记，拒绝改写: $target" >&2
        return 1
      fi
      local tmp="${target}.tmp.$$"
      awk -v b="$begin_tag" -v e="$end_tag" '
        $0==b {skip=1; next}
        $0==e {skip=0; next}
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
  if [ -f "$target" ] && grep -Eq "$MANAGED_MARKER_RE" "$target" 2>/dev/null; then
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
  echo "[已确认] 技能集 (${cnt} 个): $sd"
done

# 2. 仅在目标包含 Antigravity 时部署本体插件（从唯一源实时组装）
if [ "$HAS_ANTIGRAVITY" -eq 1 ]; then
  PLUGIN_DST="$TARGET_HOME/.gemini/config/plugins/engineering-habits-kit"
  mkdir -p "$(dirname "$PLUGIN_DST")"
  copy_dir_clean "$PLUGIN_SRC" "$PLUGIN_DST" 1
  mkdir -p "$PLUGIN_DST/mcp" "$PLUGIN_DST/assets"
  copy_dir_clean "$SKILLS_SRC" "$PLUGIN_DST/skills"
  cp "$REPO_ROOT/mcp/server.mjs" "$PLUGIN_DST/mcp/server.mjs"
  cp "$CATALOG_FILE" "$PLUGIN_DST/assets/plugins-catalog.json"
  cp "$AGENTS_MAP_FILE" "$PLUGIN_DST/assets/agents-map.json"

  NODE_BIN="$(command -v node || true)"
  if [ -n "$NODE_BIN" ]; then
    NODE_CMD="$NODE_BIN"
    if command -v cygpath >/dev/null 2>&1; then
      NODE_CMD="$(cygpath -w "$NODE_BIN")"
      case "$NODE_CMD" in
        *.exe) ;;
        *) [ -f "${NODE_CMD}.exe" ] && NODE_CMD="${NODE_CMD}.exe" ;;
      esac
    fi
    NODE_CMD_JSON="${NODE_CMD//\\/\\\\}"
    cat > "$PLUGIN_DST/mcp_config.json" <<EOF
{
  "mcpServers": {
    "panel": {
      "command": "$NODE_CMD_JSON",
      "args": [
        "\${PLUGIN_ROOT}/mcp/server.mjs"
      ]
    }
  }
}
EOF
  fi
  if is_valid_plugin_dir "$PLUGIN_DST" && [ -f "$PLUGIN_DST/mcp/server.mjs" ] && [ -f "$PLUGIN_DST/assets/plugins-catalog.json" ] && [ -f "$PLUGIN_DST/assets/agents-map.json" ] && [ -f "$PLUGIN_DST/assets/plugins-panel.html" ] && [ -f "$PLUGIN_DST/skills/cross-agent-rules-sync/SKILL.md" ]; then
    echo "[已确认] 本体必装插件: $PLUGIN_DST (Node=${NODE_BIN:-未检测到})"
  else
    echo "[已失败] 本体必装插件验证失败: $PLUGIN_DST"
    HAD_FAILURE=1
  fi
else
  echo "[已跳过] 未命中 Antigravity，跳过部署 .gemini/config/plugins/engineering-habits-kit"
fi

# 3. 落地各 Agent 常驻规则
for row in "${SELECTED_ROWS[@]}"; do
  IFS=$'\t' read -r aid aname akind arule askill areason <<< "$row"
  if [ "$aid" = "antigravity" ] && [ "$HAS_ANTIGRAVITY" -eq 1 ] && [ ! -f "$arule" ]; then
    echo "[已跳过] Antigravity 全局 GEMINI.md（已由本体插件 rules/AGENTS.md 注入常驻底线，避免双重占用上下文）: $arule"
    continue
  fi
  if [ "$akind" = "standalone" ]; then
    res="$(write_standalone_rule "$arule")"
  else
    res="$(upsert_marker_block "$arule" "$CORE_RULE_FILE")"
  fi
  if [ "$res" = "SKIPPED_SYNC" ]; then
    echo "[已跳过] $aname 硬规则（检测到外部同步托管标记）: $arule"
  elif [ -f "$arule" ]; then
    echo "[已确认] $aname 硬规则 ($res): $arule"
  else
    echo "[已失败] $aname 硬规则写入失败: $arule"
    HAD_FAILURE=1
  fi
done

# 核心安装阶段全部成功则提交事务；否则立刻回滚退出
if [ "$HAD_FAILURE" -ne 0 ]; then
  tx_rollback
  exit 1
fi
CORE_COMMITTED=1

# 4. 可选插件拉取（从 plugins-catalog.json 单一源读取，且仅在命中 Antigravity 时写入 .gemini）
resolve_plugin_spec() {
  local want_id="$1"
  if [ -n "$PY_BIN" ]; then
    "$PY_BIN" - "$CATALOG_FILE" "$want_id" <<'PYEOF'
import json, sys
cat = json.load(open(sys.argv[1], "r", encoding="utf-8"))
wid = sys.argv[2]
for p in cat.get("optionalPlugins") or []:
    if p.get("id") == wid and p.get("installKind") == "git-plugin" and p.get("repoUrl") and p.get("pluginDirName"):
        ref = str(p.get("ref") or "").strip()
        commit = str(p.get("commit") or "").strip().lower()
        print(f"{p['pluginDirName']}\t{p['repoUrl']}\t{ref}\t{commit}")
        break
PYEOF
  else
    echo "[提示] 未检测到 Python，无法从 plugins-catalog.json 解析锁定版本。" >&2
    return 1
  fi
}

if [ -n "$PLUGINS" ]; then
  if [ "$HAS_ANTIGRAVITY" -ne 1 ]; then
    echo "[已跳过] 未命中 Antigravity，跳过向 .gemini/config/plugins/ 安装选装插件（可用 --agents antigravity 显式启用）"
  else
    PLUGINS_BASE="$TARGET_HOME/.gemini/config/plugins"
    mkdir -p "$PLUGINS_BASE"
    IFS=',' read -ra OPT_IDS <<< "$PLUGINS"
    for pid in "${OPT_IDS[@]}"; do
      pid="$(echo "$pid" | tr -d '[:space:]')"
      [ -z "$pid" ] && continue
      spec_line="$(resolve_plugin_spec "$pid" || true)"
      if [ -z "$spec_line" ]; then
        echo "[已跳过] $pid: 请在插件选装页面查看引导或使用 Marketplace 卡片安装"
        continue
      fi
      IFS=$'\t' read -r dir_name repo pinned_ref pinned_commit <<< "$spec_line"
      if ! [[ "$dir_name" =~ ^[A-Za-z0-9._-]+$ ]] || [[ "$dir_name" == *..* ]]; then
        echo "[已失败] 选装插件 $pid: 非法目录名 $dir_name"
        HAD_FAILURE=1
        continue
      fi
      dst_opt="$PLUGINS_BASE/$dir_name"
      if [ -d "$dst_opt/.git" ]; then
        if [ -n "$pinned_commit" ]; then
          cur_sha="$(git -C "$dst_opt" rev-parse HEAD 2>/dev/null | tr '[:upper:]' '[:lower:]' || true)"
          if [ "$cur_sha" = "$pinned_commit" ]; then
            echo "[已确认] 选装插件 $pid 已安装且匹配锁定版本 (${pinned_ref:-${pinned_commit:0:8}}): $dst_opt"
          else
            echo "[已确认] 选装插件 $pid 已存在仓库（当前 ${cur_sha:0:8}，目录清单锁定 ${pinned_commit:0:8}，保持本地不动）: $dst_opt"
          fi
        elif git -C "$dst_opt" pull --ff-only >/dev/null 2>&1; then
          echo "[已确认] 选装插件 $pid 已更新: $dst_opt"
        else
          echo "[已失败] 选装插件 $pid 更新失败: $dst_opt"
          HAD_FAILURE=1
        fi
      elif [ -d "$dst_opt" ]; then
        if is_valid_plugin_dir "$dst_opt"; then
          echo "[已跳过] 选装插件 $pid: 目标已存在且含合法 plugin.json（保持不动）: $dst_opt"
        else
          echo "[已失败] 选装插件 $pid: 目标目录已存在但既非 Git 仓库也不含合法 plugin.json: $dst_opt"
          HAD_FAILURE=1
        fi
      else
        clone_ok=0
        if [ -n "$pinned_ref" ]; then
          git ${GIT_SSL_ARGS[@]+"${GIT_SSL_ARGS[@]}"} clone --branch "$pinned_ref" --depth 1 "${MIRROR_PREFIX}${repo}" "$dst_opt" >/dev/null 2>&1 && clone_ok=1
        else
          git ${GIT_SSL_ARGS[@]+"${GIT_SSL_ARGS[@]}"} clone --filter=blob:none --single-branch "${MIRROR_PREFIX}${repo}" "$dst_opt" >/dev/null 2>&1 && clone_ok=1
        fi
        if [ "$clone_ok" -eq 1 ] && is_valid_plugin_dir "$dst_opt"; then
          if [ -n "$pinned_commit" ]; then
            cur_sha="$(git -C "$dst_opt" rev-parse HEAD 2>/dev/null | tr '[:upper:]' '[:lower:]' || true)"
            if [ "$cur_sha" = "$pinned_commit" ]; then
              [ -n "$MIRROR_PREFIX" ] && git -C "$dst_opt" remote set-url origin "$repo" >/dev/null 2>&1 || true
              echo "[已确认] 选装插件 $pid 已安装并校验通过 (${pinned_ref:-${cur_sha:0:8}}): $dst_opt"
            else
              safe_remove_target "$dst_opt"
              echo "[已失败] 选装插件 $pid 提交 SHA 校验不一致（期望 ${pinned_commit:0:8}，实得 ${cur_sha:0:8}），已清理残留目录"
              HAD_FAILURE=1
            fi
          else
            [ -n "$MIRROR_PREFIX" ] && git -C "$dst_opt" remote set-url origin "$repo" >/dev/null 2>&1 || true
            echo "[已确认] 选装插件 $pid 已安装: $dst_opt"
          fi
        else
          safe_remove_target "$dst_opt"
          echo "[已失败] 选装插件 $pid 拉取失败并已清理残留目录（可尝试 --mirror gh-proxy）"
          HAD_FAILURE=1
        fi
      fi
    done
  fi
fi

echo ""
if [ "$HAD_FAILURE" -ne 0 ]; then
  echo "=== 安装完成（存在失败项，请检查上方 [已失败] 记录） ==="
else
  echo "=== 安装完成 ==="
fi
if [ "$HAS_ANTIGRAVITY" -eq 1 ]; then
  echo "  1) Antigravity 内置面板：打开右侧栏 '+' -> '插件选装'，或在对话输入「打开插件选装管理面板」"
fi
echo "  - 通用离线选装页：$REPO_ROOT/plugins-portal/index.html"
echo "  - 终端命令行选装：$PY_LABEL scripts/open_plugin_selector.py --cli"
rotate_backups 4
[ -d "$BACKUP_ROOT" ] && echo "  - 自动备份位置：$BACKUP_ROOT（最多保留最近 4 份）"

if [ "$OPEN_PORTAL" -eq 1 ]; then
  if command -v xdg-open >/dev/null 2>&1; then
    xdg-open "$REPO_ROOT/plugins-portal/index.html" >/dev/null 2>&1 || true
  elif command -v open >/dev/null 2>&1; then
    open "$REPO_ROOT/plugins-portal/index.html" >/dev/null 2>&1 || true
  fi
fi

exit "$HAD_FAILURE"
