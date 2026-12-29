(() => {
  const KEY_STORAGE = "ai_web_studio_admin_key";
  const LAST_SLUG_STORAGE = "ai_web_studio_last_slug";
  const MAX_IMAGES = 3;
  const MAX_IMAGE_BYTES = 4 * 1024 * 1024;
  const ALLOWED_EXT = [".html", ".css", ".js", ".json", ".svg", ".txt", ".md"];

  const STATUS_OPTIONS = ["yangi", "bog'lanildi", "yakunlandi", "bekor qilindi"];
  const STATUS_LABELS = {
    yangi: "Yangi",
    "bog'lanildi": "Bog‘lanildi",
    yakunlandi: "Yakunlandi",
    "bekor qilindi": "Bekor qilindi",
  };

  const state = {
    authRequired: false,
    adminKey: safeGet(KEY_STORAGE, ""),
    projects: [],
    slug: "",
    project: null,
    files: {},
    drafts: {},
    activeFile: "",
    activePage: "index.html",
    activeTab: "preview",
    device: "desktop",
    selectMode: false,
    selectedElement: null,
    lastRuntimeError: null,
    messages: [],
    versions: [],
    validation: { ok: false, warnings: [], html_pages: [] },
    previewHtml: "",
    liveBrief: {},
    quickOptions: [],
    pendingImages: [],
    leads: [],
    isStreaming: false,
    abortController: null,
    briefExpanded: true,
    confirmResolver: null,
  };

  const el = {};

  function safeGet(k, fallback = "") {
    try {
      return localStorage.getItem(k) || fallback;
    } catch {
      return fallback;
    }
  }

  function safeSet(k, v) {
    try {
      if (v) localStorage.setItem(k, v);
      else localStorage.removeItem(k);
    } catch {}
  }

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function renderMarkdown(raw) {
    let text = String(raw || "");
    const blocks = [];
    const inlines = [];

    text = text.replace(/```[a-zA-Z0-9_-]*\n?([\s\S]*?)```/g, (_, code) => {
      const idx = blocks.length;
      blocks.push(`<pre><code>${esc(code.trim())}</code></pre>`);
      return `@@STUDIO_BLOCK_${idx}@@`;
    });

    text = text.replace(/`([^`\n]+)`/g, (_, code) => {
      const idx = inlines.length;
      inlines.push(`<code>${esc(code)}</code>`);
      return `@@STUDIO_INLINE_${idx}@@`;
    });

    text = esc(text);
    text = text.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");

    const lines = text.split("\n");
    const out = [];
    let inList = false;

    for (const line of lines) {
      const trimmed = line.trim();
      const mList = trimmed.match(/^[-*]\s+(.*)$/);
      if (mList) {
        if (!inList) {
          out.push("<ul>");
          inList = true;
        }
        out.push(`<li>${mList[1]}</li>`);
      } else {
        if (inList) {
          out.push("</ul>");
          inList = false;
        }
        if (trimmed) {
          out.push(`<p>${trimmed}</p>`);
        }
      }
    }
    if (inList) out.push("</ul>");

    let html = out.join("");
    html = html.replace(/@@STUDIO_BLOCK_(\d+)@@/g, (_, i) => blocks[Number(i)] || "");
    html = html.replace(/@@STUDIO_INLINE_(\d+)@@/g, (_, i) => inlines[Number(i)] || "");
    return html;
  }

  function formatDate(raw) {
    if (!raw) return "-";
    const d = new Date(raw);
    if (Number.isNaN(d.getTime())) return String(raw).slice(0, 16);
    try {
      return new Intl.DateTimeFormat("uz-UZ", {
        timeZone: "Asia/Tashkent",
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
      }).format(d);
    } catch {
      return d.toISOString().replace("T", " ").slice(0, 16);
    }
  }

  function toast(message, type = "info") {
    const node = document.createElement("div");
    node.className = `toast ${type}`;
    node.textContent = message;
    el.toastContainer.appendChild(node);
    setTimeout(() => node.remove(), 3600);
  }

  function openModal(id) {
    document.getElementById(id)?.classList.remove("hidden");
  }

  function closeModal(id) {
    document.getElementById(id)?.classList.add("hidden");
  }

  function confirmDialog(title, text, okLabel = "Tasdiqlash") {
    el.cfTitle.textContent = title;
    el.cfText.textContent = text;
    el.cfOk.textContent = okLabel;
    openModal("confirmModal");
    return new Promise((resolve) => {
      state.confirmResolver = resolve;
    });
  }

  async function apiFetch(url, options = {}) {
    const headers = Object.assign({}, options.headers || {});
    if (state.adminKey) headers["X-Admin-Key"] = state.adminKey;
    if (options.body && !(options.body instanceof FormData) && !headers["Content-Type"]) {
      headers["Content-Type"] = "application/json";
    }
    const resp = await fetch(url, { ...options, headers });
    if (resp.status === 401) {
      state.authRequired = true;
      showAuthOverlay("Admin kaliti noto‘g‘ri yoki eskirgan.");
      throw new Error("401 Unauthorized");
    }
    if (!resp.ok) {
      let detail = `Server xatosi (${resp.status})`;
      try {
        const data = await resp.json();
        if (data.detail) detail = data.detail;
      } catch {}
      throw new Error(detail);
    }
    return resp;
  }

  function showAuthOverlay(errMsg = "") {
    el.authOverlay.classList.remove("hidden");
    el.authResetBtn.classList.remove("hidden");
    if (errMsg) {
      el.authError.textContent = errMsg;
      el.authError.classList.remove("hidden");
    } else {
      el.authError.classList.add("hidden");
    }
    setTimeout(() => el.authKeyInput.focus(), 60);
  }

  // ---------------- BOOTSTRAP ---------------- //

  async function bootstrap() {
    try {
      const resp = await fetch("/api/health");
      const info = await resp.json();
      state.authRequired = !!info.auth_required;
      if (state.authRequired) {
        el.authResetBtn.classList.remove("hidden");
        if (!state.adminKey) {
          showAuthOverlay();
          return;
        }
        await apiFetch("/api/auth/verify", { method: "POST" });
      }
      el.authOverlay.classList.add("hidden");
      await loadProjects(true);
    } catch (err) {
      if (err.message !== "401 Unauthorized") {
        toast(`Ulanishda xato: ${err.message}`, "err");
      }
    }
  }

  async function loadProjects(autoOpen = false) {
    const resp = await apiFetch("/api/projects");
    const data = await resp.json();
    state.projects = Array.isArray(data.projects) ? data.projects : [];
    renderProjectSelect();

    if (autoOpen) {
      const savedSlug = safeGet(LAST_SLUG_STORAGE, "");
      const found = state.projects.find((p) => p.slug === savedSlug);
      if (found) {
        await openProject(found.slug);
      } else if (state.projects.length > 0) {
        await openProject(state.projects[0].slug);
      } else {
        openModal("newProjectModal");
      }
    }
  }

  function renderProjectSelect() {
    if (!state.projects.length) {
      el.projectSelect.innerHTML = `<option value="">Loyiha yo‘q</option>`;
      return;
    }
    el.projectSelect.innerHTML = state.projects
      .map(
        (p) =>
          `<option value="${esc(p.slug)}" ${p.slug === state.slug ? "selected" : ""}>${esc(p.name)} (${esc(p.slug)})</option>`
      )
      .join("");
  }

  async function openProject(slug) {
    if (!slug) return;
    if (state.abortController) {
      state.abortController.abort();
      state.abortController = null;
    }
    state.slug = slug;
    safeSet(LAST_SLUG_STORAGE, slug);
    resetTransientState();

    try {
      const resp = await apiFetch(`/api/projects/${encodeURIComponent(slug)}`);
      const data = await resp.json();
      state.project = data.project;
      state.files = data.files || {};
      state.drafts = {};
      state.messages = data.messages || [];
      state.versions = data.versions || [];
      state.validation = data.validation || { ok: false, warnings: [], html_pages: [] };
      state.previewHtml = data.preview_html || "";
      state.liveBrief = (data.project && data.project.live_brief) || {};
      state.activePage = pickDefaultPage(state.files);
      state.activeFile = pickDefaultFile(state.files);

      renderProjectSelect();
      updateHeaderControls();
      renderLiveBrief();
      renderMessages();
      renderQuickOptions();
      renderValidationBar();
      renderPageSelect();
      renderFileTree();
      renderEditor();
      renderPreview();
      renderVersions();

      if (state.activeTab === "leads") {
        await loadLeads();
      }
      if (state.project.migrated_from_legacy) {
        toast("Eski saytingiz avtomatik ravishda index.html sifatida ochildi.", "info");
      }
    } catch (err) {
      toast(`Loyihani ochishda xato: ${err.message}`, "err");
    }
  }

  function resetTransientState() {
    state.selectMode = false;
    state.selectedElement = null;
    state.lastRuntimeError = null;
    state.quickOptions = [];
    state.pendingImages = [];
    updateSelectModeUI();
    renderSelectedElement();
    renderRuntimeError();
    renderImageBar();
  }

  function pickDefaultPage(files) {
    const keys = Object.keys(files).filter((k) => k.endsWith(".html")).sort();
    if (keys.includes("index.html")) return "index.html";
    return keys[0] || "index.html";
  }

  function pickDefaultFile(files) {
    const keys = Object.keys(files).sort();
    if (keys.includes("index.html")) return "index.html";
    return keys[0] || "";
  }

  function updateHeaderControls() {
    const hasProj = !!state.project;
    const hasFiles = Object.keys(state.files).length > 0;
    el.projectSettingsBtn.disabled = !hasProj;
    el.exportZipBtn.disabled = !hasFiles;
    if (hasProj && hasFiles && state.project.site_url) {
      el.openLiveBtn.href = state.project.site_url;
      el.openLiveBtn.classList.remove("disabled");
    } else {
      el.openLiveBtn.href = "#";
      el.openLiveBtn.classList.add("disabled");
    }
    el.forceBuildBtn.classList.toggle("hidden", !hasProj || hasFiles);
  }

  // ---------------- LIVE BRIEF ---------------- //

  function hasBriefData(b) {
    if (!b || typeof b !== "object") return false;
    return !!(
      b.loyiha_nomi ||
      b.soha ||
      b.uslub ||
      b.eslatmalar ||
      (Array.isArray(b.bolimlar) && b.bolimlar.length) ||
      (Array.isArray(b.funksiyalar) && b.funksiyalar.length)
    );
  }

  function renderLiveBrief() {
    const b = state.liveBrief || {};
    if (!hasBriefData(b)) {
      el.briefPanel.classList.add("hidden");
      return;
    }
    el.briefPanel.classList.remove("hidden");
    el.briefTitle.textContent = b.loyiha_nomi || "AI tushungan reja";
    const lines = [];
    if (b.soha) lines.push(`<div><strong>Soha:</strong> ${esc(b.soha)}</div>`);
    if (b.uslub) lines.push(`<div><strong>Uslub:</strong> ${esc(b.uslub)}</div>`);
    if (b.eslatmalar) lines.push(`<div><strong>Tafsilot:</strong> ${esc(b.eslatmalar)}</div>`);

    const chips = [];
    (b.bolimlar || []).slice(0, 8).forEach((s) => chips.push(`<span class="bchip">${esc(s)}</span>`));
    (b.funksiyalar || []).slice(0, 6).forEach((f) => chips.push(`<span class="bchip bchip-cyan">${esc(f)}</span>`));

    el.briefBody.innerHTML = lines.join("") + (chips.length ? `<div class="brief-chips">${chips.join("")}</div>` : "");
    el.briefBody.classList.toggle("hidden", !state.briefExpanded);
    el.briefChevron.textContent = state.briefExpanded ? "▾" : "▸";
  }

  // ---------------- VALIDATION BAR ---------------- //

  function renderValidationBar() {
    const v = state.validation || {};
    const fileCount = Object.keys(state.files).length;
    if (!state.project || fileCount === 0) {
      el.validationBar.innerHTML = "";
      return;
    }
    const badges = [];
    badges.push(`<span class="badge badge-info">${fileCount} ta fayl</span>`);
    if (v.has_form) {
      badges.push(
        v.has_lead_api
          ? `<span class="badge badge-ok">✓ Ariza API ulangan</span>`
          : `<span class="badge badge-warn">! Forma API tekshiring</span>`
      );
    }
    if (Array.isArray(v.warnings) && v.warnings.length) {
      badges.push(
        `<span class="badge badge-warn" title="${esc(v.warnings.join(" | "))}">⚠ ${v.warnings.length} ogohlantirish</span>`
      );
    } else if (v.has_index) {
      badges.push(`<span class="badge badge-ok">✓ Sifat OK</span>`);
    }
    el.validationBar.innerHTML = badges.join("");
  }

  // ---------------- CHAT RENDERING ---------------- //

  function renderMessages() {
    if (!state.project) {
      el.chatMessages.innerHTML = `
        <div class="empty-chat">
          <div class="empty-orb">✦</div>
          <h3>AI Web Studio v2</h3>
          <p>Yuqoridan <strong>+ Yangi</strong> tugmasini bosib loyiha yarating yoki mavjud saytingizni tanlang.</p>
        </div>`;
      return;
    }
    el.chatMessages.innerHTML = "";
    state.messages.forEach((m) => appendMessageNode(m));
    scrollChatBottom();
  }

  function appendMessageNode(msg) {
    const wrap = document.createElement("div");
    wrap.className = `msg msg-${msg.role === "user" ? "user" : "assistant"}`;

    const bubble = document.createElement("div");
    bubble.className = "msg-bubble";
    bubble.innerHTML = msg.role === "user" ? renderMarkdown(msg.content) : renderMarkdown(msg.content);
    wrap.appendChild(bubble);

    if (Array.isArray(msg.changed_files) && msg.changed_files.length) {
      const ops = document.createElement("div");
      ops.className = "file-ops";
      msg.changed_files.forEach((fp) => {
        const chip = document.createElement("button");
        chip.type = "button";
        chip.className = "fop-chip ok";
        chip.textContent = `✓ ${fp}`;
        chip.addEventListener("click", () => {
          if (fp in state.files) {
            state.activeFile = fp;
            switchTab("code");
            renderFileTree();
            renderEditor();
          }
        });
        ops.appendChild(chip);
      });
      wrap.appendChild(ops);
    }
    el.chatMessages.appendChild(wrap);
    return wrap;
  }

  function scrollChatBottom() {
    el.chatMessages.scrollTop = el.chatMessages.scrollHeight;
  }

  function renderQuickOptions() {
    const opts = state.quickOptions || [];
    if (!opts.length || state.isStreaming) {
      el.quickOptions.classList.add("hidden");
      el.quickOptions.innerHTML = "";
      return;
    }
    el.quickOptions.classList.remove("hidden");
    el.quickOptions.innerHTML = "";
    opts.forEach((opt) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "qopt-btn";
      b.textContent = opt;
      b.addEventListener("click", () => sendChatMessage({ text: opt }));
      el.quickOptions.appendChild(b);
    });
  }

  function renderSelectedElement() {
    const info = state.selectedElement;
    if (!info) {
      el.selectedElementBar.classList.add("hidden");
      return;
    }
    el.selectedElementBar.classList.remove("hidden");
    const txt = info.text ? ` — «${info.text.slice(0, 38)}»` : "";
    el.selectedElementText.textContent = `${info.selector || info.tag}${txt}`;
  }

  function renderRuntimeError() {
    if (!state.lastRuntimeError) {
      el.runtimeErrorBanner.classList.add("hidden");
      return;
    }
    el.runtimeErrorBanner.classList.remove("hidden");
    el.runtimeErrorMsg.textContent = state.lastRuntimeError.message || "Xatolik";
  }

  // ---------------- IMAGES (VISION) ---------------- //

  function addImageFiles(fileList) {
    const arr = Array.from(fileList || []);
    for (const file of arr) {
      if (!file.type.startsWith("image/")) continue;
      if (state.pendingImages.length >= MAX_IMAGES) {
        toast(`Ko‘pi bilan ${MAX_IMAGES} ta rasm biriktirish mumkin.`, "warn");
        break;
      }
      if (file.size > MAX_IMAGE_BYTES) {
        toast(`«${file.name}» 4 MB dan katta.`, "warn");
        continue;
      }
      const reader = new FileReader();
      reader.onload = () => {
        state.pendingImages.push({
          mime_type: file.type || "image/png",
          data_b64: String(reader.result || ""),
          name: file.name || "image.png",
        });
        renderImageBar();
      };
      reader.readAsDataURL(file);
    }
  }

  function renderImageBar() {
    if (!state.pendingImages.length) {
      el.imagePreviewBar.classList.add("hidden");
      el.imagePreviewBar.innerHTML = "";
      return;
    }
    el.imagePreviewBar.classList.remove("hidden");
    el.imagePreviewBar.innerHTML = "";
    state.pendingImages.forEach((img, idx) => {
      const box = document.createElement("div");
      box.className = "img-thumb";
      box.innerHTML = `<img src="${esc(img.data_b64)}" alt="${esc(img.name)}" />`;
      const rm = document.createElement("button");
      rm.type = "button";
      rm.textContent = "×";
      rm.addEventListener("click", () => {
        state.pendingImages.splice(idx, 1);
        renderImageBar();
      });
      box.appendChild(rm);
      el.imagePreviewBar.appendChild(box);
    });
  }

  // ---------------- STREAMING AI CHAT ---------------- //

  async function sendChatMessage({ text = "", forceBuild = false, runtimeError = null } = {}) {
    if (!state.slug) {
      openModal("newProjectModal");
      return;
    }
    if (state.isStreaming) {
      state.abortController?.abort();
      return;
    }

    const msgText = String(text || el.chatInput.value || "").trim();
    const imagesToSend = state.pendingImages.map((i) => ({
      mime_type: i.mime_type,
      data_b64: i.data_b64,
    }));

    if (!msgText && !imagesToSend.length && !forceBuild && !runtimeError) return;

    const displayText =
      msgText ||
      (runtimeError ? `⚡ Avto-tuzatish: ${runtimeError.message}` : "") ||
      (forceBuild ? "Tayyor, barcha fayllarni hozir yaratib ber." : "Shu rasm asosida sayt yarat.");

    const selectedEl = state.selectedElement;
    el.chatInput.value = "";
    state.pendingImages = [];
    state.quickOptions = [];
    state.selectedElement = null;
    renderImageBar();
    renderQuickOptions();
    renderSelectedElement();

    const userMsgObj = { role: "user", content: displayText, changed_files: [] };
    state.messages.push(userMsgObj);
    appendMessageNode(userMsgObj);

    // Live assistant placeholder
    const liveWrap = document.createElement("div");
    liveWrap.className = "msg msg-assistant";
    const statusLine = document.createElement("div");
    statusLine.className = "stream-status";
    statusLine.textContent = "AI tayyorlanmoqda...";
    const liveBubble = document.createElement("div");
    liveBubble.className = "msg-bubble";
    liveBubble.innerHTML = `<span class="stream-cursor"></span>`;
    const liveOps = document.createElement("div");
    liveOps.className = "file-ops";
    liveWrap.appendChild(statusLine);
    liveWrap.appendChild(liveBubble);
    liveWrap.appendChild(liveOps);
    el.chatMessages.appendChild(liveWrap);
    scrollChatBottom();

    const opChips = new Map();
    let proseAcc = "";

    state.isStreaming = true;
    state.abortController = new AbortController();
    el.sendBtn.textContent = "■ To‘xtatish";
    el.sendBtn.classList.remove("btn-primary");
    el.sendBtn.classList.add("btn-danger");

    try {
      const resp = await fetch(`/api/projects/${encodeURIComponent(state.slug)}/chat`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(state.adminKey ? { "X-Admin-Key": state.adminKey } : {}),
        },
        body: JSON.stringify({
          message: msgText,
          images: imagesToSend,
          selected_element: selectedEl,
          runtime_error: runtimeError,
          active_page: state.activePage,
          force_build: forceBuild,
        }),
        signal: state.abortController.signal,
      });

      if (resp.status === 401) {
        showAuthOverlay("Admin kaliti noto‘g‘ri.");
        throw new Error("401 Unauthorized");
      }
      if (!resp.ok) {
        let errTxt = `Server xatosi (${resp.status})`;
        try {
          const j = await resp.json();
          if (j.detail) errTxt = j.detail;
        } catch {}
        throw new Error(errTxt);
      }

      const reader = resp.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let sseBuf = "";

      const handleEvent = (eventName, payload) => {
        if (eventName === "status") {
          statusLine.textContent = payload.text || "Ishlamoqda...";
        } else if (eventName === "prose") {
          proseAcc += payload.delta || "";
          liveBubble.innerHTML = renderMarkdown(proseAcc) + `<span class="stream-cursor"></span>`;
          scrollChatBottom();
        } else if (eventName === "file_start") {
          const p = payload.path || "fayl";
          const verb = payload.mode === "patch" ? "tahrirlanmoqda" : payload.mode === "delete" ? "o‘chirilmoqda" : "yozilmoqda";
          statusLine.textContent = `${p} ${verb}...`;
          const chip = document.createElement("button");
          chip.type = "button";
          chip.className = "fop-chip running";
          chip.textContent = `⟳ ${p}`;
          opChips.set(p, chip);
          liveOps.appendChild(chip);
          scrollChatBottom();
        } else if (eventName === "file_progress") {
          const p = payload.path || "";
          const chip = opChips.get(p);
          if (chip) chip.textContent = `⟳ ${p} (${Math.round((payload.chars || 0) / 100) / 10}k)`;
        } else if (eventName === "file_applied") {
          const p = payload.path || "";
          const sym = payload.mode === "delete" ? "✕" : payload.mode === "patch" ? "~" : "✓";
          let chip = opChips.get(p);
          if (!chip) {
            chip = document.createElement("button");
            chip.type = "button";
            opChips.set(p, chip);
            liveOps.appendChild(chip);
          }
          chip.className = "fop-chip ok";
          chip.textContent = `${sym} ${p}${payload.info ? ` · ${payload.info}` : ""}`;
          chip.addEventListener("click", () => {
            if (p in state.files) {
              state.activeFile = p;
              switchTab("code");
              renderFileTree();
              renderEditor();
            }
          });
        } else if (eventName === "file_warning") {
          const wChip = document.createElement("span");
          wChip.className = "fop-chip warn";
          wChip.textContent = `⚠ ${payload.message || payload.path}`;
          liveOps.appendChild(wChip);
        } else if (eventName === "error") {
          toast(payload.message || "AI xatosi", "err");
          statusLine.textContent = payload.message || "Xatolik yuz berdi";
          liveBubble.innerHTML = renderMarkdown(proseAcc || `**Xatolik:** ${payload.message || "Noma’lum xato"}`);
        } else if (eventName === "done") {
          statusLine.remove();
          liveBubble.innerHTML = renderMarkdown(payload.reply || proseAcc);

          state.messages.push({
            role: "assistant",
            content: payload.reply || proseAcc,
            changed_files: [...(payload.changed_files || []), ...(payload.deleted_files || [])],
          });

          state.files = payload.files || state.files;
          state.drafts = {};
          state.versions = payload.versions || state.versions;
          state.validation = payload.validation || state.validation;
          state.liveBrief = payload.live_brief || state.liveBrief;
          state.quickOptions = Array.isArray(payload.quick_options) ? payload.quick_options : [];

          if (payload.project_name && state.project) {
            state.project.name = payload.project_name;
            const projItem = state.projects.find((x) => x.slug === state.slug);
            if (projItem) projItem.name = payload.project_name;
            renderProjectSelect();
          }

          if (!state.files[state.activePage]) {
            state.activePage = pickDefaultPage(state.files);
          }
          if (!state.files[state.activeFile]) {
            state.activeFile = pickDefaultFile(state.files);
          }

          if (payload.preview_html !== undefined) {
            state.previewHtml = payload.preview_html;
          }
          if ((payload.changed_files || []).length || (payload.deleted_files || []).length) {
            state.lastRuntimeError = null;
            renderRuntimeError();
            toast("Fayllar yangilandi va bazaga saqlandi!", "ok");
          }

          updateHeaderControls();
          renderLiveBrief();
          renderValidationBar();
          renderPageSelect();
          renderFileTree();
          renderEditor();
          renderPreview();
          renderVersions();
          scrollChatBottom();
        }
      };

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        sseBuf += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
        let sepIdx;
        while ((sepIdx = sseBuf.indexOf("\n\n")) !== -1) {
          const rawEvent = sseBuf.slice(0, sepIdx);
          sseBuf = sseBuf.slice(sepIdx + 2);
          let evName = "message";
          const dataLines = [];
          for (const line of rawEvent.split("\n")) {
            if (line.startsWith("event:")) evName = line.slice(6).trim();
            else if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
          }
          if (dataLines.length) {
            try {
              handleEvent(evName, JSON.parse(dataLines.join("\n")));
            } catch {}
          }
        }
      }
    } catch (err) {
      if (err.name === "AbortError") {
        statusLine.textContent = "To‘xtatildi.";
        liveBubble.innerHTML = renderMarkdown(proseAcc || "*Generatsiya to‘xtatildi.*");
      } else if (err.message !== "401 Unauthorized") {
        statusLine.textContent = "Xatolik.";
        liveBubble.innerHTML = renderMarkdown(`**Xatolik:** ${err.message}`);
        toast(err.message, "err");
      }
    } finally {
      state.isStreaming = false;
      state.abortController = null;
      el.sendBtn.textContent = "Yuborish ↑";
      el.sendBtn.classList.remove("btn-danger");
      el.sendBtn.classList.add("btn-primary");
      renderQuickOptions();
    }
  }

  // ---------------- PREVIEW ---------------- //

  function renderPageSelect() {
    const pages = Object.keys(state.files).filter((p) => p.endsWith(".html")).sort();
    if (pages.length <= 1) {
      el.pageSelect.classList.add("hidden");
      return;
    }
    el.pageSelect.classList.remove("hidden");
    el.pageSelect.innerHTML = pages
      .map((p) => `<option value="${esc(p)}" ${p === state.activePage ? "selected" : ""}>${esc(p)}</option>`)
      .join("");
  }

  function renderPreview() {
    const hasFiles = Object.keys(state.files).length > 0 && !!state.previewHtml;
    el.previewEmpty.classList.toggle("hidden", hasFiles);
    el.previewStage.classList.toggle("hidden", !hasFiles);
    if (!hasFiles) {
      el.previewFrame.srcdoc = "";
      return;
    }
    el.previewStage.setAttribute("data-device", state.device);
    el.previewFrame.srcdoc = state.previewHtml;
  }

  async function refreshPreview() {
    if (!state.slug || !Object.keys(state.files).length) return;
    try {
      const resp = await apiFetch(`/api/projects/${encodeURIComponent(state.slug)}/preview`, {
        method: "POST",
        body: JSON.stringify({
          active_page: state.activePage,
          draft_files: Object.keys(state.drafts).length ? state.drafts : null,
        }),
      });
      const data = await resp.json();
      state.previewHtml = data.preview_html || "";
      state.validation = data.validation || state.validation;
      renderValidationBar();
      renderPreview();
    } catch (err) {
      toast(`Preview xatosi: ${err.message}`, "err");
    }
  }

  function updateSelectModeUI() {
    el.selectModeBtn.classList.toggle("active-toggle", state.selectMode);
    el.selectModeBtn.textContent = state.selectMode ? "⌖ Tanlanmoqda..." : "⌖ Tanlash";
    try {
      el.previewFrame.contentWindow?.postMessage(
        { type: "set_select_mode", enabled: state.selectMode },
        "*"
      );
    } catch {}
  }

  // ---------------- FILE TREE & CODE EDITOR ---------------- //

  function extClass(path) {
    if (path.endsWith(".html")) return ["ext-html", "H"];
    if (path.endsWith(".css")) return ["ext-css", "C"];
    if (path.endsWith(".js")) return ["ext-js", "J"];
    return ["ext-other", "F"];
  }

  function renderFileTree() {
    const keys = Object.keys(state.files).sort();
    if (!keys.length) {
      el.fileTree.innerHTML = `<div class="muted" style="padding:10px;">Hali fayl yo‘q.</div>`;
      return;
    }
    el.fileTree.innerHTML = "";
    keys.forEach((path) => {
      const row = document.createElement("div");
      row.className = `file-item ${path === state.activeFile ? "active" : ""}`;
      const [cls, badge] = extClass(path);
      const slash = path.lastIndexOf("/");
      const dir = slash !== -1 ? path.slice(0, slash + 1) : "";
      const name = slash !== -1 ? path.slice(slash + 1) : path;
      const dirty = path in state.drafts ? " ●" : "";

      row.innerHTML = `
        <div class="file-item-left" title="${esc(path)}">
          <span class="file-ext ${cls}">${badge}</span>
          <span class="file-name"><span class="file-dir">${esc(dir)}</span>${esc(name)}${dirty ? `<span style="color:#f59e0b">${dirty}</span>` : ""}</span>
        </div>`;

      row.addEventListener("click", () => {
        state.activeFile = path;
        renderFileTree();
        renderEditor();
      });

      if (path !== "index.html") {
        const delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "file-del";
        delBtn.title = "Faylni o‘chirish";
        delBtn.textContent = "✕";
        delBtn.addEventListener("click", async (e) => {
          e.stopPropagation();
          const ok = await confirmDialog("Faylni o‘chirish", `«${path}» fayli o‘chirilsinmi?`, "O‘chirish");
          if (ok) await deleteFile(path);
        });
        row.appendChild(delBtn);
      }

      el.fileTree.appendChild(row);
    });
  }

  function renderEditor() {
    const p = state.activeFile;
    if (!p || !(p in state.files)) {
      el.activeFilePath.textContent = "Fayl tanlanmagan";
      el.codeEditor.value = "";
      el.codeEditor.disabled = true;
      el.saveFileBtn.disabled = true;
      el.copyCodeBtn.disabled = true;
      el.dirtyDot.classList.add("hidden");
      return;
    }
    el.activeFilePath.textContent = p;
    el.codeEditor.disabled = false;
    el.copyCodeBtn.disabled = false;
    el.codeEditor.value = p in state.drafts ? state.drafts[p] : state.files[p];
    const isDirty = p in state.drafts;
    el.dirtyDot.classList.toggle("hidden", !isDirty);
    el.saveFileBtn.disabled = !isDirty;
  }

  async function saveActiveFile() {
    const p = state.activeFile;
    if (!state.slug || !p) return;
    const content = el.codeEditor.value;
    el.saveFileBtn.disabled = true;
    try {
      const resp = await apiFetch(`/api/projects/${encodeURIComponent(state.slug)}/files`, {
        method: "PUT",
        body: JSON.stringify({
          file_path: p,
          content,
          create_snapshot: !!el.saveSnapshotCheck.checked,
        }),
      });
      const data = await resp.json();
      state.files[p] = content;
      delete state.drafts[p];
      state.versions = data.versions || state.versions;
      state.validation = data.validation || state.validation;
      if (state.activePage === "index.html") {
        state.previewHtml = data.preview_html || state.previewHtml;
        renderPreview();
      } else {
        await refreshPreview();
      }
      renderFileTree();
      renderEditor();
      renderValidationBar();
      renderVersions();
      toast(`«${p}» saqlandi.`, "ok");
    } catch (err) {
      el.saveFileBtn.disabled = false;
      toast(`Saqlashda xato: ${err.message}`, "err");
    }
  }

  async function deleteFile(path) {
    try {
      const resp = await apiFetch(`/api/projects/${encodeURIComponent(state.slug)}/files/delete`, {
        method: "POST",
        body: JSON.stringify({ file_path: path }),
      });
      const data = await resp.json();
      state.files = data.files || {};
      delete state.drafts[path];
      state.validation = data.validation || state.validation;
      if (state.activeFile === path) state.activeFile = pickDefaultFile(state.files);
      if (state.activePage === path) state.activePage = pickDefaultPage(state.files);
      state.previewHtml = data.preview_html || "";
      renderPageSelect();
      renderFileTree();
      renderEditor();
      renderValidationBar();
      renderPreview();
      toast(`«${path}» o‘chirildi.`, "info");
    } catch (err) {
      toast(err.message, "err");
    }
  }

  // ---------------- VERSIONS ---------------- //

  function renderVersions() {
    if (!state.versions.length) {
      el.versionsList.innerHTML = `<div class="muted">Hali saqlangan versiyalar yo‘q.</div>`;
      return;
    }
    el.versionsList.innerHTML = "";
    state.versions.forEach((v, idx) => {
      const card = document.createElement("div");
      card.className = "item-card";
      card.innerHTML = `
        <div class="item-main">
          <div class="item-title">${esc(v.label || "Versiya")}${idx === 0 ? ' <span class="badge badge-ok" style="margin-left:6px;">Oxirgi</span>' : ""}</div>
          <div class="item-meta">${esc(formatDate(v.created_at))}</div>
        </div>`;
      const actions = document.createElement("div");
      actions.className = "item-actions";
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn btn-secondary btn-sm";
      btn.textContent = "↩ Qaytarish";
      btn.addEventListener("click", async () => {
        const ok = await confirmDialog(
          "Versiyani qaytarish",
          `Loyiha «${v.label}» holatiga qaytarilsinmi?`,
          "Qaytarish"
        );
        if (ok) await restoreVersion(v.id);
      });
      actions.appendChild(btn);
      card.appendChild(actions);
      el.versionsList.appendChild(card);
    });
  }

  async function restoreVersion(versionId) {
    try {
      const resp = await apiFetch(
        `/api/projects/${encodeURIComponent(state.slug)}/versions/${encodeURIComponent(versionId)}/restore`,
        { method: "POST" }
      );
      const data = await resp.json();
      state.files = data.files || {};
      state.drafts = {};
      state.messages = data.messages || state.messages;
      state.versions = data.versions || state.versions;
      state.validation = data.validation || state.validation;
      state.previewHtml = data.preview_html || "";
      state.activePage = pickDefaultPage(state.files);
      state.activeFile = pickDefaultFile(state.files);
      renderMessages();
      renderPageSelect();
      renderFileTree();
      renderEditor();
      renderValidationBar();
      renderPreview();
      renderVersions();
      switchTab("preview");
      toast("Tanlangan versiya tiklandi!", "ok");
    } catch (err) {
      toast(`Tiklashda xato: ${err.message}`, "err");
    }
  }

  // ---------------- LEADS ---------------- //

  async function loadLeads() {
    const scope = el.leadScopeSelect.value;
    const qs = scope === "current" && state.slug ? `?project_slug=${encodeURIComponent(state.slug)}` : "";
    try {
      const resp = await apiFetch(`/api/leads${qs}`);
      const data = await resp.json();
      state.leads = Array.isArray(data.leads) ? data.leads : [];
      renderLeads();
    } catch (err) {
      toast(`Arizalarni olishda xato: ${err.message}`, "err");
    }
  }

  function getFilteredLeads() {
    const st = el.leadStatusSelect.value;
    return state.leads.filter((l) => !st || String(l.status || "").toLowerCase() === st);
  }

  function renderLeads() {
    const all = state.leads;
    const filtered = getFilteredLeads();
    const newCnt = all.filter((l) => String(l.status || "").toLowerCase() === "yangi").length;
    const contactedCnt = all.filter((l) => String(l.status || "").toLowerCase() === "bog'lanildi").length;
    const doneCnt = all.filter((l) => String(l.status || "").toLowerCase() === "yakunlandi").length;

    el.leadsStats.innerHTML = `
      <div class="stat-card"><div class="stat-label">Jami</div><div class="stat-val">${all.length}</div></div>
      <div class="stat-card"><div class="stat-label">Yangi</div><div class="stat-val" style="color:#67e8f9;">${newCnt}</div></div>
      <div class="stat-card"><div class="stat-label">Bog‘lanildi</div><div class="stat-val" style="color:#fcd34d;">${contactedCnt}</div></div>
      <div class="stat-card"><div class="stat-label">Yakunlandi</div><div class="stat-val" style="color:#6ee7b7;">${doneCnt}</div></div>`;

    if (!filtered.length) {
      el.leadsList.innerHTML = `<div class="muted">Tanlangan filtr bo‘yicha ariza topilmadi.</div>`;
      return;
    }

    el.leadsList.innerHTML = "";
    filtered.forEach((lead) => {
      const card = document.createElement("div");
      card.className = "item-card";
      const noteHtml = lead.note ? `<div class="item-note">${esc(lead.note)}</div>` : "";
      card.innerHTML = `
        <div class="item-main">
          <div class="item-title">${esc(lead.customer_name || "-")} · <span style="font-family:var(--font-mono);color:#a5f3fc;">${esc(lead.phone || "-")}</span></div>
          <div class="item-meta">Loyiha: <code>${esc(lead.project_slug || "-")}</code> · ${esc(formatDate(lead.created_at))}</div>
          ${noteHtml}
        </div>`;

      const actions = document.createElement("div");
      actions.className = "item-actions";
      const sel = document.createElement("select");
      sel.className = "select select-sm";
      const cur = String(lead.status || "yangi").toLowerCase();
      STATUS_OPTIONS.forEach((opt) => {
        const o = document.createElement("option");
        o.value = opt;
        o.textContent = STATUS_LABELS[opt] || opt;
        if (opt === cur) o.selected = true;
        sel.appendChild(o);
      });
      const saveBtn = document.createElement("button");
      saveBtn.type = "button";
      saveBtn.className = "btn btn-secondary btn-sm";
      saveBtn.textContent = "Saqlash";
      saveBtn.disabled = true;
      sel.addEventListener("change", () => {
        saveBtn.disabled = sel.value === cur;
      });
      saveBtn.addEventListener("click", async () => {
        try {
          await apiFetch(`/api/leads/${encodeURIComponent(lead.id)}`, {
            method: "PATCH",
            body: JSON.stringify({ status: sel.value }),
          });
          lead.status = sel.value;
          renderLeads();
          toast("Ariza holati yangilandi.", "ok");
        } catch (err) {
          toast(err.message, "err");
        }
      });
      actions.appendChild(sel);
      actions.appendChild(saveBtn);
      card.appendChild(actions);
      el.leadsList.appendChild(card);
    });
  }

  function exportLeadsCsv() {
    const rows = getFilteredLeads();
    if (!rows.length) return toast("Eksport qilish uchun ariza yo‘q.", "warn");
    const cell = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;
    const lines = [["ID", "Loyiha", "Ism", "Telefon", "Izoh", "Holat", "Sana"].map(cell).join(",")];
    rows.forEach((l) => {
      lines.push(
        [l.id, l.project_slug, l.customer_name, l.phone, l.note, l.status, formatDate(l.created_at)]
          .map(cell)
          .join(",")
      );
    });
    const blob = new Blob(["\uFEFF" + lines.join("\n")], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "arizalar.csv";
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  }

  // ---------------- TABS ---------------- //

  function switchTab(tab) {
    state.activeTab = tab;
    document.querySelectorAll(".studio-tab").forEach((b) => {
      b.classList.toggle("active", b.dataset.tab === tab);
    });
    document.querySelectorAll(".tab-panel").forEach((p) => {
      p.classList.toggle("active", p.id === `tab-${tab}`);
    });
    el.previewTools.classList.toggle("hidden", tab !== "preview");

    if (tab === "preview" && Object.keys(state.drafts).length > 0) {
      refreshPreview();
    } else if (tab === "leads") {
      loadLeads();
    }
  }

  // ---------------- EVENTS ---------------- //

  function bindEvents() {
    // Auth
    el.authForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const key = el.authKeyInput.value.trim();
      if (!key) return;
      state.adminKey = key;
      try {
        await apiFetch("/api/auth/verify", { method: "POST" });
        safeSet(KEY_STORAGE, key);
        el.authOverlay.classList.add("hidden");
        el.authError.classList.add("hidden");
        await loadProjects(true);
      } catch (err) {
        el.authError.textContent = "Kalit noto‘g‘ri. Qayta tekshiring.";
        el.authError.classList.remove("hidden");
      }
    });

    el.authResetBtn.addEventListener("click", () => {
      safeSet(KEY_STORAGE, "");
      state.adminKey = "";
      el.authKeyInput.value = "";
      showAuthOverlay();
    });

    // Modal close buttons
    document.querySelectorAll("[data-close]").forEach((btn) => {
      btn.addEventListener("click", () => closeModal(btn.dataset.close));
    });

    // Confirm modal
    el.cfCancel.addEventListener("click", () => {
      closeModal("confirmModal");
      state.confirmResolver?.(false);
      state.confirmResolver = null;
    });
    el.cfOk.addEventListener("click", () => {
      closeModal("confirmModal");
      state.confirmResolver?.(true);
      state.confirmResolver = null;
    });

    // Project switcher
    el.projectSelect.addEventListener("change", () => {
      if (el.projectSelect.value) openProject(el.projectSelect.value);
    });

    el.newProjectBtn.addEventListener("click", () => {
      el.npName.value = "";
      el.npSlug.value = "";
      el.npTg.value = "";
      openModal("newProjectModal");
      setTimeout(() => el.npName.focus(), 60);
    });

    el.newProjectForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const name = el.npName.value.trim();
      if (!name) return;
      el.npSubmit.disabled = true;
      try {
        const resp = await apiFetch("/api/projects", {
          method: "POST",
          body: JSON.stringify({
            name,
            slug: el.npSlug.value.trim() || null,
            telegram_chat_id: el.npTg.value.trim() || null,
          }),
        });
        const data = await resp.json();
        closeModal("newProjectModal");
        await loadProjects(false);
        await openProject(data.slug);
        toast(`«${data.name}» loyihasi yaratildi.`, "ok");
      } catch (err) {
        toast(err.message, "err");
      } finally {
        el.npSubmit.disabled = false;
      }
    });

    // Project settings
    el.projectSettingsBtn.addEventListener("click", () => {
      if (!state.project) return;
      el.psName.value = state.project.name || "";
      el.psTg.value = state.project.telegram_chat_id || "";
      el.psSiteUrl.value = state.project.site_url || "";
      el.psLeadUrl.value = state.project.lead_endpoint || "";
      openModal("projectSettingsModal");
    });

    el.psCopySite.addEventListener("click", () => copyText(el.psSiteUrl.value, "Sayt havolasi nusxalandi."));
    el.psCopyLead.addEventListener("click", () => copyText(el.psLeadUrl.value, "API manzili nusxalandi."));

    el.projectSettingsForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!state.slug) return;
      el.psSaveBtn.disabled = true;
      try {
        await apiFetch(`/api/projects/${encodeURIComponent(state.slug)}`, {
          method: "PATCH",
          body: JSON.stringify({
            name: el.psName.value.trim(),
            telegram_chat_id: el.psTg.value.trim(),
          }),
        });
        state.project.name = el.psName.value.trim();
        state.project.telegram_chat_id = el.psTg.value.trim();
        const item = state.projects.find((p) => p.slug === state.slug);
        if (item) item.name = state.project.name;
        renderProjectSelect();
        closeModal("projectSettingsModal");
        toast("Sozlamalar saqlandi.", "ok");
      } catch (err) {
        toast(err.message, "err");
      } finally {
        el.psSaveBtn.disabled = false;
      }
    });

    el.psDeleteBtn.addEventListener("click", async () => {
      if (!state.slug) return;
      const ok = await confirmDialog(
        "Loyihani o‘chirish",
        `«${state.project?.name || state.slug}» va uning barcha fayl/versiyalari butunlay o‘chirilsinmi?`,
        "Ha, o‘chirish"
      );
      if (!ok) return;
      try {
        await apiFetch(`/api/projects/${encodeURIComponent(state.slug)}`, { method: "DELETE" });
        closeModal("projectSettingsModal");
        state.slug = "";
        state.project = null;
        state.files = {};
        state.previewHtml = "";
        safeSet(LAST_SLUG_STORAGE, "");
        await loadProjects(true);
        if (!state.projects.length) {
          updateHeaderControls();
          renderMessages();
          renderPreview();
        }
        toast("Loyiha o‘chirildi.", "info");
      } catch (err) {
        toast(err.message, "err");
      }
    });

    // Export ZIP
    el.exportZipBtn.addEventListener("click", async () => {
      if (!state.slug) return;
      try {
        const resp = await apiFetch(`/api/projects/${encodeURIComponent(state.slug)}/export`);
        const blob = await resp.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `${state.slug}.zip`;
        a.click();
        setTimeout(() => URL.revokeObjectURL(url), 2000);
        toast("ZIP fayl yuklab olindi.", "ok");
      } catch (err) {
        toast(err.message, "err");
      }
    });

    // Mobile switcher
    document.querySelectorAll(".mob-tab").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".mob-tab").forEach((b) => b.classList.toggle("active", b === btn));
        el.workspace.setAttribute("data-mobile-pane", btn.dataset.pane);
      });
    });

    // Brief toggle
    el.briefToggle.addEventListener("click", () => {
      state.briefExpanded = !state.briefExpanded;
      renderLiveBrief();
    });

    // Chat composer
    el.chatComposer.addEventListener("submit", (e) => {
      e.preventDefault();
      sendChatMessage();
    });

    el.chatInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        sendChatMessage();
      }
    });

    el.chatInput.addEventListener("paste", (e) => {
      const items = e.clipboardData?.items;
      if (!items) return;
      const imgs = [];
      for (const it of items) {
        if (it.type.startsWith("image/")) {
          const f = it.getAsFile();
          if (f) imgs.push(f);
        }
      }
      if (imgs.length) addImageFiles(imgs);
    });

    el.chatPane.addEventListener("dragover", (e) => e.preventDefault());
    el.chatPane.addEventListener("drop", (e) => {
      e.preventDefault();
      if (e.dataTransfer?.files?.length) addImageFiles(e.dataTransfer.files);
    });

    el.attachBtn.addEventListener("click", () => el.imageInput.click());
    el.imageInput.addEventListener("change", () => {
      addImageFiles(el.imageInput.files);
      el.imageInput.value = "";
    });

    el.forceBuildBtn.addEventListener("click", () => {
      sendChatMessage({ forceBuild: true });
    });

    el.clearElementBtn.addEventListener("click", () => {
      state.selectedElement = null;
      renderSelectedElement();
    });

    el.autoFixBtn.addEventListener("click", () => {
      if (!state.lastRuntimeError) return;
      const err = state.lastRuntimeError;
      sendChatMessage({ runtimeError: err });
    });

    el.dismissErrorBtn.addEventListener("click", () => {
      state.lastRuntimeError = null;
      renderRuntimeError();
    });

    // Studio tabs
    document.querySelectorAll(".studio-tab").forEach((b) => {
      b.addEventListener("click", () => switchTab(b.dataset.tab));
    });

    // Preview toolbar
    el.pageSelect.addEventListener("change", () => {
      state.activePage = el.pageSelect.value;
      refreshPreview();
    });

    el.selectModeBtn.addEventListener("click", () => {
      state.selectMode = !state.selectMode;
      updateSelectModeUI();
      if (state.selectMode) toast("Preview ichidagi istalgan blokni bosing.", "info");
    });

    document.querySelectorAll(".seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.device = btn.dataset.device;
        document.querySelectorAll(".seg-btn").forEach((b) => b.classList.toggle("active", b === btn));
        el.previewStage.setAttribute("data-device", state.device);
      });
    });

    el.reloadPreviewBtn.addEventListener("click", refreshPreview);

    // Messages from Preview Bridge iframe
    window.addEventListener("message", (e) => {
      if (e.source !== el.previewFrame.contentWindow) return;
      const d = e.data || {};
      if (d.type === "preview_ready") {
        if (state.selectMode) updateSelectModeUI();
      } else if (d.type === "element_selected" && d.info) {
        state.selectedElement = d.info;
        state.selectMode = false;
        updateSelectModeUI();
        renderSelectedElement();
        el.chatInput.focus();
        el.workspace.setAttribute("data-mobile-pane", "chat");
        document.querySelectorAll(".mob-tab").forEach((b) => b.classList.toggle("active", b.dataset.pane === "chat"));
      } else if (d.type === "preview_error" && d.message) {
        state.lastRuntimeError = {
          message: String(d.message),
          source: String(d.source || "preview"),
          line: Number(d.line || 0),
        };
        renderRuntimeError();
      } else if (d.type === "preview_navigate" && d.page) {
        if (d.page in state.files) {
          state.activePage = d.page;
          renderPageSelect();
          refreshPreview();
        }
      }
    });

    // Code editor events
    el.codeEditor.addEventListener("input", () => {
      const p = state.activeFile;
      if (!p) return;
      const val = el.codeEditor.value;
      if (val === state.files[p]) delete state.drafts[p];
      else state.drafts[p] = val;
      const dirty = p in state.drafts;
      el.dirtyDot.classList.toggle("hidden", !dirty);
      el.saveFileBtn.disabled = !dirty;
      renderFileTree();
    });

    el.codeEditor.addEventListener("keydown", (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
        e.preventDefault();
        if (!el.saveFileBtn.disabled) saveActiveFile();
      } else if (e.key === "Tab") {
        e.preventDefault();
        const start = el.codeEditor.selectionStart;
        const end = el.codeEditor.selectionEnd;
        const v = el.codeEditor.value;
        el.codeEditor.value = v.slice(0, start) + "  " + v.slice(end);
        el.codeEditor.selectionStart = el.codeEditor.selectionEnd = start + 2;
        el.codeEditor.dispatchEvent(new Event("input"));
      }
    });

    el.saveFileBtn.addEventListener("click", saveActiveFile);
    el.copyCodeBtn.addEventListener("click", () => copyText(el.codeEditor.value, "Kod nusxalandi."));

    // New file
    el.newFileBtn.addEventListener("click", () => {
      if (!state.slug) return toast("Avval loyiha yarating.", "warn");
      el.nfPath.value = "";
      openModal("newFileModal");
      setTimeout(() => el.nfPath.focus(), 60);
    });

    el.newFileForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const raw = el.nfPath.value.trim().replace(/^\/+/, "");
      if (!raw) return;
      const hasValidExt = ALLOWED_EXT.some((ext) => raw.toLowerCase().endsWith(ext));
      if (!hasValidExt) {
        return toast(`Ruxsat etilgan kengaytmalar: ${ALLOWED_EXT.join(", ")}`, "warn");
      }
      el.nfSubmit.disabled = true;
      try {
        const starter = raw.endsWith(".html")
          ? `<!DOCTYPE html>\n<html lang="uz">\n<head>\n  <meta charset="UTF-8" />\n  <title>${esc(raw)}</title>\n  <link rel="stylesheet" href="css/style.css" />\n</head>\n<body>\n  <h1>Yangi sahifa</h1>\n</body>\n</html>\n`
          : "";
        const resp = await apiFetch(`/api/projects/${encodeURIComponent(state.slug)}/files`, {
          method: "PUT",
          body: JSON.stringify({ file_path: raw, content: starter, create_snapshot: false }),
        });
        const data = await resp.json();
        state.files[data.file_path] = starter;
        state.activeFile = data.file_path;
        state.validation = data.validation || state.validation;
        closeModal("newFileModal");
        renderPageSelect();
        renderFileTree();
        renderEditor();
        renderValidationBar();
        toast(`«${data.file_path}» yaratildi.`, "ok");
      } catch (err) {
        toast(err.message, "err");
      } finally {
        el.nfSubmit.disabled = false;
      }
    });

    // Leads filters
    el.leadScopeSelect.addEventListener("change", loadLeads);
    el.leadStatusSelect.addEventListener("change", renderLeads);
    el.refreshLeadsBtn.addEventListener("click", loadLeads);
    el.exportLeadsCsvBtn.addEventListener("click", exportLeadsCsv);
  }

  async function copyText(text, successMsg) {
    try {
      await navigator.clipboard.writeText(text || "");
      toast(successMsg, "ok");
    } catch {
      toast("Nusxalab bo‘lmadi.", "warn");
    }
  }

  function cacheElements() {
    const ids = [
      "authOverlay", "authForm", "authKeyInput", "authError", "authSubmitBtn", "authResetBtn",
      "projectSelect", "newProjectBtn", "projectSettingsBtn", "validationBar",
      "exportZipBtn", "openLiveBtn",
      "chatPane", "briefPanel", "briefToggle", "briefTitle", "briefChevron", "briefBody",
      "chatMessages", "quickOptions", "runtimeErrorBanner", "runtimeErrorMsg", "autoFixBtn", "dismissErrorBtn",
      "selectedElementBar", "selectedElementText", "clearElementBtn",
      "imagePreviewBar", "chatComposer", "imageInput", "chatInput", "attachBtn", "forceBuildBtn", "sendBtn",
      "previewTools", "pageSelect", "selectModeBtn", "reloadPreviewBtn",
      "previewEmpty", "previewStage", "previewFrame",
      "fileTree", "newFileBtn", "activeFilePath", "dirtyDot", "saveSnapshotCheck", "copyCodeBtn", "saveFileBtn", "codeEditor",
      "versionsList",
      "leadScopeSelect", "leadStatusSelect", "exportLeadsCsvBtn", "refreshLeadsBtn", "leadsStats", "leadsList",
      "newProjectModal", "newProjectForm", "npName", "npSlug", "npTg", "npSubmit",
      "projectSettingsModal", "projectSettingsForm", "psName", "psTg", "psSiteUrl", "psLeadUrl",
      "psCopySite", "psCopyLead", "psDeleteBtn", "psSaveBtn",
      "newFileModal", "newFileForm", "nfPath", "nfSubmit",
      "confirmModal", "cfTitle", "cfText", "cfCancel", "cfOk",
      "toastContainer",
    ];
    ids.forEach((id) => {
      el[id] = document.getElementById(id);
    });
    el.workspace = document.querySelector(".workspace");
  }

  document.addEventListener("DOMContentLoaded", () => {
    cacheElements();
    bindEvents();
    bootstrap();
  });
})();
// --- FAYL OXIRI ---
