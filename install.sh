#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MIRROR="direct"
PLUGINS=""
AGENTS="auto"
HOME_OVERRIDE=""
OPEN_PORTAL=0

usage() {
  cat <<'EOF'
工程纪律与排障技能套件 —— macOS / Linux / Git Bash 安装器用法：
  bash install.sh [参数]

常用参数：
  --mirror direct|gh-proxy|ghproxy-net   拉取选装插件路线（默认 direct）
  --plugins id1,id2                      额外安装选装开源插件
  --agents auto|all|antigravity,qoder... 指定目标 Agent（默认 auto）
  --home <路径>                          覆盖默认目标用户主目录
  --open-portal                          安装完成后尝试打开离线插件选装页
  -h, --help                             显示帮助
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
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
PLUGIN_SRC="$REPO_ROOT/antigravity-plugin/engineering-habits-kit"
SKILLS_SRC="$REPO_ROOT/skills"

if [ ! -f "$CORE_RULE_FILE" ] || [ ! -d "$PLUGIN_SRC" ]; then
  echo "[错误] 仓库文件不完整，请在仓库根目录执行本脚本。" >&2
  exit 1
fi

echo "=== 工程纪律与排障技能套件安装报告 ==="
echo "目标主目录: $TARGET_HOME"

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
  if [ -f "$target" ] && grep -q "ai-habits sync\.py" "$target" 2>/dev/null; then
    echo "SKIPPED_SYNC"
    return 0
  fi
  mkdir -p "$(dirname "$target")"
  if [ -f "$target" ]; then
    backup_file "$target"
  fi

  local begin_tag="<!-- BEGIN: engineering-habits-core -->"
  local end_tag="<!-- END: engineering-habits-core -->"

  local py_bin=""
  for cand in python3 python; do
    if command -v "$cand" >/dev/null 2>&1 && "$cand" -c "import sys" >/dev/null 2>&1; then
      py_bin="$(command -v "$cand")"
      break
    fi
  done

  if [ -n "$py_bin" ]; then
    "$py_bin" - "$target" "$core_file" "$begin_tag" "$end_tag" <<'PYEOF'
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
    # 无 Python 时安全追加或创建（不破坏原有内容）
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
  if [ -f "$target" ] && grep -q "ai-habits sync\.py" "$target" 2>/dev/null; then
    echo "SKIPPED_SYNC"
    return 0
  fi
  mkdir -p "$(dirname "$target")"
  [ -f "$target" ] && backup_file "$target"
  cp "$CORE_RULE_FILE" "$target"
  echo "WRITTEN"
}

# 定义支持列表：id|名称|探测路径|规则类型|规则文件路径|Skill路径
DSH_HOME_VAL="${DSH_HOME:-$TARGET_HOME/.dsh}"
[ -n "$HOME_OVERRIDE" ] && DSH_HOME_VAL="$TARGET_HOME/.dsh"

