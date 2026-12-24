import {
  App,
  applyDocumentTheme,
  applyHostStyleVariables,
} from '@modelcontextprotocol/ext-apps';

const FALLBACK_CATALOG = globalThis.__HABITS_PORTAL_CATALOG__ || null;
const isEmbedded = typeof window !== 'undefined' && window.parent !== window;

const state = {
  mcpMode: false,
  canSendMessage: false,
  canCallServer: false,
  catalog: FALLBACK_CATALOG,
  installedPlugins: {},
  detectedAgents: [],
  selectedIds: new Set(),
  busy: false,
};

let app = null;

function $(id) {
  return document.getElementById(id);
}

function showStatus(msg, kind = 'info') {
  const box = $('statusBox');
  box.textContent = msg;
  box.className = 'status-bar show' + (kind === 'err' ? ' err' : kind === 'ok' ? ' ok' : '');
}

function hideStatus() {
  $('statusBox').className = 'status-bar';
}

function getMirrorPrefix() {
  const id = $('mirrorSelect').value;
  const mirrors = state.catalog?.mirrors || [];
  const found = mirrors.find((m) => m.id === id);
  return found ? found.prefix : '';
}

function buildCloneUrl(repoUrl) {
  const prefix = getMirrorPrefix();
  if (!prefix) return repoUrl;
  return prefix + repoUrl;
}

function copyText(text) {
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(
      () => showStatus('已复制到剪贴板。', 'ok'),
      () => fallbackCopy(text),
    );
  } else {
    fallbackCopy(text);
  }
}

function fallbackCopy(text) {
  const ta = document.createElement('textarea');
  ta.value = text;
  document.body.appendChild(ta);
  ta.select();
  try {
    document.execCommand('copy');
    showStatus('已复制到剪贴板。', 'ok');
  } catch {
    showStatus('无法自动写入剪贴板，请手动选中文本框复制。', 'err');
  }
  document.body.removeChild(ta);
}

function renderCore() {
  const core = state.catalog?.corePlugin;
  const box = $('coreContainer');
  box.innerHTML = '';
  if (!core) return;

  const installed = !!state.installedPlugins[core.id];
  const card = document.createElement('div');
  card.className = 'card';
  card.innerHTML = `
    <div class="card-top">
      <div>
        <div class="card-title-row">
          <span class="card-name">${escapeHtml(core.name)}</span>
          <span class="badge info">必装本体</span>
          <span class="badge ${installed ? 'ok' : 'warn'}">${installed ? '已安装' : '待通过安装脚本落地'}</span>
        </div>
        <div class="desc" style="margin-top:4px">${escapeHtml(core.description)}</div>
      </div>
    </div>
  `;
  box.appendChild(card);
}

