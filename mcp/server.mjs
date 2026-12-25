#!/usr/bin/env node
/**
 * 零依赖 MCP App 服务端（基于 SEP-1865 / Antigravity MCP Apps）。
 * - 对模型仅暴露 1 个工具 `open_plugin_manager`，挂载 ui://habits/plugins-panel.html；
 * - 后台状态读取与选装安装工具设 `visibility: ["app"]`，对模型隐身，不消耗上下文工具预算。
 */

import { execFile } from 'node:child_process';
import { accessSync, constants, existsSync, mkdirSync, readdirSync, readFileSync, rmSync, statSync } from 'node:fs';
import { homedir } from 'node:os';
import { dirname, isAbsolute, join, relative, resolve } from 'node:path';
import readline from 'node:readline';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';

const execFileAsync = promisify(execFile);

const __dirname = dirname(fileURLToPath(import.meta.url));
const PLUGIN_ROOT = resolve(__dirname, '..');

const APP_URI = 'ui://habits/plugins-panel.html';
const SUPPORTED_VERSIONS = new Set([
  '2025-11-25',
  '2025-06-18',
  '2025-03-26',
  '2024-11-05',
]);

function readJsonSafe(path) {
  try {
    if (existsSync(path)) {
      return JSON.parse(readFileSync(path, 'utf8'));
    }
  } catch {
    // 忽略读取异常
  }
  return null;
}

function getCatalog() {
  const candidates = [
    join(PLUGIN_ROOT, 'assets', 'plugins-catalog.json'),
    join(PLUGIN_ROOT, 'plugins-catalog.json'),
    resolve(PLUGIN_ROOT, 'antigravity-plugin', 'engineering-habits-kit', 'assets', 'plugins-catalog.json'),
    resolve(PLUGIN_ROOT, '..', '..', 'plugins-catalog.json'),
  ];
  for (const p of candidates) {
    const data = readJsonSafe(p);
    if (data && data.corePlugin) return data;
  }
  return { corePlugin: { id: 'engineering-habits-kit', name: '工程纪律与排障技能套件' }, mirrors: [], optionalPlugins: [] };
}

function getPluginsBaseDir() {
  return join(homedir(), '.gemini', 'config', 'plugins');
}

function isValidPluginInstalled(pluginDir) {
  try {
    if (!existsSync(pluginDir) || !statSync(pluginDir).isDirectory()) return false;
    const manifestPath = join(pluginDir, 'plugin.json');
    if (!existsSync(manifestPath) || !statSync(manifestPath).isFile()) return false;
    const data = JSON.parse(readFileSync(manifestPath, 'utf8'));
    return !!(data && typeof data === 'object' && !Array.isArray(data) && typeof data.name === 'string' && data.name.trim());
  } catch {
    return false;
  }
}

function detectInstalledPlugins(catalog) {
  const pluginsDir = getPluginsBaseDir();
  const result = {};
  const coreId = catalog.corePlugin?.id || 'engineering-habits-kit';
  result[coreId] = isValidPluginInstalled(join(pluginsDir, coreId));

  for (const p of catalog.optionalPlugins || []) {
    const dirName = p.pluginDirName || (p.id === 'antigravity-chinese' ? 'chinese-toolkit' : '');
    if (dirName && isSafeSingleDirName(dirName)) {
      result[p.id] = isValidPluginInstalled(join(pluginsDir, dirName));
    } else {
      result[p.id] = false;
    }
  }
  return result;
}

function isCommandInPath(cmdName) {
  if (!cmdName) return false;
  const pathEnv = process.env.PATH || '';
  const sep = process.platform === 'win32' ? ';' : ':';
  const rawPathext = process.env.PATHEXT || '.COM;.EXE;.BAT;.CMD';
  const exts = process.platform === 'win32'
    ? [...new Set(['', ...rawPathext.split(';').map((e) => e.trim()).filter(Boolean)])]
    : [''];
  for (const rawDir of pathEnv.split(sep)) {
    const dir = rawDir.trim().replace(/^"|"$/g, '');
    if (!dir) continue;
    for (const ext of exts) {
      const fp = join(dir, cmdName + ext);
      if (!existsSync(fp)) continue;
      if (process.platform === 'win32') return true;
      try {
        accessSync(fp, constants.X_OK);
        return true;
      } catch {
        // 无执行权限，继续探测下一个候选
      }
    }
  }
  return false;
}