AGENT_ROWS=(
  "antigravity|Antigravity|$TARGET_HOME/.gemini|marker|$TARGET_HOME/.gemini/GEMINI.md|$TARGET_HOME/.gemini/config/skills"
  "claude-code|Claude Code|$TARGET_HOME/.claude|marker|$TARGET_HOME/.claude/CLAUDE.md|$TARGET_HOME/.claude/skills"
  "codex|Codex|$TARGET_HOME/.codex|marker|$TARGET_HOME/.codex/AGENTS.md|$TARGET_HOME/.codex/skills"
  "opencode|OpenCode|$TARGET_HOME/.config/opencode|marker|$TARGET_HOME/.config/opencode/AGENTS.md|$TARGET_HOME/.config/opencode/skills"
  "kimi|Kimi Code|$TARGET_HOME/.kimi-code|marker|$TARGET_HOME/.kimi-code/AGENTS.md|$TARGET_HOME/.kimi-code/skills"
  "dsh|DeepSeek Harness|$DSH_HOME_VAL|marker|$DSH_HOME_VAL/AGENTS.md|$DSH_HOME_VAL/skills"
  "qoder|Qoder CN|$TARGET_HOME/.qoder-cn|standalone|$TARGET_HOME/.qoder-cn/rules/00-engineering-habits.md|$TARGET_HOME/.qoder-cn/skills"
  "workbuddy|WorkBuddy|$TARGET_HOME/.workbuddy|standalone|$TARGET_HOME/.workbuddy/rules/00-engineering-habits.md|$TARGET_HOME/.workbuddy/skills"
  "doubao|豆包电脑版|$TARGET_HOME/Doubao|marker|$TARGET_HOME/Doubao/AGENTS.md|$TARGET_HOME/Doubao/skills"
  "minimax|MiniMax Code|$TARGET_HOME/.minimax|marker|$TARGET_HOME/.minimax/AGENTS.md|$TARGET_HOME/.minimax/skills"
  "zcode|ZCode|$TARGET_HOME/.zcode|marker|$TARGET_HOME/.zcode/AGENTS.md|$TARGET_HOME/.zcode/skills"
  "trae|Trae / Trae CN|$TARGET_HOME/.trae-cn|standalone|$TARGET_HOME/.trae-cn/rules/00-engineering-habits.md|$TARGET_HOME/.trae-cn/skills"
)

SELECTED_ROWS=()
if [ "$AGENTS" = "all" ]; then
  SELECTED_ROWS=("${AGENT_ROWS[@]}")
elif [ "$AGENTS" = "auto" ]; then
  for row in "${AGENT_ROWS[@]}"; do
    IFS='|' read -r aid aname adetect akind arule askill <<< "$row"
    if [ -d "$adetect" ]; then
      SELECTED_ROWS+=("$row")
    fi
  done
  if [ ${#SELECTED_ROWS[@]} -eq 0 ]; then
    SELECTED_ROWS+=("${AGENT_ROWS[0]}")
  fi
else
  IFS=',' read -ra WANT_IDS <<< "$AGENTS"
  for row in "${AGENT_ROWS[@]}"; do
    IFS='|' read -r aid aname adetect akind arule askill <<< "$row"
    for w in "${WANT_IDS[@]}"; do
      if [ "$aid" = "$w" ]; then
        SELECTED_ROWS+=("$row")
      fi
    done
  done
fi

# 1. 部署全量 4 个 Skill
SKILL_TARGETS=("$TARGET_HOME/.agents/skills")
for row in "${SELECTED_ROWS[@]}"; do
  IFS='|' read -r aid aname adetect akind arule askill <<< "$row"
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

# 2. 部署必装本体插件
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

# 3. 落地各 Agent 常驻硬规则
for row in "${SELECTED_ROWS[@]}"; do
  IFS='|' read -r aid aname adetect akind arule askill <<< "$row"
  if [ "$akind" = "standalone" ]; then
    res="$(write_standalone_rule "$arule")"
  else
    res="$(upsert_marker_block "$arule" "$CORE_RULE_FILE")"
  fi
  if [ "$res" = "SKIPPED_SYNC" ]; then
    echo "[已跳过] $aname 硬规则（由本地 sync.py 托管）: $arule"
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
echo "=== 安装完成，后续选装插件入口 ==="
echo "  1) Antigravity 内置弹窗：打开右侧栏 '+' -> '插件选装'，或在对话输入「打开插件选装管理面板」"
echo "  2) 通用/中国 Agent 离线页：$REPO_ROOT/plugins-portal/index.html"
echo "  3) 终端命令行安装选装：python scripts/open_plugin_selector.py --cli"
[ -d "$BACKUP_ROOT" ] && echo "  4) 已修改文件的自动备份位置：$BACKUP_ROOT"

if [ "$OPEN_PORTAL" -eq 1 ]; then
  if command -v xdg-open >/dev/null 2>&1; then
    xdg-open "$REPO_ROOT/plugins-portal/index.html" >/dev/null 2>&1 || true
  elif command -v open >/dev/null 2>&1; then
    open "$REPO_ROOT/plugins-portal/index.html" >/dev/null 2>&1 || true
  fi
fi