function renderOptional() {
  const list = state.catalog?.optionalPlugins || [];
  const box = $('optionalContainer');
  box.innerHTML = '';

  list.forEach((p) => {
    const installed = !!state.installedPlugins[p.id];
    const isGit = p.installKind === 'git-plugin';
    const isMkt = p.installKind === 'antigravity-marketplace';
    const isGuide = p.installKind === 'external-guide';

    const card = document.createElement('div');
    card.className = 'card';

    const top = document.createElement('div');
    top.className = 'card-top';

    const left = document.createElement('div');
    const titleRow = document.createElement('div');
    titleRow.className = 'card-title-row';

    if (isGit) {
      const label = document.createElement('label');
      label.className = 'checkbox-wrap';
      const cb = document.createElement('input');
      cb.type = 'checkbox';
      cb.checked = state.selectedIds.has(p.id);
      cb.disabled = state.busy;
      cb.addEventListener('change', () => {
        if (cb.checked) state.selectedIds.add(p.id);
        else state.selectedIds.delete(p.id);
        updateCmdOutput();
      });
      const nm = document.createElement('span');
      nm.className = 'card-name';
      nm.textContent = p.name;
      label.appendChild(cb);
      label.appendChild(nm);
      titleRow.appendChild(label);
    } else {
      const nm = document.createElement('span');
      nm.className = 'card-name';
      nm.textContent = p.name;
      titleRow.appendChild(nm);
    }

    const catBadge = document.createElement('span');
    catBadge.className = 'badge';
    catBadge.textContent = p.category || '扩展';
    titleRow.appendChild(catBadge);

    if (isGit || isMkt) {
      const stBadge = document.createElement('span');
      stBadge.className = 'badge ' + (installed ? 'ok' : '');
      stBadge.textContent = installed ? '已检测安装' : '未安装';
      titleRow.appendChild(stBadge);
    }

    const desc = document.createElement('div');
    desc.className = 'desc';
    desc.style.marginTop = '4px';
    desc.textContent = p.description;

    left.appendChild(titleRow);
    left.appendChild(desc);

    if (p.postInstallNote) {
      const note = document.createElement('div');
      note.className = 'desc';
      note.style.marginTop = '3px';
      note.textContent = '提示：' + p.postInstallNote;
      left.appendChild(note);
    }

    top.appendChild(left);
    card.appendChild(top);

    const actions = document.createElement('div');
    actions.className = 'actions-row';

    if (isGit) {
      if (state.mcpMode && state.canCallServer) {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.textContent = installed ? '校验锁定版本' : '立即安装';
        btn.disabled = state.busy;
        btn.addEventListener('click', () => installGitPlugins([p.id]));
        actions.appendChild(btn);
      }
      const copyOneBtn = document.createElement('button');
      copyOneBtn.type = 'button';
      copyOneBtn.textContent = '复制安装命令';
      copyOneBtn.addEventListener('click', () => copyText(buildPluginShellCmd([p])));
      actions.appendChild(copyOneBtn);
    }

    if (isMkt) {
      if (state.mcpMode && state.canSendMessage) {
        const mktBtn = document.createElement('button');
        mktBtn.type = 'button';
        mktBtn.className = 'primary';
        mktBtn.textContent = '发送到对话生成安装卡';
        mktBtn.disabled = state.busy;
        mktBtn.addEventListener('click', () => sendMarketplacePrompt(p));
        actions.appendChild(mktBtn);
      } else {
        const copyIdBtn = document.createElement('button');
        copyIdBtn.type = 'button';
        copyIdBtn.textContent = '复制市场安装指令';
        copyIdBtn.addEventListener('click', () => {
          copyText(`请帮我搜索并安装 Antigravity Marketplace 插件：${p.catalogId}`);
        });
        actions.appendChild(copyIdBtn);
      }
    }

    if (isGuide) {
      const copyCloneBtn = document.createElement('button');
      copyCloneBtn.type = 'button';
      copyCloneBtn.textContent = '复制拉取命令';
      copyCloneBtn.addEventListener('click', () => {
        copyText(`git clone ${buildCloneUrl(p.repoUrl)}`);
      });
      actions.appendChild(copyCloneBtn);
    }

    if (p.homepage) {
      const linkBtn = document.createElement('button');
      linkBtn.type = 'button';
      linkBtn.textContent = '仓库主页';
      linkBtn.addEventListener('click', () => openExternal(p.homepage));
      actions.appendChild(linkBtn);
    }

    card.appendChild(actions);
    box.appendChild(card);
  });

  const hasInstallBtn = $('installSelectedBtn');
  if (state.mcpMode && state.canCallServer) {
    hasInstallBtn.classList.remove('hidden');
  } else {
    hasInstallBtn.classList.add('hidden');
  }
}

