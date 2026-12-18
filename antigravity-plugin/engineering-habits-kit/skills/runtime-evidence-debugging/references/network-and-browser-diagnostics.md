# 网络与浏览器诊断手册

## 1. 代理真实状态的四态模型与探针

不要只看单一信号判断代理是否生效，必须按以下四态检查：

| 状态 | 代理进程 | 系统代理开关 (`ProxyEnable`) | 本地端口 `LISTEN` | TUN 虚拟网卡 | 实际流量路径 |
|---|---|---|---|---|---|
| 真直连 | 无 | 0 | 无 | 无 | 全部直连 |
| 假在线 | 在 | 0 | 无（ConnectionRefused） | 无 | **直连**（最常见误判） |
| 系统代理 | 在 | 1 | 正在监听 | 无 | 仅遵循系统代理的客户端走代理 |
| TUN 全局 | 在/无 | 0 或 1 | 可无 | Up 状态 | 路由层全接管（注意 FakeDNS 对局域网探测域的干扰） |

### 验证本地端口是否为真 HTTP 代理
不要只看端口处于 `LISTEN`（代理软件往往还开了控制端口或非 HTTP 协议端口），发送 `CONNECT` 探针确认响应头是否为 `200 Connection established`：

```python
import socket

def is_http_proxy(host: str, port: int, target: str = "example.com:443") -> bool:
    try:
        with socket.create_connection((host, port), timeout=2.0) as s:
            s.sendall(f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n".encode())
            resp = s.recv(1024).decode("latin-1", errors="replace")
            return "200" in resp.splitlines()[0] and "established" in resp.lower()
    except OSError:
        return False
```

### 客户端代理继承差异对照
- **Windows PowerShell (`Invoke-WebRequest` / `Invoke-RestMethod`)**：默认继承 WinINET 系统代理。
- **原生 `curl.exe` / Python `urllib`**：默认不一定继承系统代理或随平台有差异，要走代理需显式传 `-x` 或 `ProxyHandler`；要强行直连用 `--noproxy "*"` 或 `ProxyHandler({})`。
- **Node.js / 沙箱注入的 `HTTP_PROXY`**：往往忽略 WinINET 而仅看环境变量；后台服务若在沙箱中拉起且不走代理，必须清空环境变量并追加 `NO_PROXY=*` / `no_proxy=*` 防止 `httpx` 等库回退读注册表后长期缓存失效端口。

## 2. 分层连通性测试与阻断识别

永远报告 `域名 + 失败层 (DNS/TCP/TLS/HTTP) + 原始错误码 + 当前代理/TUN 状态`，禁止只写「网络不通」。

1. **DNS 层**：对比系统解析结果与常用公共 DNS，注意 TUN 模式下 FakeDNS 返回的保留网段 IP。
2. **TCP 层**：`socket.create_connection((host, 443), timeout=5)`。若 TCP 超时，检查路由、防火墙或出口 IPv4/IPv6 差异（用 `curl.exe -4` 与 `curl.exe -6` 分别对比）。
3. **TLS 层**：TCP 通而 TLS 握手立刻被 Reset（如 `WinError 10054`）或超时，验证同 IP 下换一个普通域名作为 SNI：若普通域名能完成握手，可 100% 定性为按 SNI 的 DPI 拦截（非证书库损坏，也与具体语言无关）。
4. **证书检验**：报证书不可信时读取证书 `issuer`。若出现杀软/安全网关名称，属局部选择性 MITM；若是正常 CA（Let's Encrypt / DigiCert 等）报错则排查系统时间或中间链路。
5. **HTTP 状态码辨伪**：
   - `3xx`：检查 `Location` 目标域名，防止把运营商防劫持/拒绝提醒页当成站点正常重定向。
   - `403 / 429`：常见于共享出口 IP 被限流、风控或接口缺少鉴权头（如未配置令牌），须对比直连/换出口与带令牌状态后再定性。

## 3. 浏览器故障 vs 命令行探测

- `curl.exe` 与浏览器在以下四层存在隔离，禁止用 `curl` 返回 200 宣布浏览器已修好：
  1. 携带的 Cookie 与账号风控会话态；
  2. 传输协议差异（浏览器常优先走基于 UDP 443 的 HTTP/3 QUIC，而多数 CLI 默认走 TCP HTTP/1.1 或 HTTP/2）；
  3. 浏览器内置 DoH（DNS over HTTPS）与 `alt-svc` 缓存；
  4. 浏览器扩展与策略拦截。
- **廉价隔离对照法**：让用户在**无痕/隐私窗口**复测。无痕正常 = 扩展、Cookie 或缓存污染；无痕同样失败 = 网络栈或账号/地区风控。

## 4. SPA 动态页面与浏览器采集防错

1. **防误判空内容**：`web_fetch` 拿到大段 HTML 但缺少目标文字时，先检查是否只包含 `<script>` 与挂载节点骨架；若是，改用真实浏览器等待 hydration 完成后再取正文。
2. **hash 路由与刷新**：仅改变 URL `#hash` 的导航不会重新加载文档与脚本；修改前端后测试务必显式执行完整 `reload`。
3. **Shadow DOM 与 Canvas 抓图**：现代 Web 框架（如 Flutter Web）常将渲染元素藏在 `shadowRoot` 内部，普通 `document.querySelectorAll` 查不到时需递归遍历 `el.shadowRoot`；WebGL 画布取色应在 `requestAnimationFrame` 回调中即时拷贝。
4. **本地 iframe 预览隔离页**：在本地静态页用 `iframe` 预览跨站应用布局时，若目标依赖 WebAssembly 多线程，本地服务需返回 `Cross-Origin-Opener-Policy: same-origin` 与 `Cross-Origin-Embedder-Policy: credentialless` 响应头并配合 `<iframe credentialless>`。
5. **接口重入与取数原则**：监控动态接口时，同一接口常先发空壳预加载、再发完整数据；缓存响应体应按 payload 完整度保留最全那份，且区分「抓取异常 (`FETCH_FAILED`)」与「业务已下线/不存在 (`GONE`)」，禁止混为一谈。