function getAgentsMap() {
  const candidates = [
    join(PLUGIN_ROOT, 'assets', 'agents-map.json'),
    join(PLUGIN_ROOT, 'agents-map.json'),
    resolve(PLUGIN_ROOT, 'antigravity-plugin', 'engineering-habits-kit', 'assets', 'agents-map.json'),
    resolve(PLUGIN_ROOT, '..', '..', 'agents-map.json'),
  ];
  for (const p of candidates) {
    const data = readJsonSafe(p);
    if (data && Array.isArray(data.agents)) return data.agents;
  }
  return [];
}

function hasAnyFileInDir(dirPath, maxDepth = 3) {
  if (maxDepth < 0) return false;
  try {
    if (!existsSync(dirPath) || !statSync(dirPath).isDirectory()) return false;
    for (const name of readdirSync(dirPath)) {
      const child = join(dirPath, name);
      const st = statSync(child);
      if (st.isFile()) return true;
      if (st.isDirectory() && hasAnyFileInDir(child, maxDepth - 1)) return true;
    }
    return false;
  } catch {
    return false;
  }
}

function detectAgents() {
  const home = homedir();
  const defs = getAgentsMap();
  const detected = [];
  for (const d of defs) {
    let base = home;
    if (d.envHome && process.env[d.envHome]) {
      base = process.env[d.envHome];
    } else if (d.defaultHome) {
      base = join(home, d.defaultHome);
    }
    let hit = (d.probePaths || []).some((rp) => {
      const fp = join(base, rp);
      try {
        if (!existsSync(fp)) return false;
        const st = statSync(fp);
        if (st.isDirectory()) return hasAnyFileInDir(fp);
        return st.isFile();
      } catch {
        return false;
      }
    });
    if (!hit && (d.probeCmds || []).some((c) => isCommandInPath(c))) {
      hit = true;
    }
    if (!hit && d.probeNonEmptyDir) {
      const nd = join(base, d.probeNonEmptyDir);
      if (hasAnyFileInDir(nd)) hit = true;
    }
    if (hit) detected.push(d.name || d.id);
  }
  return detected;
}

function getStatusPayload() {
  const catalog = getCatalog();
  return {
    catalog,
    installedPlugins: detectInstalledPlugins(catalog),
    detectedAgents: detectAgents(),
  };
}

function loadPanelHtml() {
  const customHtml = (process.env.HABITS_ALLOW_CUSTOM_PANEL_HTML === '1' && process.env.HABITS_PANEL_HTML)
    ? resolve(process.env.HABITS_PANEL_HTML)
    : '';
  const candidates = [
    customHtml,
    join(PLUGIN_ROOT, 'assets', 'plugins-panel.html'),
    resolve(PLUGIN_ROOT, 'antigravity-plugin', 'engineering-habits-kit', 'assets', 'plugins-panel.html'),
    resolve(PLUGIN_ROOT, '..', '..', 'antigravity-plugin', 'engineering-habits-kit', 'assets', 'plugins-panel.html'),
  ].filter(Boolean);

  for (const p of candidates) {
    if (existsSync(p)) {
      return readFileSync(p, 'utf8');
    }
  }
  throw new Error('找不到 plugins-panel.html 面板资源');
}

function isSafeSingleDirName(name) {
  return typeof name === 'string' && /^[A-Za-z0-9._-]+$/.test(name) && name !== '.' && name !== '..' && !name.includes('..');
}

function gitSslArgs() {
  return process.platform === 'win32'
    ? ['-c', 'http.sslBackend=openssl', '-c', 'http.version=HTTP/1.1']
    : [];
}