function buildPluginShellCmd(plugins) {
  const shell = $('shellSelect').value;
  if (!plugins.length) {
    return '# 请先在「插件选装」勾选至少一个开源插件';
  }
  const hasMirror = !!getMirrorPrefix();
  if (shell === 'ps') {
    const lines = ['$pluginsDir = "$env:USERPROFILE\\.gemini\\config\\plugins"', 'New-Item -ItemType Directory -Force -Path $pluginsDir | Out-Null'];
    plugins.forEach((p) => {
      const url = buildCloneUrl(p.repoUrl);
      const dir = `$pluginsDir\\${p.pluginDirName}`;
      const refArg = p.ref ? ` --branch "${p.ref}" --depth 1` : ' --filter=blob:none --single-branch';
      const shaCheck = p.commit
        ? `; $sha = (git -C "${dir}" rev-parse HEAD).Trim().ToLower(); if ($sha -ne "${p.commit.toLowerCase()}") { Remove-Item -Recurse -Force "${dir}"; throw "SHA mismatch: $sha" }`
        : '';
      const restoreOrigin = hasMirror ? `; git -C "${dir}" remote set-url origin "${p.repoUrl}"` : '';
      lines.push(`if (Test-Path "${dir}\\.git") { git -C "${dir}" rev-parse HEAD } else { git -c http.sslBackend=openssl -c http.version=HTTP/1.1 clone${refArg} "${url}" "${dir}"${shaCheck}${restoreOrigin} }`);
    });
    return lines.join('\n');
  }
  if (shell === 'cmd') {
    const lines = ['set "PDIR=%USERPROFILE%\\.gemini\\config\\plugins"', 'if not exist "%PDIR%" mkdir "%PDIR%"'];
    plugins.forEach((p) => {
      const url = buildCloneUrl(p.repoUrl);
      const refArg = p.ref ? ` --branch "${p.ref}" --depth 1` : ' --filter=blob:none --single-branch';
      const shaCheck = p.commit
        ? ` && for /f %h in ('git -C "%PDIR%\\${p.pluginDirName}" rev-parse HEAD') do if /i "%h"=="${p.commit}" (${hasMirror ? `git -C "%PDIR%\\${p.pluginDirName}" remote set-url origin "${p.repoUrl}"` : 'echo OK'}) else (rmdir /s /q "%PDIR%\\${p.pluginDirName}" && echo SHA mismatch)`
        : (hasMirror ? ` && git -C "%PDIR%\\${p.pluginDirName}" remote set-url origin "${p.repoUrl}"` : '');
      lines.push(`if exist "%PDIR%\\${p.pluginDirName}\\.git" (git -C "%PDIR%\\${p.pluginDirName}" rev-parse HEAD) else (git -c http.sslBackend=openssl -c http.version=HTTP/1.1 clone${refArg} "${url}" "%PDIR%\\${p.pluginDirName}"${shaCheck})`);
    });
    return lines.join('\n');
  }
  const lines = ['PDIR="$HOME/.gemini/config/plugins"', 'mkdir -p "$PDIR"'];
  plugins.forEach((p) => {
    const url = buildCloneUrl(p.repoUrl);
    const refArg = p.ref ? ` --branch "${p.ref}" --depth 1` : ' --filter=blob:none --single-branch';
    const shaBody = p.commit
      ? `sha="$(git -C "$PDIR/${p.pluginDirName}" rev-parse HEAD | tr '[:upper:]' '[:lower:]')"; if [ "$sha" = "${p.commit.toLowerCase()}" ]; then ${hasMirror ? `git -C "$PDIR/${p.pluginDirName}" remote set-url origin "${p.repoUrl}"; ` : ''}echo "OK: ${p.pluginDirName}"; else rm -rf "$PDIR/${p.pluginDirName}"; echo "SHA mismatch"; fi`
      : (hasMirror ? `git -C "$PDIR/${p.pluginDirName}" remote set-url origin "${p.repoUrl}"; echo "OK: ${p.pluginDirName}"` : `echo "OK: ${p.pluginDirName}"`);
    lines.push(`if [ -d "$PDIR/${p.pluginDirName}/.git" ]; then git -C "$PDIR/${p.pluginDirName}" rev-parse HEAD; elif git clone${refArg} "${url}" "$PDIR/${p.pluginDirName}"; then ${shaBody}; fi`);
  });
  return lines.join('\n');
}

