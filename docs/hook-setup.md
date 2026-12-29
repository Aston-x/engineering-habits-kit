# Generic Hook Integration Guide (`command_guard.py`)

[English](#english) | [简体中文](#简体中文)

> **Scope**: `install.bat` / `install.ps1` / `install.sh` deploy baseline rules and skill scripts only—they **never modify private client hook configuration files automatically**. Use this guide to wire `command_guard.py` into any AI coding agent client that supports external pre-execution hooks (such as `PreToolUse` / pre-command hooks).

---

<a id="english"></a>

## English

### 1. Why Manual Hook Wiring Is Required

Agent clients store hook definitions in different private locations and JSON schemas. Rather than mutating client-specific configs blindly, `command_guard.py` exposes a stable, dependency-free **stdin/stdout JSON protocol** and **CLI exit-code contract** so you can integrate it into any host that invokes an external command before tool execution.

### 2. Protocol & Exit-Code Contract

#### A. Hook Stdin / Stdout Mode (Default)

When invoked without `--check-cmd` or `--check-path`, `command_guard.py` reads one UTF-8 JSON object from `stdin` (via `sys.stdin.buffer`), evaluates all commands and write paths in the payload, and writes one JSON decision object to `stdout` (process exit code `0` so host hook runners parse the JSON decision cleanly):

**Supported input shapes** (all read-only, fail-closed on empty stdin, malformed JSON, or non-object roots):

```json
{
  "cwd": "/path/to/workspace",
  "toolCall": {
    "name": "run_command",
    "args": {
      "CommandLine": "git push --force origin main"
    }
  }
}
```

Or generic `tool_name` / `tool_input` format:

```json
{
  "cwd": "/path/to/workspace",
  "tool_name": "Bash",
  "tool_input": {
    "command": "rm -rf /"
  }
}
```

Also parses write/edit tools (`write_file`, `edit_file`, `delete_file`, `move_file`, `Write`, `Edit`, `MultiEdit`) and structured batch MCP calls (`run_checks`, `apply_edits`).

**Output JSON contract**:

| Decision | Meaning | Example Output |
| :--- | :--- | :--- |
| `allow` | No hard-deny or approval-required rule matched | `{"decision": "allow"}` |
| `force_ask` | High-impact action requiring explicit human approval (or `ask` / `deny` via `--ask-mode`) | `{"decision": "force_ask", "reason": "[command-guard] ..."}` |
| `deny` | Hard-denied command/path, breaker self-protection trigger, or fail-closed parse/input error | `{"decision": "deny", "reason": "[command-guard] ..."}` |

#### B. Direct CLI Check Mode (`--check-cmd` / `--check-path`)

Useful for shell wrappers, CI scripts, or quick local verification:

| Decision | CLI Exit Code | Meaning |
| :--- | :---: | :--- |
| `allow` | `0` | Permitted |
| `force_ask` | `1` | High-impact action blocked from silent execution (requires approval) |
| `deny` | `2` | Hard deny (including breaker tampering / `--reset-breaker` / malformed path) |

### 3. Key Runtime Flags

| Flag | Default | Purpose |
| :--- | :--- | :--- |
| `--ask-mode force_ask\|ask\|deny` | `force_ask` | Decision returned for approval-tier actions (e.g., `git reset --hard`, `git clean -fdx`, `pwsh -EncodedCommand`). Use `--ask-mode deny` for unattended/non-interactive runs. |
| `--no-win-shell` | off (Windows rules active only when `os.name == "nt"`) | Disable Windows-only bare `curl`/`python`/`powershell.exe` restrictions while keeping all cross-platform security checks active. |
| `--breaker-state-file <path>` | built-in filenames only | Protect an additional custom `verify_delta.py --state-file` path against in-band modification or deletion. |
| `--disable-flag <path>` | none | Emergency bypass flag file (managed outside the guarded agent; in-band writes to this file are hard-denied). |

### 4. Generic Integration Templates

> Replace `<python>` with your explicit Python 3 interpreter path and `<guard-script>` with the installed `command_guard.py` path (for example `~/.agents/skills/cross-agent-rules-sync/scripts/command_guard.py` or `skills/cross-agent-rules-sync/scripts/command_guard.py` inside a cloned repository). Consult your client's official hook documentation for the exact hook key names and timeout settings.

**Interactive workstation hook command (standard tiered policy):**

```bash
<python> <guard-script> --ask-mode force_ask
```

**Unattended / strict CI or sandbox hook command (escalate `force_ask` to hard `deny` and protect a custom breaker state file):**

```bash
<python> <guard-script> --ask-mode deny --breaker-state-file ".git/.verify-delta-state.json"
```

**Smoke-test your hook command via stdin before wiring it into a client:**

```bash
printf '%s' '{"toolCall":{"name":"run_command","args":{"CommandLine":"git push --force origin main"}}}' \
  | python skills/cross-agent-rules-sync/scripts/command_guard.py
```

Expected output:

```json
{"decision": "deny", "reason": "[command-guard] 命中默认分支或未限定分支的 git push 强推/删分支硬拒线"}
```

### 5. Host-Side Failure Semantics

`command_guard.py` itself is fail-closed: empty stdin, invalid JSON, non-object payloads, or uncaught internal exceptions always return `{"decision": "deny", ...}`. However, **if your host client fails open when an external hook process times out or crashes**, that behavior is controlled by the host—not the script. Keep hook timeouts generous enough for Python startup, verify how your host handles hook crashes, and pair application-layer hooks with an OS-level sandbox for strong isolation (see [../tests/security_guard/KNOWN_BOUNDARIES.md](../tests/security_guard/KNOWN_BOUNDARIES.md)).

---

<a id="简体中文"></a>

## 简体中文

### 1. 为什么需要手动接入 Hook

不同 AI 编程客户端的私有 Hook 配置路径与字段结构各不相同。`install.bat` / `install.ps1` / `install.sh` 默认仅部署通用规则与技能脚本，**绝不擅自改写各客户端私有 Hook 配置**。`command_guard.py` 提供零第三方依赖的标准 **stdin/stdout JSON 协议** 与 **CLI 退出码契约**，可接入任何支持外部前置命令钩子（如 `PreToolUse`）的宿主。

### 2. 协议与退出码契约

#### A. Hook 标准输入输出模式（默认）

未传 `--check-cmd` / `--check-path` 时，`command_guard.py` 以二进制 UTF-8（`sys.stdin.buffer`）读取一段 JSON 载荷，逐段检查命令与写路径后输出单行 JSON 决策（进程返回码 `0`，便于宿主 Hook 执行器稳定解析返回体）。遇到空输入、非法 JSON、顶层非对象或内部异常时严格按 **fail-closed** 返回 `deny`。

支持两种常见载荷结构（覆盖 `run_command` / `Bash`、各类写/编辑/删/移动文件工具及结构化批量 MCP 工具 `run_checks` / `apply_edits`）：

- `{"cwd": "...", "toolCall": {"name": "run_command", "args": {"CommandLine": "..."}}}`
- `{"cwd": "...", "tool_name": "Bash", "tool_input": {"command": "..."}}`

输出判定值：
- `{"decision": "allow"}`：未命中硬拒线或需授权操作；
- `{"decision": "force_ask", "reason": "..."}`：高影响操作，须先向用户说明风险并获授权（可通过 `--ask-mode deny` 升级为硬拒）；
- `{"decision": "deny", "reason": "..."}`：命中硬拒线、熔断器自保规则或载荷异常（fail-closed）。

#### B. 命令行直检模式（`--check-cmd` / `--check-path`）

适合外部脚本封装、CI 检查或本地快速验证，退出码定义如下：
- `0`：`allow`（放行）
- `1`：`force_ask`（拦截自动执行，需人工确认）
- `2`：`deny`（硬拒，含熔断状态篡改、`--reset-breaker` 与非法路径）

### 3. 常用运行参数

- `--ask-mode force_ask|ask|deny`：指定需授权级操作（如 `git reset --hard`、`git clean -fdx`、`pwsh -EncodedCommand`）的返回决策；无人值守场景建议传 `--ask-mode deny`。
- `--no-win-shell`：关闭 Windows 专有别名/裸解释器约束，保留全部跨平台安全拦截。
- `--breaker-state-file <路径>`：除内置标准熔断状态文件名（如 `.verify-delta-state.json`）外，额外声明受保护的自定义熔断状态文件路径。
- `--disable-flag <路径>`：紧急旁路开关文件（应仅由人工在受控护栏之外创建；带内写入该文件会被硬拒）。

### 4. 通用接入模板与接入前冒烟测试

请参照你所用客户端的官方文档核对私有 Hook 配置键名与超时参数，并将下列命令配置为前置工具钩子（将 `<python>` 替换为明确 Python 3 路径，`<guard-script>` 替换为本机 `command_guard.py` 路径）：

- 交互开发模式：`<python> <guard-script> --ask-mode force_ask`
- 无人值守/严格模式：`<python> <guard-script> --ask-mode deny --breaker-state-file ".git/.verify-delta-state.json"`

接入客户端前，可先在本地用管道做一次 stdin 冒烟验证：

```bash
printf '%s' '{"toolCall":{"name":"run_command","args":{"CommandLine":"git push --force origin main"}}}' \
  | python skills/cross-agent-rules-sync/scripts/command_guard.py
```

### 5. 宿主侧故障策略说明

`command_guard.py` 自身始终 fail-closed，但**若宿主客户端在外部 Hook 超时或进程崩溃时选择默认放行（host fail-open）**，应用层脚本无法覆盖宿主层决策。建议合理设置 Hook 超时、核验宿主故障策略，并在高安全需求场景配合操作系统级沙箱使用（完整能力边界见 [../tests/security_guard/KNOWN_BOUNDARIES.md](../tests/security_guard/KNOWN_BOUNDARIES.md)）。