async function installGitPlugins(pluginIds, mirrorId = 'direct') {
  const catalog = getCatalog();
  if (!Array.isArray(pluginIds)) {
    const payload = getStatusPayload();
    payload.results = [{ id: 'invalid', ok: false, message: '参数 pluginIds 必须为数组' }];
    return payload;
  }
  const mirrors = catalog.mirrors || [];
  const mirror = mirrors.find((m) => m.id === mirrorId);
  if (!mirror) {
    const payload = getStatusPayload();
    payload.results = pluginIds.map((pid) => ({ id: String(pid), ok: false, message: `未知镜像路线: ${mirrorId}` }));
    return payload;
  }
  const prefix = mirror ? (mirror.prefix || '') : '';
  const pluginsDir = resolve(getPluginsBaseDir());
  mkdirSync(pluginsDir, { recursive: true });

  const results = [];
  for (const pid of pluginIds) {
    const spec = (catalog.optionalPlugins || []).find((x) => x.id === pid);
    if (!spec || spec.installKind !== 'git-plugin' || !spec.repoUrl || !isSafeSingleDirName(spec.pluginDirName)) {
      results.push({ id: String(pid), ok: false, message: '非可直装的开源插件条目或目录名非法' });
      continue;
    }

    const targetDir = resolve(pluginsDir, spec.pluginDirName);
    const relCheck = relative(pluginsDir, targetDir);
    if (!relCheck || relCheck.startsWith('..') || isAbsolute(relCheck)) {
      results.push({ id: String(pid), ok: false, message: '目标目录超出插件根目录边界' });
      continue;
    }

    const cloneUrl = prefix + spec.repoUrl;
    const pinnedRef = typeof spec.ref === 'string' && spec.ref.trim() ? spec.ref.trim() : '';
    const pinnedCommit = typeof spec.commit === 'string' && /^[0-9a-f]{40}$/i.test(spec.commit.trim()) ? spec.commit.trim().toLowerCase() : '';
    try {
      if (existsSync(join(targetDir, '.git'))) {
        if (pinnedCommit) {
          const { stdout } = await execFileAsync('git', ['-C', targetDir, 'rev-parse', 'HEAD'], { timeout: 15000, windowsHide: true });
          const curSha = stdout.trim().toLowerCase();
          if (curSha === pinnedCommit) {
            results.push({ id: pid, ok: true, message: `已安装且匹配锁定版本 (${pinnedRef || pinnedCommit.slice(0, 8)})` });
          } else {
            const { stdout: dirtyOut } = await execFileAsync('git', ['-C', targetDir, 'status', '--porcelain'], { timeout: 15000, windowsHide: true });
            if (dirtyOut.trim()) {
              results.push({ id: pid, ok: true, message: `已存在仓库且有未提交改动（当前 ${curSha.slice(0, 8)}，清单锁定 ${pinnedCommit.slice(0, 8)}，保持本地不动）` });
            } else if (pinnedRef) {
              const prevHead = curSha;
              if (prefix) {
                await execFileAsync('git', ['-C', targetDir, 'remote', 'set-url', 'origin', cloneUrl], { timeout: 10000, windowsHide: true });
              }
              try {
                await execFileAsync('git', [...gitSslArgs(), '-C', targetDir, 'fetch', '--depth', '1', 'origin', pinnedRef], { timeout: 90000, windowsHide: true });
                const { stdout: fetchShaOut } = await execFileAsync('git', ['-C', targetDir, 'rev-parse', 'FETCH_HEAD'], { timeout: 15000, windowsHide: true });
                const fetchSha = fetchShaOut.trim().toLowerCase();
                if (fetchSha !== pinnedCommit) {
                  results.push({ id: pid, ok: false, message: `远端版本 SHA 校验不一致（期望 ${pinnedCommit.slice(0, 8)}，实得 ${fetchSha.slice(0, 8)}），未切换` });
                } else {
                  await execFileAsync('git', ['-C', targetDir, 'checkout', '--detach', 'FETCH_HEAD'], { timeout: 30000, windowsHide: true });
                  results.push({ id: pid, ok: true, message: `已从 ${prevHead.slice(0, 8)} 平滑升级至锁定版本 ${pinnedRef}` });
                }
              } finally {
                if (prefix) {
                  try { await execFileAsync('git', ['-C', targetDir, 'remote', 'set-url', 'origin', spec.repoUrl], { timeout: 10000, windowsHide: true }); } catch {}
                }
              }
            } else {
              results.push({ id: pid, ok: true, message: `已存在仓库（当前 ${curSha.slice(0, 8)}，目录清单锁定 ${pinnedCommit.slice(0, 8)}，保持本地不动）` });
            }
          }
        } else {
          await execFileAsync('git', ['-C', targetDir, 'pull', '--ff-only'], { timeout: 90000, windowsHide: true });
          results.push({ id: pid, ok: true, message: '已拉取更新' });
        }
      } else if (existsSync(targetDir)) {
        if (isValidPluginInstalled(targetDir)) {
          results.push({ id: pid, ok: true, message: '目标目录已存在且含合法 plugin.json（保持不动）' });
        } else {
          results.push({ id: pid, ok: false, message: '目标目录已存在但既非 Git 仓库也不含合法 plugin.json' });
        }
      } else {
        const cloneArgs = pinnedRef
          ? [...gitSslArgs(), 'clone', '--branch', pinnedRef, '--depth', '1', cloneUrl, targetDir]
          : [...gitSslArgs(), 'clone', '--filter=blob:none', '--single-branch', cloneUrl, targetDir];
        try {
          await execFileAsync('git', cloneArgs, { timeout: 120000, windowsHide: true });
        } catch (cloneErr) {
          try { rmSync(targetDir, { recursive: true, force: true }); } catch {}
          throw cloneErr;
        }
        if (!isValidPluginInstalled(targetDir)) {
          try { rmSync(targetDir, { recursive: true, force: true }); } catch {}
          results.push({ id: pid, ok: false, message: '拉取完成但缺少合法 plugin.json（已清理半成品目录）' });
        } else if (pinnedCommit) {
          const { stdout } = await execFileAsync('git', ['-C', targetDir, 'rev-parse', 'HEAD'], { timeout: 15000, windowsHide: true });
          const curSha = stdout.trim().toLowerCase();
          if (curSha !== pinnedCommit) {
            try { rmSync(targetDir, { recursive: true, force: true }); } catch {}
            results.push({ id: pid, ok: false, message: `提交 SHA 校验不一致（期望 ${pinnedCommit.slice(0, 8)}，实得 ${curSha.slice(0, 8)}，已清理残留目录）` });
          } else {
            if (prefix) {
              try { await execFileAsync('git', ['-C', targetDir, 'remote', 'set-url', 'origin', spec.repoUrl], { timeout: 10000, windowsHide: true }); } catch {}
            }
            results.push({ id: pid, ok: true, message: `安装成功（已校验 ${pinnedRef || curSha.slice(0, 8)}）` });
          }
        } else {
          if (prefix) {
            try { await execFileAsync('git', ['-C', targetDir, 'remote', 'set-url', 'origin', spec.repoUrl], { timeout: 10000, windowsHide: true }); } catch {}
          }
          results.push({ id: pid, ok: true, message: '安装成功' });
        }
      }
    } catch (err) {
      const msg = (err?.stderr || err?.message || String(err)).trim().slice(0, 220);
      results.push({ id: pid, ok: false, message: msg });
    }
  }

  const payload = getStatusPayload();
  payload.results = results;
  return payload;
}