function updateCmdOutput() {
  const list = state.catalog?.optionalPlugins || [];
  const selected = list.filter((p) => p.installKind === 'git-plugin' && state.selectedIds.has(p.id));
  const fallbackList = selected.length ? selected : list.filter((p) => p.installKind === 'git-plugin');
  $('cmdOutput').textContent = buildPluginShellCmd(fallbackList);
}

async function openExternal(url) {
  if (state.mcpMode && app && app.getHostCapabilities()?.openLinks) {
    try {
      await app.openLink({ url });
      return;
    } catch {}
  }
  window.open(url, '_blank', 'noopener');
}

async function sendMarketplacePrompt(plugin) {
  if (!app) return;
  try {
    const res = await app.sendMessage({
      role: 'user',
      content: [{
        type: 'text',
        text: `请调用 search_marketplace 并渲染 <plugin-card catalog-id="${plugin.catalogId}"></plugin-card> 供我一键安装选装插件「${plugin.name}」。`,
      }],
    });
    if (res?.isError) {
      showStatus('当前视图不允许直接向对话发消息，请复制下方提示词并在对话中发送。', 'err');
    } else {
      showStatus(`已在对话中请求渲染 ${plugin.name} 安装卡。`, 'ok');
    }
  } catch (err) {
    showStatus('发送消息失败：' + (err?.message || String(err)), 'err');
  }
}

async function installGitPlugins(ids) {
  if (!app || !ids.length) return;
  state.busy = true;
  renderOptional();
  showStatus(`正在安装：${ids.join(', ')}（镜像路线：${$('mirrorSelect').value}）...`);
  try {
    const res = await app.callServerTool({
      name: 'install_optional_plugins',
      arguments: {
        pluginIds: ids,
        mirrorId: $('mirrorSelect').value,
      },
    });
    const sc = res?.structuredContent;
    if (res?.isError) {
      const txt = res?.content?.map((c) => c.text).join(' ') || '安装失败';
      showStatus(txt, 'err');
    } else if (sc) {
      if (sc.installedPlugins) state.installedPlugins = sc.installedPlugins;
      const summary = (sc.results || []).map((r) => `${r.id}: ${r.ok ? '成功' : '失败(' + r.message + ')'}`).join('；');
      const allOk = (sc.results || []).every((r) => r.ok);
      showStatus(summary || '执行完成', allOk ? 'ok' : 'err');
    }
  } catch (err) {
    showStatus('调用安装工具异常：' + (err?.message || String(err)), 'err');
  } finally {
    state.busy = false;
    renderAll();
  }
}

async function refreshFromServer() {
  if (!app || !state.canCallServer) return;
  try {
    const res = await app.callServerTool({
      name: 'get_catalog_status',
      arguments: {},
    });
    const sc = res?.structuredContent;
    if (sc && sc.catalog) {
      applyServerPayload(sc);
      hideStatus();
    }
  } catch (err) {
    showStatus('刷新状态失败：' + (err?.message || String(err)), 'err');
  }
}

function applyServerPayload(sc) {
  if (sc.catalog) state.catalog = sc.catalog;
  if (sc.installedPlugins) state.installedPlugins = sc.installedPlugins;
  if (sc.detectedAgents) state.detectedAgents = sc.detectedAgents;
  renderAll();
}

function renderMirrorOptions() {
  const sel = $('mirrorSelect');
  const mirrors = state.catalog?.mirrors || [];
  if (!sel || !mirrors.length) return;
  const prev = sel.value || 'direct';
  sel.innerHTML = '';
  mirrors.forEach((m) => {
    const opt = document.createElement('option');
    opt.value = m.id;
    opt.textContent = m.name;
    sel.appendChild(opt);
  });
  if (mirrors.some((m) => m.id === prev)) sel.value = prev;
}

