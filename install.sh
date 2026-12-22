#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MIRROR="direct"
PLUGINS=""
AGENTS="auto"
HOME_OVERRIDE=""
OPEN_PORTAL=0
DRY_RUN=0

usage() {
  cat <<'EOF'
工程纪律与排障技能套件 —— macOS / Linux / Git Bash 安装器用法：
  bash install.sh [参数]

常用参数：
  --dry-run                              仅预览探测结果与拟写入路径，不修改文件
  --mirror direct|gh-proxy|ghproxy-net   拉取选装插件路线（默认 direct）
  --plugins id1,id2                      额外安装选装开源插件
  --agents auto|all|antigravity,doubao   指定目标 Agent（默认 auto，规则见 agents-map.json）
  --home <路径>                          覆盖默认目标用户主目录
  --open-portal                          安装完成后尝试打开离线插件选装页
  -h, --help                             显示帮助
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRY_RUN=1; shift ;;
    --mirror) MIRROR="${2:-direct}"; shift 2 ;;
    --plugins) PLUGINS="${2:-}"; shift 2 ;;
    --agents) AGENTS="${2:-auto}"; shift 2 ;;
    --home) HOME_OVERRIDE="${2:-}"; shift 2 ;;
    --open-portal) OPEN_PORTAL=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "[警告] 忽略未知参数: $1"; shift ;;
  esac
done

TARGET_HOME="${HOME_OVERRIDE:-$HOME}"
TS="$(date +%Y%m%d-%H%M%S)"
BACKUP_ROOT="$TARGET_HOME/.ai-habits-kit/backup/$TS"
CORE_RULE_FILE="$REPO_ROOT/standalone-rules/AGENTS.core.md"
AGENTS_MAP_FILE="$REPO_ROOT/agents-map.json"
PLUGIN_SRC="$REPO_ROOT/antigravity-plugin/engineering-habits-kit"
SKILLS_SRC="$REPO_ROOT/skills"
MANAGED_MARKER_RE='CORE-RULES-SYNC-BEGIN|managed-by-sync|由 sync\.py 生成|由 sync\.py 维护'

if [ ! -f "$CORE_RULE_FILE" ] || [ ! -f "$AGENTS_MAP_FILE" ] || [ ! -d "$PLUGIN_SRC" ]; then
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

echo "=== 工程纪律与排障技能套件安装报告 ==="
echo "模式: $([ "$DRY_RUN" -eq 1 ] && echo 'DryRun 只读预览' || echo '执行安装') | 目标主目录: $TARGET_HOME"

# 解析 agents-map.json 并按真实标志路径 / 可执行命令 / 非空目录严格探测
SELECTED_ROWS=()
if [ -n "$PY_BIN" ]; then
  while IFS= read -r line; do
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
        why = reason or "用户显式指定"
        print(f"{aid}|{d['name']}|{d['ruleKind']}|{rule_p}|{skill_p}|{why}")
    elif "auto" in want and reason:
        print(f"{aid}|{d['name']}|{d['ruleKind']}|{rule_p}|{skill_p}|{reason}")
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
    IFS='|' read -r aid aname akind arule askill areason <<< "$row"
    echo "  - $aid ($aname) [$areason]"
    [ "$aid" = "antigravity" ] && HAS_ANTIGRAVITY=1
  done
fi

if [ "$DRY_RUN" -eq 1 ]; then
  echo "[预览] 将同步通用技能目录: $TARGET_HOME/.agents/skills"
  for row in "${SELECTED_ROWS[@]}"; do
    IFS='|' read -r aid aname akind arule askill areason <<< "$row"
    echo "[预览] $aid -> 规则: $arule | 技能: $askill"
  done
  if [ "$HAS_ANTIGRAVITY" -eq 1 ]; then
    echo "[预览] 将部署 Antigravity 本体插件: $TARGET_HOME/.gemini/config/plugins/engineering-habits-kit"
  else
    echo "[预览] 未命中 Antigravity，跳过创建 .gemini/config/plugins/"
  fi
  exit 0
fi

backup_file() {
  local src="$1"
  if [ -f "$src" ]; then
    mkdir -p "$BACKUP_ROOT"
    local flat
    flat="$(echo "$src" | sed 's#[/:\\]#_#g; s/^_*//')"
    cp -p "$src" "$BACKUP_ROOT/$flat"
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
  [ -f "$target" ] && backup_file "$target"

  local begin_tag="<!-- BEGIN: engineering-habits-core -->"
  local end_tag="<!-- END: engineering-habits-core -->"

  if [ -n "$PY_BIN" ]; then
    "$PY_BIN" - "$target" "$core_file" "$begin_tag" "$end_tag" <<'PYEOF'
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
    else:
        sep = (old.rstrip() + "\n\n") if old.strip() else ""
        new = sep + block
        status = "APPENDED"
else:
    new = block
    status = "CREATED"
with open(target, "w", encoding="utf-8", newline="\n") as f:
    f.write(new)
print(status)
PYEOF
  else
    if [ -f "$target" ] && grep -q "$begin_tag" "$target" 2>/dev/null; then
      local tmp="${target}.tmp.$$"
      awk -v b="$begin_tag" -v e="$end_tag" '
        $0==b {skip=1; next}
        $0==e {skip=0; next}
        !skip {print}
      ' "$target" > "$tmp"
      mv "$tmp" "$target"
    fi
    {
      [ -s "$target" ] && printf "\n"
      printf "%s\n" "$begin_tag"
      cat "$core_file"
      printf "\n%s\n" "$end_tag"
    } >> "$target"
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
  [ -f "$target" ] && backup_file "$target"
  cp "$CORE_RULE_FILE" "$target"
  echo "WRITTEN"
}

