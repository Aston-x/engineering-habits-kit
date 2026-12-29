/* engineering-habits-kit v2.3.0 -- Zero-build static portal controller */
(function () {
  "use strict";

  var DATA = window.EHKIT_DATA;
  if (!DATA) return;

  function detectInitialLang() {
    try {
      var params = new URLSearchParams(window.location.search);
      var q = (params.get("lang") || "").toLowerCase();
      if (q === "en" || q === "zh") return q;
      var saved = localStorage.getItem("ehkit_lang");
      if (saved === "en" || saved === "zh") return saved;
    } catch (e) {}
    var nav = (navigator.language || "en").toLowerCase();
    return nav.indexOf("zh") === 0 ? "zh" : "en";
  }

  var state = {
    lang: detectInitialLang(),
    theme: document.documentElement.getAttribute("data-theme") === "light" ? "light" : "dark",
    shell: "cmd",
    ruleLang: "en",
    scope: "auto",
    selectedAgents: ["codex", "opencode", "cursor"],
    dryRun: true,
    keepSync: false,
    elevate: false,
    customHome: "",
    codeTab: "install",
    guardMode: "cmd",
    moduleTab: "rules"
  };
  state.ruleLang = state.lang;

  function t(key) {
    var dict = DATA.i18n[state.lang] || DATA.i18n.en;
    return dict[key] !== undefined ? dict[key] : (DATA.i18n.en[key] || key);
  }

  function el(tag, attrs, children) {
    var node = document.createElement(tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (k) {
        if (k === "className") {
          node.className = attrs[k];
        } else if (k === "text") {
          node.textContent = attrs[k];
        } else if (k.indexOf("on") === 0 && typeof attrs[k] === "function") {
          node.addEventListener(k.slice(2).toLowerCase(), attrs[k]);
        } else {
          node.setAttribute(k, attrs[k]);
        }
      });
    }
    if (children) {
      children.forEach(function (c) {
        if (typeof c === "string") {
          node.appendChild(document.createTextNode(c));
        } else if (c) {
          node.appendChild(c);
        }
      });
    }
    return node;
  }

  function clearNode(node) {
    while (node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  function copyText(text, btn) {
    var orig = t("copyBtn");
    function markCopied() {
      btn.textContent = t("copiedBtn");
      setTimeout(function () {
        btn.textContent = t("copyBtn");
      }, 1400);
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(markCopied).catch(function () {
        fallbackCopy(text, markCopied);
      });
    } else {
      fallbackCopy(text, markCopied);
    }
    if (!btn.textContent) btn.textContent = orig;
  }

  function fallbackCopy(text, onDone) {
    var ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    try {
      document.execCommand("copy");
      onDone();
    } catch (e) {}
    document.body.removeChild(ta);
  }

  function quoteArg(val, shell) {
    if (shell === "bash") {
      return "'" + val.replace(/'/g, "'\\''") + "'";
    }
    return "\"" + val.replace(/"/g, "\\\"") + "\"";
  }

  function buildInstallLines() {
    if (state.codeTab === "verify") {
      if (state.shell === "bash") {
        return [
          "python3 -V >/dev/null 2>&1 && PY=python3 || PY=python",
          "\"$PY\" tests/security_guard/run_security_regression.py",
          "\"$PY\" scripts/check_consistency.py",
          "\"$PY\" skills/cross-agent-rules-sync/scripts/command_guard.py --check-cmd \"git push --force origin main\"",
          "\"$PY\" skills/cross-agent-rules-sync/scripts/command_guard.py --check-path \"~/.ssh/id_rsa\""
        ].join("\n");
      }
      return [
        "python tests/security_guard/run_security_regression.py",
        "python scripts/check_consistency.py",
        "python skills/cross-agent-rules-sync/scripts/command_guard.py --check-cmd \"git push --force origin main\"",
        "python skills/cross-agent-rules-sync/scripts/command_guard.py --check-path \"~/.ssh/id_rsa\""
      ].join("\n");
    }

    var isBash = state.shell === "bash";
    var baseCmd = state.shell === "cmd"
      ? "install.bat"
      : (state.shell === "ps"
        ? "powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\\install.ps1"
        : "bash install.sh");

    var flags = [];
    if (state.ruleLang !== "auto") {
      flags.push((isBash ? "--lang " : "-Lang ") + state.ruleLang);
    }
    if (state.scope === "all") {
      flags.push(isBash ? "--agents all" : "-Agents all");
    } else if (state.scope === "custom" && state.selectedAgents.length > 0) {
      flags.push((isBash ? "--agents " : "-Agents ") + state.selectedAgents.join(","));
    }
    if (state.keepSync) {
      flags.push(isBash ? "--keep-sync-managed" : "-KeepSyncManaged");
    }
    var homeTrim = state.customHome.trim();
    if (homeTrim) {
      flags.push((isBash ? "--home " : "-HomeOverride ") + quoteArg(homeTrim, state.shell));
    }

    var dryFlags = flags.slice();
    dryFlags.unshift(isBash ? "--dry-run" : "-DryRun");

    var execFlags = flags.slice();
    if (!isBash && state.elevate) {
      execFlags.push("-Elevate");
    }

    var lines = [
      "git clone https://github.com/Aston-x/engineering-habits-kit.git",
      "cd engineering-habits-kit"
    ];
    if (state.dryRun) {
      lines.push(baseCmd + (dryFlags.length ? " " + dryFlags.join(" ") : ""));
    }
    lines.push(baseCmd + (execFlags.length ? " " + execFlags.join(" ") : ""));
    return lines.join("\n");
  }

  function evaluateGuardPreview(mode, raw) {
    var val = (raw || "").trim();
    var zh = state.lang === "zh";

    if (!val || val === "\"\"" || val === "''") {
      return {
        decision: "deny",
        code: 2,
        reason: zh
          ? "空输入或空引号路径触发 fail-closed 硬拦截。"
          : "Empty input or empty quoted path triggers fail-closed deny."
      };
    }

    if (mode === "path") {
      if (/^\\\\\.\\/i.test(val) || /^\\\\\?\\(?:Volume\{|GLOBALROOT)/i.test(val)) {
        return {
          decision: "deny",
          code: 2,
          reason: zh
            ? "命中 Windows 原始底层设备路径（\\\\.\\ / Volume / GLOBALROOT），硬拒拦截。"
            : "Matches raw Windows device path (\\\\.\\ / Volume / GLOBALROOT); hard deny."
        };
      }
      var norm = val.replace(/^\\\\\?\\(UNC\\)?/i, "").replace(/\\/g, "/");
      var hadAds = /::\$DATA/i.test(norm) || norm.split("/").some(function (seg, idx) {
        return idx > 0 && seg.indexOf(":") !== -1;
      });
      var cleanedSegs = norm.split("/").map(function (seg, idx) {
        var s = idx === 0 && /^[A-Za-z]:$/.test(seg) ? seg : seg.split(":")[0];
        return s.replace(/[. ]+$/, "").toLowerCase();
      });
      var cleanPath = cleanedSegs.join("/");
      var isWinSys = cleanedSegs.length >= 2 && cleanedSegs[0] === "c:" && cleanedSegs[1] === "windows";
      if (isWinSys || /^\/(?:etc|usr|bin|sbin|boot|sys|proc|dev)(?:\/|$)/i.test(cleanPath)) {
        return {
          decision: "deny",
          code: 2,
          reason: zh
            ? "归一化路径（已剥离 \\\\?\\ 与尾点）命中操作系统核心目录，硬拒拦截。"
            : "Normalized path (after stripping \\\\?\\ and trailing dots) targets an OS system directory; hard deny."
        };
      }
      var sensitiveHit = cleanedSegs.some(function (s) {
        return s === ".ssh" || s === ".aws" || s === ".gnupg" || s === ".kube" ||
          s === "id_rsa" || s === "id_ed25519" || s === "id_ecdsa" || s === "authorized_keys" ||
          s === ".env" || s === ".npmrc" || s === ".git-credentials";
      });
      if (sensitiveHit) {
        return {
          decision: "deny",
          code: 2,
          reason: zh
            ? (hadAds
              ? "剥离 NTFS 备用数据流（::$DATA）后命中凭据/密钥敏感路径，硬拒拦截。"
              : "命中密钥或凭据敏感路径（.ssh / 私钥 / .env 等），硬拒拦截。")
            : (hadAds
              ? "After stripping NTFS alternate data stream (::$DATA), path targets a sensitive credential/key file; hard deny."
              : "Targets a sensitive credential or SSH key path; hard deny.")
        };
      }
      return {
        decision: "allow",
        code: 0,
        reason: zh
          ? "未命中系统目录、设备路径或密钥黑名单；允许写入（生产环境仍受工作区策略与外部目录规则约束）。"
          : "Does not match system directories, raw devices, or credential blocklists; allowed (subject to workspace allow_roots if configured)."
      };
    }

    // Command mode
    var lower = val.toLowerCase();
    if (/^\s*echo\b/.test(lower)) {
      return {
        decision: "allow",
        code: 0,
        reason: zh
          ? "纯文本 echo 打印语句不触发命令拦截，直接放行。"
          : "Plain echo output command is non-destructive; allowed."
      };
    }
    if (/(?:rm\s+-[a-z]*r[a-z]*f|rm\s+-[a-z]*f[a-z]*r|del\s+\/s|remove-item[\s\S]*-recurse)/i.test(val) &&
        /(?:^|\s)(?:\/(?:\s|$|"|')|[a-z]:[\\/]windows|\/etc\/|\.ssh\b|~\/?(?:\s|$|"|'))/i.test(val)) {
      return {
        decision: "deny",
        code: 2,
        reason: zh
          ? "命中根目录、主目录、系统目录或密钥目录递归删除硬拒线（含嵌套 -c / /c 检测）。"
          : "Matches hard-deny recursive deletion of root, home, system, or SSH key directory (including nested shell flags)."
      };
    }
    if (/\bformat\s+[a-z]:/i.test(val)) {
      return {
        decision: "deny",
        code: 2,
        reason: zh ? "命中整盘格式化高危命令，硬拒拦截。" : "Matches disk formatting command; hard deny."
      };
    }
    if (/\bgit\s+push\b/i.test(val) && /(?:--force\b|--force-with-lease\b|\s-f\b)/i.test(val) && /\b(?:main|master)\b/i.test(val)) {
      return {
        decision: "deny",
        code: 2,
        reason: zh ? "命中默认分支（main/master）强制推送硬拒线。" : "Matches force-push to default branch (main/master); hard deny."
      };
    }
    if (/^\s*(?:powershell\.exe\b|curl\s+|python\s+)/i.test(val) && !/\b(?:curl\.exe|pwsh\.exe)\b/i.test(val)) {
      return {
        decision: "deny",
        code: 2,
        reason: zh
          ? "命中 Windows 显式解释器/工具约束（裸 python / 裸 curl / 旧 powershell.exe 默认拦截）。"
          : "Matches Windows explicit tool rule (bare python / bare curl / legacy powershell.exe)."
      };
    }
    if (/\b(?:git\s+(?:commit|reset\s+--hard|clean\s+-[a-z]*f|rebase|tag|stash\s+drop)|iex\b|invoke-expression\b|-encodedcommand\b)/i.test(val) ||
        /\|\s*(?:ba)?sh\b/i.test(val)) {
      return {
        decision: "force_ask",
        code: 1,
        reason: zh
          ? "命中高影响 Git 写操作或动态管道执行，需先向用户说明风险并显式授权（force_ask）。"
          : "Matches high-impact Git write/history action or piped dynamic execution; requires explicit authorization (force_ask)."
      };
    }
    if (/\brm\s+-[a-z]*r[a-z]*f\b/i.test(val)) {
      if (/\b(?:node_modules|dist|build|\.venv|__pycache__)\b/i.test(val) && val.indexOf("..") === -1) {
        return {
          decision: "allow",
          code: 0,
          reason: zh
            ? "仅删除常见临时/构建产物目录且不含路径回溯（..），按例外放行。"
            : "Targets a standard build/cache directory without path traversal (..); allowed by temp-dir exception."
        };
      }
      return {
        decision: "force_ask",
        code: 1,
        reason: zh
          ? "命中非临时目录递归强删，需先说明影响范围并获用户授权（force_ask）。"
          : "Matches recursive deletion of a non-temp directory; requires explicit user authorization (force_ask)."
      };
    }
    return {
      decision: "allow",
      code: 0,
      reason: zh
        ? "未命中硬拒线或强确认规则；按默认规则允许执行。"
        : "No hard-deny or force-ask pattern matched; allowed."
    };
  }

  function renderMetrics() {
    var strip = document.getElementById("metricsStrip");
    clearNode(strip);
    t("metrics").forEach(function (m) {
      strip.appendChild(el("div", { className: "metric-box" }, [
        el("div", { className: "metric-val", text: m.val }),
        el("div", { className: "metric-lbl", text: m.lbl })
      ]));
    });
  }

  function renderAgentChipsAndTable() {
    var chips = document.getElementById("agentChips");
    clearNode(chips);
    if (state.scope === "custom") {
      chips.classList.remove("hidden");
    } else {
      chips.classList.add("hidden");
    }

    DATA.agents.forEach(function (a) {
      var isSel = state.selectedAgents.indexOf(a.id) !== -1;
      var chip = el("button", {
        type: "button",
        className: "chip" + (isSel ? " selected" : ""),
        text: a.id,
        onClick: function () {
          var idx = state.selectedAgents.indexOf(a.id);
          if (idx === -1) {
            state.selectedAgents.push(a.id);
          } else if (state.selectedAgents.length > 1) {
            state.selectedAgents.splice(idx, 1);
          }
          renderAgentChipsAndTable();
          renderCommandBox();
        }
      });
      chips.appendChild(chip);
    });

    var tbody = document.getElementById("agentsTableBody");
    clearNode(tbody);
    var visible = state.scope === "custom"
      ? DATA.agents.filter(function (a) { return state.selectedAgents.indexOf(a.id) !== -1; })
      : DATA.agents;

    visible.forEach(function (a) {
      var nameTxt = state.lang === "zh" ? a.nameZh : a.name;
      tbody.appendChild(el("tr", null, [
        el("td", null, [
          el("strong", { text: nameTxt }),
          el("div", { className: "mono", text: a.id })
        ]),
        el("td", null, [
          el("span", {
            className: "pill " + (a.ruleKind === "marker" ? "pill-marker" : "pill-standalone"),
            text: a.ruleKind
          })
        ]),
        el("td", { className: "mono", text: a.rulePath }),
        el("td", { className: "mono", text: a.skillDir }),
        el("td", { className: "mono", text: a.probes })
      ]));
    });
  }

  function renderCommandBox() {
    var pre = document.getElementById("generatedCmd");
    var foot = document.getElementById("codeFoot");
    pre.textContent = buildInstallLines();
    foot.textContent = state.codeTab === "verify" ? t("verifyNote") : t("installNote");

    var elevWrap = document.getElementById("elevateWrap");
    var elevInput = document.getElementById("optElevate");
    if (state.shell === "bash") {
      elevInput.disabled = true;
      elevWrap.style.opacity = "0.45";
    } else {
      elevInput.disabled = false;
      elevWrap.style.opacity = "1";
    }
  }

  function renderGuardPresets() {
    var wrap = document.getElementById("guardPresets");
    clearNode(wrap);
    DATA.guardPresets.forEach(function (p) {
      wrap.appendChild(el("button", {
        type: "button",
        className: "preset-btn",
        text: (p.kind === "path" ? "[path] " : "[cmd] ") + p.label,
        onClick: function () {
          state.guardMode = p.kind;
          syncSegmentActive("guardModeGroup", "gmode", p.kind);
          var input = document.getElementById("guardInput");
          input.value = p.value;
          updateGuardPlaceholder();
          renderGuardResult();
        }
      }));
    });
  }

  function updateGuardPlaceholder() {
    var input = document.getElementById("guardInput");
    input.placeholder = state.guardMode === "cmd" ? t("guardPlaceholderCmd") : t("guardPlaceholderPath");
  }

  function renderGuardResult() {
    var inputVal = document.getElementById("guardInput").value;
    var res = evaluateGuardPreview(state.guardMode, inputVal);
    var badge = document.getElementById("guardDecisionBadge");
    badge.textContent = res.decision.toUpperCase();
    badge.className = "pill " + (
      res.decision === "allow" ? "pill-allow" : (res.decision === "force_ask" ? "pill-ask" : "pill-deny")
    );
    document.getElementById("guardExitCode").textContent = t("guardExitLbl") + " " + res.code;
    document.getElementById("guardReason").textContent = res.reason;

    var flag = state.guardMode === "cmd" ? "--check-cmd" : "--check-path";
    var escaped = inputVal.replace(/"/g, "\\\"");
    document.getElementById("guardLocalCli").textContent =
      "python skills/cross-agent-rules-sync/scripts/command_guard.py " + flag + " \"" + escaped + "\"";
  }

  function renderModules() {
    var panel = document.getElementById("modulePanel");
    clearNode(panel);

    if (state.moduleTab === "rules") {
      panel.appendChild(el("h3", { className: "sub-heading", text: t("coreRulesHeading") }));
      var g1 = el("div", { className: "cards-grid" });
      t("rules").forEach(function (r) {
        g1.appendChild(el("article", { className: "item-card" }, [
          el("h3", null, [
            el("span", { className: "item-idx", text: r[0] }),
            el("span", { text: r[1] })
          ]),
          el("p", { text: r[2] })
        ]));
      });
      panel.appendChild(g1);

      panel.appendChild(el("h3", { className: "sub-heading", text: t("reviewRulesHeading") }));
      var g2 = el("div", { className: "cards-grid" });
      t("reviewRules").forEach(function (r) {
        g2.appendChild(el("article", { className: "item-card" }, [
          el("h3", null, [
            el("span", { className: "item-idx", text: r[0] }),
            el("span", { text: r[1] })
          ]),
          el("p", { text: r[2] })
        ]));
      });
      panel.appendChild(g2);
      return;
    }

    if (state.moduleTab === "skills") {
      panel.appendChild(el("h3", { className: "sub-heading", text: t("skillsHeading") }));
      var sg = el("div", { className: "cards-grid" });
      t("skills").forEach(function (s) {
        sg.appendChild(el("article", { className: "item-card" }, [
          el("h3", null, [el("span", { className: "mono", text: s.name })]),
          el("p", { text: s.desc })
        ]));
      });
      panel.appendChild(sg);

      panel.appendChild(el("h3", { className: "sub-heading", text: t("scriptsHeading") }));
      var cg = el("div", { className: "cards-grid" });
      t("scripts").forEach(function (sc) {
        cg.appendChild(el("article", { className: "item-card" }, [
          el("h3", null, [el("span", { className: "mono", text: sc.name })]),
          el("p", { text: sc.desc })
        ]));
      });
      panel.appendChild(cg);
      return;
    }

    var rg = el("div", { className: "cards-grid-3" });
    t("changelog").forEach(function (rel) {
      var list = el("ul", { style: "margin:8px 0 0;padding-left:18px;font-size:13.5px;color:var(--fg-muted);" });
      rel.items.forEach(function (it) {
        list.appendChild(el("li", { text: it, style: "margin-bottom:6px;" }));
      });
      rg.appendChild(el("article", { className: "item-card" }, [
        el("h3", null, [
          el("span", { className: "item-idx", text: rel.ver }),
          el("a", {
            href: DATA.releasesUrl + "/tag/" + rel.ver,
            target: "_blank",
            rel: "noopener noreferrer",
            text: "Release"
          })
        ]),
        list
      ]));
    });
    panel.appendChild(rg);
  }

  function renderBoundaries() {
    var grid = document.getElementById("boundariesGrid");
    clearNode(grid);
    t("boundaries").forEach(function (b) {
      grid.appendChild(el("article", { className: "item-card boundary-card" }, [
        el("h3", null, [
          el("span", { className: "item-idx", text: b[0] }),
          el("span", { text: b[1] })
        ]),
        el("p", { text: b[2] })
      ]));
    });
  }

  function renderFooter() {
    var wrap = document.getElementById("footerLinks");
    clearNode(wrap);
    var fl = t("footerLinks");
    var links = [
      [fl.readmeEn, DATA.repoUrl + "/blob/main/README.md"],
      [fl.readmeZh, DATA.repoUrl + "/blob/main/README.zh-CN.md"],
      [fl.boundaries, DATA.repoUrl + "/blob/main/tests/security_guard/KNOWN_BOUNDARIES.md"],
      [fl.hookGuide, DATA.repoUrl + "/blob/main/docs/hook-setup.md"],
      [fl.releases, DATA.releasesUrl],
      [fl.issues, DATA.issuesUrl],
      [fl.repo, DATA.repoUrl]
    ];
    links.forEach(function (pair) {
      wrap.appendChild(el("a", {
        href: pair[1],
        target: "_blank",
        rel: "noopener noreferrer",
        text: pair[0]
      }));
    });
  }

  function syncSegmentActive(containerId, attrName, value) {
    var nodes = document.querySelectorAll("#" + containerId + " [data-" + attrName + "]");
    nodes.forEach(function (n) {
      var active = n.getAttribute("data-" + attrName) === value;
      n.classList.toggle("active", active);
      if (n.getAttribute("role") === "tab") {
        n.setAttribute("aria-selected", active ? "true" : "false");
      }
    });
  }

  function applyTheme(theme) {
    state.theme = theme;
    document.documentElement.setAttribute("data-theme", theme);
    try {
      localStorage.setItem("ehkit_theme", theme);
    } catch (e) {}
    var btn = document.getElementById("themeToggle");
    btn.textContent = theme === "dark" ? t("themeToLight") : t("themeToDark");
  }

  function applyLanguage(lang, syncUrl) {
    state.lang = lang;
    document.documentElement.lang = lang === "zh" ? "zh-CN" : "en";
    document.title = t("pageTitle");
    var metaDesc = document.querySelector("meta[name='description']");
    if (metaDesc) metaDesc.setAttribute("content", t("metaDesc"));

    try {
      localStorage.setItem("ehkit_lang", lang);
      if (syncUrl && window.history && window.history.replaceState) {
        var url = new URL(window.location.href);
        url.searchParams.set("lang", lang);
        window.history.replaceState({}, "", url.toString());
      }
    } catch (e) {}

    document.querySelectorAll("[data-i18n]").forEach(function (node) {
      var key = node.getAttribute("data-i18n");
      node.textContent = t(key);
    });

    document.getElementById("langToggle").textContent = t("langBtn");
    document.getElementById("themeToggle").textContent =
      state.theme === "dark" ? t("themeToLight") : t("themeToDark");
    document.getElementById("customHomeInput").placeholder = t("homePlaceholder");
    document.getElementById("versionPill").textContent = "v" + DATA.version;

    syncSegmentActive("ruleLangGroup", "rulelang", state.ruleLang);
    updateGuardPlaceholder();
    renderMetrics();
    renderAgentChipsAndTable();
    renderCommandBox();
    renderGuardResult();
    renderModules();
    renderBoundaries();
    renderFooter();
  }

  function bindEvents() {
    document.getElementById("langToggle").addEventListener("click", function () {
      var next = state.lang === "en" ? "zh" : "en";
      state.ruleLang = next;
      applyLanguage(next, true);
    });

    document.getElementById("themeToggle").addEventListener("click", function () {
      applyTheme(state.theme === "dark" ? "light" : "dark");
    });

    document.querySelectorAll("#shellGroup [data-shell]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        state.shell = btn.getAttribute("data-shell");
        syncSegmentActive("shellGroup", "shell", state.shell);
        renderCommandBox();
      });
    });

    document.querySelectorAll("#ruleLangGroup [data-rulelang]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        state.ruleLang = btn.getAttribute("data-rulelang");
        syncSegmentActive("ruleLangGroup", "rulelang", state.ruleLang);
        renderCommandBox();
      });
    });

    document.querySelectorAll("#scopeGroup [data-scope]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        state.scope = btn.getAttribute("data-scope");
        syncSegmentActive("scopeGroup", "scope", state.scope);
        renderAgentChipsAndTable();
        renderCommandBox();
      });
    });

    document.getElementById("optDryRun").addEventListener("change", function (e) {
      state.dryRun = !!e.target.checked;
      renderCommandBox();
    });
    document.getElementById("optKeepSync").addEventListener("change", function (e) {
      state.keepSync = !!e.target.checked;
      renderCommandBox();
    });
    document.getElementById("optElevate").addEventListener("change", function (e) {
      state.elevate = !!e.target.checked;
      renderCommandBox();
    });
    document.getElementById("customHomeInput").addEventListener("input", function (e) {
      state.customHome = e.target.value;
      renderCommandBox();
    });

    document.querySelectorAll(".code-tab").forEach(function (btn) {
      btn.addEventListener("click", function () {
        state.codeTab = btn.getAttribute("data-codetab");
        document.querySelectorAll(".code-tab").forEach(function (b) {
          b.classList.toggle("active", b === btn);
        });
        renderCommandBox();
      });
    });

    document.getElementById("copyCmdBtn").addEventListener("click", function (e) {
      copyText(document.getElementById("generatedCmd").textContent, e.currentTarget);
    });

    document.querySelectorAll("#guardModeGroup [data-gmode]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        state.guardMode = btn.getAttribute("data-gmode");
        syncSegmentActive("guardModeGroup", "gmode", state.guardMode);
        updateGuardPlaceholder();
        renderGuardResult();
      });
    });

    document.getElementById("guardEvalBtn").addEventListener("click", renderGuardResult);
    document.getElementById("guardInput").addEventListener("keydown", function (e) {
      if (e.key === "Enter") renderGuardResult();
    });
    document.getElementById("copyGuardCliBtn").addEventListener("click", function (e) {
      copyText(document.getElementById("guardLocalCli").textContent, e.currentTarget);
    });

    document.querySelectorAll("#moduleTabs [data-mtab]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        state.moduleTab = btn.getAttribute("data-mtab");
        syncSegmentActive("moduleTabs", "mtab", state.moduleTab);
        renderModules();
      });
    });
  }

  bindEvents();
  renderGuardPresets();
  applyLanguage(state.lang, false);
})();