function renderAll() {
  renderMirrorOptions();
  const coreCount = state.installedPlugins[state.catalog?.corePlugin?.id] ? 1 : 0;
  const optList = state.catalog?.optionalPlugins || [];
  const optInstalled = optList.filter((p) => state.installedPlugins[p.id]).length;
  const agentsCount = state.detectedAgents.length;
  $('envSummary').textContent = state.mcpMode
    ? `本体插件：${coreCount ? '已就绪' : '未启用'} ｜ 选装已装：${optInstalled}/${optList.length} ｜ 已探测 Agent：${agentsCount} 个`
    : '离线选装引导页（随系统明暗主题；勾选后复制命令到任意 Agent 终端运行）';

  if (state.detectedAgents.length) {
    $('agentsDetected').textContent = '已探测到的本机 Agent 配置：' + state.detectedAgents.join('、');
  } else {
    $('agentsDetected').textContent = '离线模式不探测本地目录；可编辑仓库根目录 agents-map.json 自定义探测规则，或使用安装脚本 --dry-run 预览。';
  }

  renderCore();
  renderOptional();
  updateCmdOutput();
}

function escapeHtml(str) {
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function setupUiEvents() {
  $('tabPlugins').addEventListener('click', () => {
    $('tabPlugins').classList.add('active');
    $('tabCommands').classList.remove('active');
    $('panelPlugins').classList.remove('hidden');
    $('panelCommands').classList.add('hidden');
  });

  $('tabCommands').addEventListener('click', () => {
    $('tabCommands').classList.add('active');
    $('tabPlugins').classList.remove('active');
    $('panelCommands').classList.remove('hidden');
    $('panelPlugins').classList.add('hidden');
    updateCmdOutput();
  });

  $('mirrorSelect').addEventListener('change', () => {
    renderOptional();
    updateCmdOutput();
  });
  $('shellSelect').addEventListener('change', updateCmdOutput);
  $('copyCmdBtn').addEventListener('click', () => copyText($('cmdOutput').textContent));

  $('copySelectedCmdBtn').addEventListener('click', () => {
    const list = state.catalog?.optionalPlugins || [];
    const selected = list.filter((p) => p.installKind === 'git-plugin' && state.selectedIds.has(p.id));
    if (!selected.length) {
      showStatus('请先勾选至少一个支持 Git 拉取的开源插件。', 'err');
      return;
    }
    copyText(buildPluginShellCmd(selected));
  });

  $('installSelectedBtn').addEventListener('click', () => {
    const ids = Array.from(state.selectedIds);
    if (!ids.length) {
      showStatus('请先勾选至少一个开源插件。', 'err');
      return;
    }
    installGitPlugins(ids);
  });

  $('refreshBtn').addEventListener('click', () => {
    if (state.mcpMode && state.canCallServer) refreshFromServer();
    else renderAll();
  });
}

async function init() {
  setupUiEvents();

  if (isEmbedded) {
    try {
      app = new App({ name: 'engineering-habits-plugins', version: '2.1.0' }, {});
      app.ontoolresult = (result) => {
        if (result?.structuredContent) applyServerPayload(result.structuredContent);
      };
      app.onhostcontextchanged = (ctx) => {
        if (ctx?.theme) {
          applyDocumentTheme(ctx.theme);
          document.documentElement.setAttribute('data-theme', ctx.theme);
        }
        if (ctx?.styles?.variables) {
          applyHostStyleVariables(ctx.styles.variables);
        }
      };

      await app.connect();
      const ctx = app.getHostContext();
      if (ctx?.theme) {
        applyDocumentTheme(ctx.theme);
        document.documentElement.setAttribute('data-theme', ctx.theme);
      }
      if (ctx?.styles?.variables) {
        applyHostStyleVariables(ctx.styles.variables);
      }
      const caps = app.getHostCapabilities();
      state.mcpMode = true;
      state.canCallServer = !!caps?.serverTools;
      state.canSendMessage = !!caps?.message;
      await refreshFromServer();
      return;
    } catch {
      state.mcpMode = false;
    }
  }

  renderAll();
}

init();