# 1. 部署全量 Skill
SKILL_TARGETS=("$TARGET_HOME/.agents/skills")
for row in "${SELECTED_ROWS[@]}"; do
  IFS='|' read -r aid aname akind arule askill areason <<< "$row"
  seen=0
  for s in "${SKILL_TARGETS[@]}"; do
    [ "$s" = "$askill" ] && seen=1
  done
  [ "$seen" -eq 0 ] && SKILL_TARGETS+=("$askill")
done

for sd in "${SKILL_TARGETS[@]}"; do
  mkdir -p "$sd"
  cnt=0
  for sdir in "$SKILLS_SRC"/*/; do
    sname="$(basename "$sdir")"
    rm -rf "$sd/$sname"
    cp -R "${sdir%/}" "$sd/$sname"
    [ -f "$sd/$sname/SKILL.md" ] && cnt=$((cnt + 1))
  done
  echo "[已确认] 技能集 (${cnt} 个): $sd"
done

# 2. 仅在目标包含 Antigravity 时部署本体插件
if [ "$HAS_ANTIGRAVITY" -eq 1 ]; then
  PLUGIN_DST="$TARGET_HOME/.gemini/config/plugins/engineering-habits-kit"
  mkdir -p "$(dirname "$PLUGIN_DST")"
  rm -rf "$PLUGIN_DST"
  cp -R "$PLUGIN_SRC" "$PLUGIN_DST"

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
  if [ -f "$PLUGIN_DST/plugin.json" ] && [ -f "$PLUGIN_DST/assets/plugins-panel.html" ]; then
    echo "[已确认] 本体必装插件: $PLUGIN_DST (Node=${NODE_BIN:-未检测到})"
  else
    echo "[已失败] 本体必装插件验证失败: $PLUGIN_DST"
  fi
else
  echo "[已跳过] 未命中 Antigravity，跳过部署 .gemini/config/plugins/engineering-habits-kit"
fi

# 3. 落地各 Agent 常驻规则
for row in "${SELECTED_ROWS[@]}"; do
  IFS='|' read -r aid aname akind arule askill areason <<< "$row"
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
  fi
done

# 4. 可选插件拉取
if [ -n "$PLUGINS" ]; then
  MIRROR_PREFIX=""
  case "$MIRROR" in
    gh-proxy) MIRROR_PREFIX="https://gh-proxy.com/" ;;
    ghproxy-net) MIRROR_PREFIX="https://ghproxy.net/" ;;
  esac
  PLUGINS_BASE="$TARGET_HOME/.gemini/config/plugins"
  IFS=',' read -ra OPT_IDS <<< "$PLUGINS"
  for pid in "${OPT_IDS[@]}"; do
    repo=""
    dir_name=""
    case "$pid" in
      agy-fast) repo="https://github.com/INK-Q/agy-fast.git"; dir_name="agy-fast" ;;
      usage-monitor) repo="https://github.com/yuhuan-dev/antigravity-usage-monitor.git"; dir_name="usage-monitor" ;;
      *) echo "[已跳过] $pid: 请在插件选装页面查看引导或使用 Marketplace 卡片安装"; continue ;;
    esac
    dst_opt="$PLUGINS_BASE/$dir_name"
    if [ -d "$dst_opt/.git" ]; then
      git -C "$dst_opt" pull --ff-only >/dev/null 2>&1 && echo "[已确认] 选装插件 $pid 已更新: $dst_opt" || echo "[已失败] 选装插件 $pid 更新失败"
    elif [ ! -d "$dst_opt" ]; then
      git -c http.sslBackend=openssl -c http.version=HTTP/1.1 clone --filter=blob:none --single-branch "${MIRROR_PREFIX}${repo}" "$dst_opt" >/dev/null 2>&1 && echo "[已确认] 选装插件 $pid 已安装: $dst_opt" || echo "[已失败] 选装插件 $pid 拉取失败（可尝试 --mirror gh-proxy）"
    else
      echo "[已确认] 选装插件 $pid 已存在: $dst_opt"
    fi
  done
fi

echo ""
echo "=== 安装完成 ==="
if [ "$HAS_ANTIGRAVITY" -eq 1 ]; then
  echo "  1) Antigravity 内置面板：打开右侧栏 '+' -> '插件选装'，或在对话输入「打开插件选装管理面板」"
fi
echo "  - 通用离线选装页：$REPO_ROOT/plugins-portal/index.html"
echo "  - 终端命令行选装：python scripts/open_plugin_selector.py --cli"
[ -d "$BACKUP_ROOT" ] && echo "  - 自动备份位置：$BACKUP_ROOT"

if [ "$OPEN_PORTAL" -eq 1 ]; then
  if command -v xdg-open >/dev/null 2>&1; then
    xdg-open "$REPO_ROOT/plugins-portal/index.html" >/dev/null 2>&1 || true
  elif command -v open >/dev/null 2>&1; then
    open "$REPO_ROOT/plugins-portal/index.html" >/dev/null 2>&1 || true
  fi
fi