const TOOLS = [
  {
    name: 'open_plugin_manager',
    title: '打开插件选装管理弹窗',
    description: '打开工程纪律套件的内置插件选装管理面板，查看必装插件、选装开源/市场插件及中国 Agent 终端安装命令。',
    inputSchema: {
      type: 'object',
      properties: {},
      additionalProperties: false,
    },
    _meta: {
      ui: {
        resourceUri: APP_URI,
      },
      'com.google.antigravity/ui': {
        entrypoints: [
          { type: 'aux_pane', title: '插件选装', hideFloatingComposer: true },
          { type: 'global', title: '插件选装' },
        ],
      },
    },
  },
  {
    name: 'get_catalog_status',
    title: '读取插件清单与本地安装状态',
    description: '仅供插件弹窗前端读取清单与本机已探测插件状态。',
    inputSchema: {
      type: 'object',
      properties: {},
      additionalProperties: false,
    },
    _meta: {
      ui: {
        visibility: ['app'],
      },
    },
  },
  {
    name: 'install_optional_plugins',
    title: '安装选中的开源选装插件',
    description: '仅供插件弹窗前端调用，按直连或国内镜像拉取白名单选装插件到本地插件目录。',
    inputSchema: {
      type: 'object',
      properties: {
        pluginIds: {
          type: 'array',
          items: { type: 'string' },
        },
        mirrorId: { type: 'string' },
      },
      required: ['pluginIds'],
      additionalProperties: false,
    },
    _meta: {
      ui: {
        visibility: ['app'],
      },
    },
  },
];

