#!/usr/bin/env node
/**
 * 零依赖 MCP App 服务端（基于 SEP-1865 / Antigravity MCP Apps）。
 * - 对模型仅暴露 1 个工具 `open_plugin_manager`，挂载 ui://habits/plugins-panel.html；
 * - 后台状态读取与选装安装工具设 `visibility: ["app"]`，对模型隐身，不消耗上下文工具预算。
 */

import { execFile } from 'node:child_process';
import { existsSync, mkdirSync, readdirSync, readFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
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

function detectInstalledPlugins(catalog) {
  const pluginsDir = getPluginsBaseDir();
  const result = {};
  const coreId = catalog.corePlugin?.id || 'engineering-habits-kit';
  result[coreId] = existsSync(join(pluginsDir, coreId, 'plugin.json'));

  for (const p of catalog.optionalPlugins || []) {
    if (p.pluginDirName) {
      result[p.id] = existsSync(join(pluginsDir, p.pluginDirName));
    } else if (p.id === 'antigravity-chinese') {
      result[p.id] = existsSync(join(pluginsDir, 'chinese-toolkit'));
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
  const exts = process.platform === 'win32' ? ['.exe', '.cmd', '.bat', ''] : [''];
  for (const rawDir of pathEnv.split(sep)) {
    const dir = rawDir.trim().replace(/^"|"$/g, '');
    if (!dir) continue;
    for (const ext of exts) {
      if (existsSync(join(dir, cmdName + ext))) return true;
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
      if (!existsSync(fp)) return false;
      try {
        if (readdirSync(fp)) return true;
      } catch {
        return true; // 非目录文件存在即命中
      }
      return false;
    });
    if (!hit && (d.probeCmds || []).some((c) => isCommandInPath(c))) {
      hit = true;
    }
    if (!hit && d.probeNonEmptyDir) {
      const nd = join(base, d.probeNonEmptyDir);
      try {
        if (existsSync(nd) && readdirSync(nd).length > 0) hit = true;
      } catch {
        // 忽略读取异常
      }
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
  const candidates = [
    process.env.HABITS_PANEL_HTML || '',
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

async function installGitPlugins(pluginIds, mirrorId = 'direct') {
  const catalog = getCatalog();
  const mirrors = catalog.mirrors || [];
  const mirror = mirrors.find((m) => m.id === mirrorId);
  if (mirrorId && !mirror) {
    const payload = getStatusPayload();
    payload.results = (pluginIds || []).map((pid) => ({ id: String(pid), ok: false, message: `未知镜像路线: ${mirrorId}` }));
    return payload;
  }
  const prefix = mirror ? (mirror.prefix || '') : '';
  const pluginsDir = getPluginsBaseDir();
  mkdirSync(pluginsDir, { recursive: true });

  const results = [];
  for (const pid of pluginIds || []) {
    const spec = (catalog.optionalPlugins || []).find((x) => x.id === pid);
    if (!spec || spec.installKind !== 'git-plugin' || !spec.repoUrl || !spec.pluginDirName) {
      results.push({ id: String(pid), ok: false, message: '非可直装的开源插件条目' });
      continue;
    }

    const targetDir = join(pluginsDir, spec.pluginDirName);
    const cloneUrl = prefix + spec.repoUrl;
    try {
      if (existsSync(join(targetDir, '.git'))) {
        await execFileAsync('git', ['-C', targetDir, 'pull', '--ff-only'], { timeout: 90000, windowsHide: true });
        results.push({ id: pid, ok: true, message: '已拉取更新' });
      } else if (existsSync(targetDir)) {
        if (existsSync(join(targetDir, 'plugin.json'))) {
          results.push({ id: pid, ok: true, message: '目标目录已存在且含 plugin.json（保持不动）' });
        } else {
          results.push({ id: pid, ok: false, message: '目标目录已存在但既非 Git 仓库也不含 plugin.json' });
        }
      } else {
        await execFileAsync(
          'git',
          ['-c', 'http.sslBackend=openssl', '-c', 'http.version=HTTP/1.1', 'clone', '--filter=blob:none', '--single-branch', cloneUrl, targetDir],
          { timeout: 120000, windowsHide: true },
        );
        if (!existsSync(join(targetDir, 'plugin.json'))) {
          results.push({ id: pid, ok: false, message: '拉取完成但缺少 plugin.json' });
        } else {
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
    },
    _meta: {
      ui: {
        visibility: ['app'],
      },
    },
  },
];

async function handleRequest(msg) {
  if (!msg || typeof msg !== 'object') return null;
  const hasId = Object.prototype.hasOwnProperty.call(msg, 'id') && msg.id !== undefined;
  if (!hasId) return null;

  const id = msg.id;
  const method = String(msg.method || '');
  const params = msg.params || {};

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
            version: String(getCatalog().version || '1.2.1'),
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
        const sc = await installGitPlugins(args.pluginIds || [], args.mirrorId || 'direct');
        return {
          jsonrpc: '2.0',
          id,
          result: {
            content: [{ type: 'text', text: '选装插件安装操作已完成。' }],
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
  rl.on('line', async (line) => {
    const trimmed = line.trim();
    if (!trimmed) return;
    let msg;
    try {
      msg = JSON.parse(trimmed);
    } catch {
      return;
    }
    const resp = await handleRequest(msg);
    if (resp) {
      process.stdout.write(JSON.stringify(resp) + '\n');
    }
  });
}

if (process.argv[1] && resolve(process.argv[1]) === resolve(fileURLToPath(import.meta.url))) {
  startServer();
}
