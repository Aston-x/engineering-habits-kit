# 测试与安全防线手册

## 1. 零污染测试设计模式

### 1.1 状态重定向与不可碰断言
测试套件必须在导入或触发被测模块写入之前，将所有配置、状态文件、索引库、日志目录重定向到独立临时路径，并在 `tearDown` 或测试结尾校验真实用户文件 `size` 与 `mtime` 增量严格为 0。

### 1.2 自动回收临时目录（`atexit` + 进程解锁）
裸调用 `tempfile.mkdtemp()` 会在测试中断或断言失败时在系统临时盘留下成千上万空壳目录：

```python
import atexit
import shutil
import tempfile

_CREATED_TMP_DIRS = []

def temp_dir(prefix: str = "test_work_") -> str:
    d = tempfile.mkdtemp(prefix=prefix)
    _CREATED_TMP_DIRS.append(d)
    return d

def _cleanup_tmp_dirs() -> None:
    for d in reversed(_CREATED_TMP_DIRS):
        shutil.rmtree(d, ignore_errors=True)

atexit.register(_cleanup_tmp_dirs)
```

- 清理涉及子进程的临时目录时，调用 `proc.kill()` 后**必须等待 `proc.wait(timeout=...)` 真退出解锁**再删，防止文件锁导致 `rm` 异常被空 `catch` 静默吞掉。
- 量化验收标准：执行测试套件前后分别统计系统临时目录中该项目前缀目录个数，**增量必须等于 0**。

### 1.3 派生路径用 `@property`，端口用内核分配
- 若类的 `__init__` 里预先拼接了 `self.index_path = self.dir / "index.json"`，调用方/测试覆盖了 `obj.dir = tmp` 却漏改 `index_path`，写操作会直接打到生产文件上。**所有派生路径必须定义为 `@property` 在访问时动态计算**。
- 测试服务或本地探针需要临时端口时，使用 `sock.bind(("127.0.0.1", 0))` 由 OS 内核分配空闲端口，杜绝写死端口号静默连到宿主机正在跑的同名服务上。

## 2. 真实基线与视觉/前端验收

1. **禁止同状态自比**：拿改动后同状态两张图对比，只能证明「当前页面稳定」，不能证明「效果没有劣化」。必须保留**改动前真实基线**的截图与关键量化指标（区域亮度、HSV 色偏、像素剖面），按同一维度定量比对。
2. **样式与前端渲染排查**：
   - 消融或调参向 DOM 注入 `display:none` 等 inline style 后，即使重启后端守护进程也不会清除这些残留样式，**每次测完必须完整刷新页面**。
   - 外层设了半透明毛玻璃（`backdrop-filter: blur`）却仍呈现死黑时，遍历检查内层或页面根元素是否存在 `alpha >= 0.9` 且深色实心打底元素。
   - 用 Playwright 等真实浏览器验证布局与静态资源加载，捕捉“接口全 200 但 CSS 优先级盖掉 Grid 或资源 404”的盲区。
3. **截图排他性**：GUI 窗口自动化截屏必须先压下除目标外的全部其它窗口；比较窗体所属 PID 时统一按字符串键比对（防止脚本语言中无符号整数与整型键查找错位）。

## 3. 安全边界：白名单、权限审计与清理门禁

### 3.1 白名单与路径守卫写法（表驱动测试必备）
- **常见两大漏洞**：
  1. `target.startswith(base_dir)` 前缀绕过：允许 `/work/repo` 时会错误放行 `/work/repo_evil`。
  2. 恒假失效：`base_dir = "/work/repo/"`（带尾斜杠），而 `os.path.abspath(target)` 去掉了尾斜杠，导致 `startswith` 永远返回 `False` 且不报错（安全检查形同虚设）。
- **安全写法**：
  ```python
  from pathlib import Path

  def is_path_allowed(target: str | Path, allowed_root: str | Path) -> bool:
      try:
          Path(target).resolve().relative_to(Path(allowed_root).resolve())
          return True
      except ValueError:
          return False

  def is_domain_allowed(host: str, allowed_domains: set[str]) -> bool:
      h = host.strip(".").lower()
      return any(h == d or h.endswith("." + d) for d in (x.lower() for x in allowed_domains))
  ```
- **交付强制附表驱动用例**：覆盖「精确命中 / 同前缀兄弟目录或域名(`evil-example.com`) / 伪装子域后缀(`example.com.evil.net`) / 尾点与大小写 / 空值与非法输入」。

### 3.2 管理员/白名单配置双维度审计
- 只解析结构化字典会漏掉配置文件中被 `#` 注释掉的历史授权行（往往记录着「临时停用」风险项）。
- **空列表语义区分**：在权限配置中，`allowed_groups = []` 或 `admin_users = []` 常意味着「全开放/无保护」而非「空集禁止」，绝不能对所有字段套用相同的空列表默认假定。

### 3.3 清理脚本防护与三层恢复校验
- 全局清理或归档脚本**必须先声明「活跃生产目录」白名单**并显式跳过，严禁仅靠文件名或后缀启发式规则搬迁目录。
- 一旦误搬并恢复目录，必须通过三层验证：① `sha256` 与隔离区原件逐文件对账；② 全部脚本过语法编译；③ **业务指纹全量验证**（用恢复后代码重算全库核心输出指纹并与历史清单 100% 核对）。

### 3.4 破坏性剔除工具的「无法判定」状态
- 做下线清理/状态剔除时，将**「无法获取权威在售列表/网络异常」**显式设为 `UNKNOWN`（无法判定），仅当拿到确定失效证据才执行删除；并在测试套件中加入「全源断网/空响应时保留全部条目」的回归断言。

## 4. 插件、配置生成与无依赖集成防呆

1. **插件组件声明校验**：「装上不报错」不代表「组件已注册运行」。交付任何插件前必须用宿主框架自身的发现/注册引擎扫描一遍清单，确认所有事件监听器和指令真正进入路由表；对外暴露的工具 Schema 中数组类型参数务必完整声明 `items_schema`，避免阻塞宿主推理循环。
2. **配方与提示词库同步**：提示词版本迭代时由脚本从代码自动生成对应配方说明与映射表，并在生成阶段校验数量与名称双向一致（禁止手抄引发“风格名与实际配方悄悄脱节”）。
3. **不擅自引入重型脚手架**：项目已有测试或运行工具（如现成脚本/Makefile）时优先复用；依赖包变更先读 `package.json` / `pyproject.toml` / `requirements.txt` 与 lockfile 确认，未列出需要新增时先征求用户同意。
4. **无依赖标准库批量调 LLM**：交付独立辅助脚本时，可用 Python 标准库 `urllib.request` POST `{baseURL}/chat/completions`（简单固定结构的 YAML 可用缩进扫描提取，注意同级块截断和子键深度）；正式跑批前探测首个模型确认不返回空内容；批量翻译判定“是否已是目标语言”用字符占比阈值（如目标语言汉字 ≥3 个且占非空白字符 ≥35%），防止中英混排被漏翻。