async function handleRequest(msg) {
  if (!msg || typeof msg !== 'object' || Array.isArray(msg)) return null;
  const hasId = Object.prototype.hasOwnProperty.call(msg, 'id') && msg.id !== undefined;
  if (!hasId) return null;
  if (msg.id !== null && typeof msg.id !== 'string' && typeof msg.id !== 'number') {
    return { jsonrpc: '2.0', id: null, error: { code: -32600, message: 'Invalid Request id' } };
  }

  const id = msg.id;
  const method = String(msg.method || '');
  const params = (msg.params && typeof msg.params === 'object' && !Array.isArray(msg.params)) ? msg.params : {};

  try {
    if (method === 'initialize') {
      const reqVer = String(params.protocolVersion || '').trim();
      const protocolVersion = SUPPORTED_VERSIONS.has(reqVer) ? reqVer : '2025-03-26';
      return {
        jsonrpc: '2.0',
        id,
        result: {
          protocolVersion,
          capabilities: {
            tools: {},
            resources: {},
          },
          serverInfo: {
            name: 'engineering-habits-panel',
            version: String(getCatalog().version || '2.1.1'),
          },
        },
      };
    }

    if (method === 'ping') {
      return { jsonrpc: '2.0', id, result: {} };
    }

    if (method === 'tools/list') {
      return { jsonrpc: '2.0', id, result: { tools: TOOLS } };
    }

    if (method === 'resources/list') {
      return {
        jsonrpc: '2.0',
        id,
        result: {
          resources: [
            {
              uri: APP_URI,
              name: '插件选装管理面板',
              description: '跟随系统主题的插件选装与命令适配界面',
              mimeType: 'text/html;profile=mcp-app',
              _meta: { ui: { prefersBorder: false } },
            },
          ],
        },
      };
    }

    if (method === 'resources/templates/list') {
      return { jsonrpc: '2.0', id, result: { resourceTemplates: [] } };
    }

    if (method === 'resources/read') {
      if (params.uri !== APP_URI) {
        return { jsonrpc: '2.0', id, error: { code: -32602, message: `未知资源 URI: ${params.uri}` } };
      }
      const html = loadPanelHtml();
      return {
        jsonrpc: '2.0',
        id,
        result: {
          contents: [
            {
              uri: APP_URI,
              mimeType: 'text/html;profile=mcp-app',
              text: html,
              _meta: { ui: { prefersBorder: false } },
            },
          ],
        },
      };
    }

    if (method === 'tools/call') {
      const name = String(params.name || '');
      const args = params.arguments || {};

      if (name === 'open_plugin_manager' || name === 'get_catalog_status') {
        const sc = getStatusPayload();
        const optInstalled = (sc.catalog.optionalPlugins || []).filter((p) => sc.installedPlugins[p.id]).length;
        const total = (sc.catalog.optionalPlugins || []).length;
        return {
          jsonrpc: '2.0',
          id,
          result: {
            content: [
              {
                type: 'text',
                text: `已打开插件选装管理面板（已安装选装插件 ${optInstalled}/${total}，已探测本机 Agent：${sc.detectedAgents.join('、') || '暂无'}）。`,
              },
            ],
            structuredContent: sc,
          },
        };
      }

      if (name === 'install_optional_plugins') {
        const sc = await installGitPlugins(args.pluginIds, args.mirrorId === undefined ? 'direct' : args.mirrorId);
        const list = Array.isArray(sc.results) ? sc.results : [];
        const okCount = list.filter((r) => r.ok).length;
        const failCount = list.length - okCount;
        const summary = list.length === 0
          ? '未提供待安装插件。'
          : (failCount === 0
            ? `选装插件全部处理成功 (${okCount}/${list.length})。`
            : (okCount === 0
              ? `选装插件全部失败 (0/${list.length})：${list.map((r) => `${r.id}: ${r.message}`).join('；')}`
              : `选装插件部分成功 (${okCount}/${list.length}，失败 ${failCount})。`));
        return {
          jsonrpc: '2.0',
          id,
          result: {
            isError: failCount > 0 && okCount === 0,
            content: [{ type: 'text', text: summary }],
            structuredContent: sc,
          },
        };
      }

      return { jsonrpc: '2.0', id, error: { code: -32601, message: `未知工具: ${name}` } };
    }

    if (method === 'prompts/list') {
      return { jsonrpc: '2.0', id, result: { prompts: [] } };
    }

    return { jsonrpc: '2.0', id, error: { code: -32601, message: `不支持的方法: ${method}` } };
  } catch (err) {
    return {
      jsonrpc: '2.0',
      id,
      error: { code: -32603, message: err?.message || String(err) },
    };
  }
}

export function startServer() {
  const rl = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });
  let chain = Promise.resolve();
  rl.on('line', (line) => {
    chain = chain.then(async () => {
      const trimmed = line.trim();
      if (!trimmed) return;
      let msg;
      try {
        msg = JSON.parse(trimmed);
      } catch {
        process.stdout.write(JSON.stringify({
          jsonrpc: '2.0',
          id: null,
          error: { code: -32700, message: 'Parse error' },
        }) + '\n');
        return;
      }
      const resp = await handleRequest(msg);
      if (resp) {
        process.stdout.write(JSON.stringify(resp) + '\n');
      }
    }).catch((err) => {
      process.stderr.write(`[mcp-server] 内部异常: ${err?.message || String(err)}\n`);
    });
  });
}

if (process.argv[1] && resolve(process.argv[1]) === resolve(fileURLToPath(import.meta.url))) {
  startServer();
}
