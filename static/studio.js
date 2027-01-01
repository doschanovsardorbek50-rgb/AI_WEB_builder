(() => {
  const KEY_STORAGE = "yasa_ai_admin_key";
  const LAST_SLUG_STORAGE = "yasa_ai_last_slug";
  const MAX_IMAGES = 3;
  const MAX_IMAGE_BYTES = 4 * 1024 * 1024;
  const MAX_RECEIPT_BYTES = 2 * 1024 * 1024;
  const MAX_FILE_BYTES = 500_000;
  const MAX_PROJECT_FILES = 40;
  const ALLOWED_EXT = [".html", ".css", ".js", ".json", ".svg", ".txt", ".md"];
  const ALLOWED_CHAT_IMAGE_MIMES = ["image/jpeg", "image/jpg", "image/png", "image/webp", "image/gif"];
  const ALLOWED_RECEIPT_MIMES = ["image/jpeg", "image/png", "image/webp"];

  const STATUS_OPTIONS = ["yangi", "bog'lanildi", "yakunlandi", "bekor qilindi"];
  const STATUS_LABELS = {
    yangi: "Yangi",
    "bog'lanildi": "Bog‘lanildi",
    yakunlandi: "Yakunlandi",
    "bekor qilindi": "Bekor qilindi",
  };
  const PAY_STATUS_LABELS = {
    pending: "Kutilmoqda",
    paid: "Tasdiqlangan",
    rejected: "Rad etilgan",
  };

  const state = {
    config: null,
    supabase: null,
    authMode: "", // "supabase" | "api_key"
    accessToken: "",
    adminKey: safeGet(KEY_STORAGE, ""),
    pendingOtpEmail: "",
    workspaceInitialized: false,
    initializingWorkspace: false,

    me: null,
    publicPlans: [],
    paymentInfo: {},
    selectedPlanCode: "",
    receiptPayload: null, // { mime_type, data_b64 }
    adminSettings: null,

    projects: [],
    slug: "",
    openProjectSeq: 0,
    project: null,
    files: {},
    drafts: {},
    activeFile: "",
    activePage: "index.html",
    activeTab: "preview",
    activeAdminTab: "overview",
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

  function safeHttpUrl(url) {
    const s = String(url || "").trim();
    return /^https?:\/\//i.test(s) ? s : "";
  }

  function utf8Bytes(str) {
    try {
      return new TextEncoder().encode(String(str ?? "")).length;
    } catch {
      return String(str ?? "").length;
    }
  }

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function fmtUzs(n) {
    const v = Number(n || 0);
    return `${v.toLocaleString("ru-RU").replace(/,/g, " ")} so‘m`;
  }

  function formatDate(raw, dateOnly = false) {
    if (!raw) return "-";
    const d = new Date(raw);
    if (Number.isNaN(d.getTime())) return String(raw).slice(0, 16);
    try {
      const opts = dateOnly
        ? { timeZone: "Asia/Tashkent", year: "numeric", month: "2-digit", day: "2-digit" }
        : {
            timeZone: "Asia/Tashkent",
            year: "numeric",
            month: "2-digit",
            day: "2-digit",
            hour: "2-digit",
            minute: "2-digit",
          };
      return new Intl.DateTimeFormat("uz-UZ", opts).format(d);
    } catch {
      return d.toISOString().slice(0, dateOnly ? 10 : 16).replace("T", " ");
    }
  }

  function extractErrorDetail(data, fallback) {
    if (!data) return fallback;
    if (typeof data.detail === "string" && data.detail.trim()) return data.detail.trim();
    if (Array.isArray(data.detail) && data.detail.length) {
      return data.detail
        .map((x) => (x && x.msg ? String(x.msg) : String(x)))
        .slice(0, 2)
        .join(" · ");
    }
    if (typeof data.error === "string" && data.error.trim()) return data.error.trim();
    return fallback;
  }

  function readUrlAuthError() {
    try {
      const q = new URLSearchParams(window.location.search);
      const h = new URLSearchParams(window.location.hash.replace(/^#/, ""));
      const err = q.get("error_description") || h.get("error_description") || q.get("error") || h.get("error");
      if (err) {
        window.history.replaceState({}, document.title, window.location.pathname);
        return String(err);
      }
    } catch {}
    return "";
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
        if (trimmed) out.push(`<p>${trimmed}</p>`);
      }
    }
    if (inList) out.push("</ul>");

    let html = out.join("");
    html = html.replace(/@@STUDIO_BLOCK_(\d+)@@/g, (_, i) => blocks[Number(i)] || "");
    html = html.replace(/@@STUDIO_INLINE_(\d+)@@/g, (_, i) => inlines[Number(i)] || "");
    return html;
  }

  function toast(message, type = "info", customMs = 0) {
    if (!el.toastContainer) return;
    while (el.toastContainer.children.length >= 4) {
      el.toastContainer.firstChild.remove();
    }
    const node = document.createElement("div");
    node.className = `toast ${type}`;
    node.textContent = String(message || "");
    node.title = "Yopish uchun bosing";
    node.style.cursor = "pointer";
    const ms = customMs || (type === "err" ? 6500 : type === "warn" ? 5500 : 4000);
    const timer = setTimeout(() => node.remove(), ms);
    node.addEventListener("click", () => {
      clearTimeout(timer);
      node.remove();
    });
    el.toastContainer.appendChild(node);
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

  function showAuthError(msg = "") {
    if (msg) {
      el.authError.textContent = msg;
      el.authError.classList.remove("hidden");
    } else {
      el.authError.classList.add("hidden");
    }
  }

  function showAuthOverlay(errMsg = "") {
    el.authOverlay.classList.remove("hidden");
    el.authLoadingBox.classList.add("hidden");
    el.authMethodsBox.classList.remove("hidden");
    if (state.supabase) el.googleLoginBtn.disabled = false;
    showAuthError(errMsg);
  }

  function getAuthHeaders(extra = {}) {
    const headers = { ...extra };
    if (state.authMode === "supabase" && state.accessToken) {
      headers["Authorization"] = `Bearer ${state.accessToken}`;
    } else if (state.authMode === "api_key" && state.adminKey) {
      headers["X-Admin-Key"] = state.adminKey;
    }
    return headers;
  }

  async function tryRefreshSupabaseSession() {
    if (state.authMode !== "supabase" || !state.supabase) return false;
    try {
      const { data } = await state.supabase.auth.refreshSession();
      if (data?.session?.access_token) {
        state.accessToken = data.session.access_token;
        return true;
      }
    } catch {}
    return false;
  }

  async function apiFetch(url, options = {}) {
    const headers = getAuthHeaders(options.headers || {});
    if (options.body && !(options.body instanceof FormData) && !headers["Content-Type"]) {
      headers["Content-Type"] = "application/json";
    }
    const resp = await fetch(url, { ...options, headers });

    if (resp.status === 401 && !options._retried) {
      const refreshed = await tryRefreshSupabaseSession();
      if (refreshed) {
        return apiFetch(url, { ...options, _retried: true });
      }
    }

    if (resp.status === 401) {
      resetAuthState();
      showAuthOverlay("Sessiya tugagan. Iltimos, qaytadan kiring.");
      throw new Error("401 Unauthorized");
    }

    if (!resp.ok) {
      let detail = `Server xatosi (${resp.status})`;
      try {
        const data = await resp.json();
        detail = extractErrorDetail(data, detail);
      } catch {}
      const err = new Error(detail);
      err.status = resp.status;
      throw err;
    }
    return resp;
  }

  function clearWorkspaceDOM() {
    if (el.adminBtn) el.adminBtn.classList.add("hidden");
    if (el.accountBtnLabel) el.accountBtnLabel.textContent = "Kabinet";
    if (el.projectSelect) el.projectSelect.innerHTML = `<option value="">Loyiha yo‘q</option>`;
    if (el.validationBar) el.validationBar.innerHTML = "";
    if (el.briefPanel) el.briefPanel.classList.add("hidden");
    if (el.fileTree) el.fileTree.innerHTML = "";
    if (el.versionsList) el.versionsList.innerHTML = "";
    if (el.leadsList) el.leadsList.innerHTML = "";
    if (el.leadsStats) el.leadsStats.innerHTML = "";
    if (el.previewFrame) el.previewFrame.srcdoc = "";
    if (el.previewEmpty) el.previewEmpty.classList.remove("hidden");
    if (el.previewStage) el.previewStage.classList.add("hidden");
    if (el.activeFilePath) el.activeFilePath.textContent = "Fayl tanlanmagan";
    if (el.codeEditor) {
      el.codeEditor.value = "";
      el.codeEditor.disabled = true;
    }
    if (el.saveFileBtn) el.saveFileBtn.disabled = true;
    if (el.copyCodeBtn) el.copyCodeBtn.disabled = true;
    if (el.dirtyDot) el.dirtyDot.classList.add("hidden");
    if (el.pageSelect) el.pageSelect.classList.add("hidden");
  }

  function resetAuthState() {
    if (state.abortController) {
      try {
        state.abortController.abort();
      } catch {}
      state.abortController = null;
    }
    state.isStreaming = false;
    state.openProjectSeq += 1;
    state.authMode = "";
    state.accessToken = "";
    state.me = null;
    state.adminSettings = null;
    state.selectedPlanCode = "";
    state.receiptPayload = null;
    state.workspaceInitialized = false;
    state.projects = [];
    state.slug = "";
    state.project = null;
    state.files = {};
    state.drafts = {};
    state.activeFile = "";
    state.activePage = "index.html";
    state.previewHtml = "";
    state.messages = [];
    state.versions = [];
    state.leads = [];
    state.liveBrief = {};
    state.validation = { ok: false, warnings: [], html_pages: [] };
    resetTransientState();
    clearWorkspaceDOM();
  }

  // ---------------- BOOTSTRAP & AUTH ---------------- //

  async function bootstrap() {
    el.authOverlay.classList.remove("hidden");
    el.authLoadingBox.classList.remove("hidden");
    el.authMethodsBox.classList.add("hidden");

    const urlAuthErr = readUrlAuthError();

    try {
      const resp = await fetch("/api/config");
      state.config = await resp.json();
    } catch {
      el.authLoadingBox.classList.add("hidden");
      el.authMethodsBox.classList.remove("hidden");
      showAuthError("Server bilan aloqa o‘rnatilmadi. Sahifani yangilab ko‘ring.");
      return;
    }

    if (state.config.legacy_key_enabled) {
      el.legacyKeyDetails.classList.remove("hidden");
    }

    if (!state.config.auth_enabled) {
      el.authConfigWarning.textContent =
        "Supabase Auth sozlanmagan (SUPABASE_ANON_KEY yo‘q). Admin API kaliti orqali kirishingiz mumkin.";
      el.authConfigWarning.classList.remove("hidden");
      el.googleLoginBtn.disabled = true;
      el.sendOtpBtn.disabled = true;
    } else if (!window.supabase) {
      el.authConfigWarning.textContent =
        "Supabase kutubxonasi yuklanmadi. Internet aloqasini yoki reklama bloklovchini tekshirib, sahifani yangilang.";
      el.authConfigWarning.classList.remove("hidden");
      el.googleLoginBtn.disabled = true;
      el.sendOtpBtn.disabled = true;
    } else {
      state.supabase = window.supabase.createClient(
        state.config.supabase_url,
        state.config.supabase_anon_key,
        {
          auth: {
            persistSession: true,
            autoRefreshToken: true,
            detectSessionInUrl: true,
          },
        }
      );

      state.supabase.auth.onAuthStateChange((event, session) => {
        if (session?.access_token) {
          state.authMode = "supabase";
          state.accessToken = session.access_token;
          if (!state.workspaceInitialized && !state.initializingWorkspace) {
            initAuthenticatedWorkspace();
          }
        } else if (event === "SIGNED_OUT" && state.authMode === "supabase") {
          resetAuthState();
          showAuthOverlay();
        }
      });

      const { data } = await state.supabase.auth.getSession();
      if (data?.session?.access_token) {
        state.authMode = "supabase";
        state.accessToken = data.session.access_token;
        await initAuthenticatedWorkspace();
        return;
      }
    }

    if (state.adminKey && state.config.legacy_key_enabled) {
      state.authMode = "api_key";
      try {
        await apiFetch("/api/auth/verify", { method: "POST" });
        await initAuthenticatedWorkspace();
        return;
      } catch {
        safeSet(KEY_STORAGE, "");
        state.adminKey = "";
        state.authMode = "";
      }
    }

    showAuthOverlay(urlAuthErr ? `Kirishda xatolik: ${urlAuthErr}` : "");
  }

  async function initAuthenticatedWorkspace() {
    if (state.initializingWorkspace) return;
    state.initializingWorkspace = true;
    try {
      await loadMyAccount();
      el.authOverlay.classList.add("hidden");
      state.workspaceInitialized = true;
      await loadProjects(true);
    } catch (err) {
      if (err.message !== "401 Unauthorized") {
        showAuthOverlay(err.message || "Akkaunt yuklanmadi.");
      }
    } finally {
      state.initializingWorkspace = false;
    }
  }

  async function loadMyAccount() {
    const resp = await apiFetch("/api/me");
    const data = await resp.json();
    state.me = data;

    const u = data.user || {};
    const p = data.plan || {};
    const usage = data.usage || {};

    el.adminBtn.classList.toggle("hidden", !u.is_admin);
    if (u.is_admin) {
      el.accountBtnLabel.textContent = "Admin";
    } else if ((p.ai_credits || 0) > 0 && (usage.ai_remaining_today || 0) === 0) {
      el.accountBtnLabel.textContent = `${p.title} · +${p.ai_credits}`;
    } else {
      el.accountBtnLabel.textContent = `${p.title || "Free"} · ${usage.ai_remaining_today ?? 0}`;
    }
    return data;
  }

  function renderAccountModal() {
    if (!state.me) return;
    const u = state.me.user || {};
    const p = state.me.plan || {};
    const usage = state.me.usage || {};
    const payments = state.me.payments || [];

    const avatarUrl = safeHttpUrl(u.avatar_url);
    if (avatarUrl) {
      el.accAvatar.innerHTML = `<img src="${esc(avatarUrl)}" alt="avatar" referrerpolicy="no-referrer" />`;
    } else {
      el.accAvatar.textContent = String(u.full_name || u.email || "Y").slice(0, 1).toUpperCase();
    }
    el.accName.textContent = u.full_name || "Foydalanuvchi";
    el.accEmail.textContent = u.email || "-";
    el.accRoleBadge.textContent = u.is_admin ? "Admin" : "Foydalanuvchi";
    el.accRoleBadge.className = u.is_admin ? "badge badge-warn" : "badge badge-info";
    el.accOpenAdminBtn.classList.toggle("hidden", !u.is_admin);

    el.accPlanTitle.textContent = p.title || "Free";
    const metaParts = [];
    if (p.expires_at && !u.is_admin) {
      metaParts.push(
        p.expired
          ? `Muddat tugagan (${formatDate(p.expires_at, true)}) — Free limitida`
          : `Amal qiladi: ${formatDate(p.expires_at, true)} gacha`
      );
    }
    if ((p.bonus_projects || 0) > 0) metaParts.push(`+${p.bonus_projects} bonus sayt`);
    el.accPlanMeta.textContent = metaParts.join(" · ");

    const projMaxLabel = u.is_admin ? "∞" : String(p.max_projects ?? 1);
    const aiMaxLabel = u.is_admin ? "∞" : String(p.daily_ai_limit ?? 10);
    el.accUsageGrid.innerHTML = `
      <div class="stat-card">
        <div class="stat-label">Saytlaringiz</div>
        <div class="stat-val">${usage.projects_used ?? 0} / ${esc(projMaxLabel)}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">Bugungi AI so‘rovlar</div>
        <div class="stat-val">${usage.ai_used_today ?? 0} / ${esc(aiMaxLabel)}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">Muddatsiz AI kredit</div>
        <div class="stat-val" style="color:#67e8f9;">${p.ai_credits ?? 0}</div>
      </div>`;

    if (!payments.length) {
      el.accPaymentsList.innerHTML = `<div class="muted">Hali to‘lov so‘rovlari yo‘q.</div>`;
    } else {
      el.accPaymentsList.innerHTML = payments
        .map((pay) => {
          const st = String(pay.status || "pending");
          return `
            <div class="item-card">
              <div class="item-main">
                <div class="item-title">
                  <code>${esc(pay.order_code)}</code> · ${esc(fmtUzs(pay.amount_uzs))}
                  <span class="status-pill status-${esc(st)}" style="margin-left:6px;">${esc(PAY_STATUS_LABELS[st] || st)}</span>
                </div>
                <div class="item-meta">
                  Tarif: <strong>${esc(pay.item_code)}</strong> · ${esc(formatDate(pay.created_at))}
                  ${pay.admin_note ? ` · ${esc(pay.admin_note)}` : ""}
                </div>
              </div>
            </div>`;
        })
        .join("");
    }
  }

  async function openAccountModal() {
    openModal("accountModal");
    if (state.me) renderAccountModal();
    try {
      await loadMyAccount();
      renderAccountModal();
    } catch (err) {
      toast(err.message, "err");
    }
  }

  // ---------------- BILLING & PLANS ---------------- //

  async function openBillingModal() {
    openModal("billingModal");
    el.billingPlansStep.classList.remove("hidden");
    el.billingCheckoutStep.classList.add("hidden");
    el.billingSuccessStep.classList.add("hidden");
    el.billingPlansGrid.innerHTML = `<div class="muted">Tariflar yuklanmoqda...</div>`;

    try {
      const resp = await fetch("/api/plans");
      const data = await resp.json();
      state.publicPlans = Array.isArray(data.plans) ? data.plans : [];
      state.paymentInfo = data.payment || {};
      renderPlansGrid();
    } catch (err) {
      el.billingPlansGrid.innerHTML = `<div class="inline-error">Tariflar yuklanmadi: ${esc(err.message)}</div>`;
    }
  }

  function renderPlansGrid() {
    const curCode = state.me?.plan?.code || "free";
    el.billingPlansGrid.innerHTML = "";
    state.publicPlans.forEach((plan) => {
      const price = Number(plan.price_uzs || 0);
      const isPack = plan.type === "pack";
      const isCurrent = !isPack && plan.code === curCode;
      const featured = plan.code === "start" || plan.code === "pack_1";

      const feats = [];
      if (isPack) {
        if (plan.bonus_projects) feats.push(`+${plan.bonus_projects} ta sayt (doimiy)`);
        if (plan.ai_credits) feats.push(`+${plan.ai_credits} ta muddatsiz AI kredit`);
      } else {
        feats.push(`${plan.max_projects} tagacha sayt`);
        feats.push(`Kuniga ${plan.daily_ai_limit} ta AI so‘rov`);
        if (plan.duration_days) feats.push(`Muddati: ${plan.duration_days} kun`);
      }
      if (plan.description) feats.push(plan.description);

      const card = document.createElement("div");
      card.className = `plan-card ${featured ? "featured" : ""}`;
      card.innerHTML = `
        <div class="plan-card-title">${esc(plan.title || plan.code)}</div>
        <div>
          <div class="plan-card-price">${price === 0 ? "Bepul" : esc(fmtUzs(price))}</div>
          <div class="plan-card-sub">${isPack ? "Bir martalik to‘lov" : price === 0 ? "Sinov tarifi" : "Oylik obuna"}</div>
        </div>
        <ul class="plan-card-features">
          ${feats.map((f) => `<li>${esc(f)}</li>`).join("")}
        </ul>
      `;

      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = price === 0 ? "btn btn-secondary btn-sm btn-block" : "btn btn-primary btn-sm btn-block";
      if (price === 0) {
        btn.textContent = isCurrent ? "Joriy tarif" : "Bepul tarif";
        btn.disabled = true;
      } else {
        btn.textContent = isCurrent ? "Muddatni uzaytirish" : isPack ? "Paketni olish" : "Tanlash";
        btn.addEventListener("click", () => startCheckout(plan));
      }
      card.appendChild(btn);
      el.billingPlansGrid.appendChild(card);
    });
  }

  function startCheckout(plan) {
    state.selectedPlanCode = plan.code;
    state.receiptPayload = null;
    el.billReceiptInput.value = "";
    el.billReceiptPreview.classList.add("hidden");
    el.billReceiptPreview.innerHTML = "";
    el.billNoteInput.value = "";

    el.billPlanTitle.textContent = plan.title || plan.code;
    el.billPlanDesc.textContent = plan.description || "";
    el.billPlanPrice.textContent = fmtUzs(plan.price_uzs);

    const pInfo = state.paymentInfo || {};
    const cardReady = !!(pInfo.configured && pInfo.card_number);
    if (cardReady) {
      el.billCardBox.classList.remove("hidden");
      el.billCardMissing.classList.add("hidden");
      el.billBankName.textContent = pInfo.bank_name || "Uzcard / Humo";
      el.billCardNumber.textContent = pInfo.card_number;
      el.billCardHolder.textContent = pInfo.card_holder ? `Karta egasi: ${pInfo.card_holder}` : "";
      el.billSubmitBtn.disabled = false;
    } else {
      el.billCardBox.classList.add("hidden");
      el.billCardMissing.classList.remove("hidden");
      el.billSubmitBtn.disabled = true;
    }

    el.billingPlansStep.classList.add("hidden");
    el.billingCheckoutStep.classList.remove("hidden");
    el.billingSuccessStep.classList.add("hidden");
  }

  // ---------------- ADMIN PANEL ---------------- //

  function openAdminModal() {
    if (!state.me?.user?.is_admin) return;
    openModal("adminModal");
    switchAdminTab(state.activeAdminTab || "overview");
  }

  function switchAdminTab(tab) {
    state.activeAdminTab = tab;
    document.querySelectorAll(".admin-tab").forEach((b) => {
      b.classList.toggle("active", b.dataset.atab === tab);
    });
    document.querySelectorAll(".admin-panel").forEach((p) => {
      p.classList.toggle("active", p.id === `atab-${tab}`);
    });

    if (tab === "overview") loadAdminOverview();
    else if (tab === "payments") loadAdminPayments();
    else if (tab === "users") loadAdminUsers();
    else if (tab === "projects") loadAdminProjects();
    else if (tab === "settings") loadAdminSettings();
  }

  async function loadAdminOverview() {
    try {
      const resp = await apiFetch("/api/admin/overview");
      const d = await resp.json();
      let html = `
        <div class="stat-card"><div class="stat-label">Foydalanuvchilar</div><div class="stat-val">${d.users_count ?? 0}</div></div>
        <div class="stat-card"><div class="stat-label">Saytlar (loyihalar)</div><div class="stat-val">${d.projects_count ?? 0}</div></div>
        <div class="stat-card"><div class="stat-label">Arizalar</div><div class="stat-val">${d.leads_count ?? 0}</div></div>
        <div class="stat-card"><div class="stat-label">Bugungi AI so‘rovlar</div><div class="stat-val" style="color:#67e8f9;">${d.ai_today ?? 0}</div></div>
        <div class="stat-card"><div class="stat-label">Kutilayotgan to‘lovlar</div><div class="stat-val" style="color:#fcd34d;">${d.pending_payments ?? 0}</div></div>
        <div class="stat-card"><div class="stat-label">Jami tushum</div><div class="stat-val" style="color:#6ee7b7;font-size:1.05rem;">${esc(fmtUzs(d.total_revenue_uzs ?? 0))}</div></div>`;

      const sys = d.system || null;
      if (sys) {
        const pill = (ok, label) =>
          `<span class="badge ${ok ? "badge-ok" : "badge-warn"}">${ok ? "✓" : "!"} ${esc(label)}</span>`;
        html += `
          <div class="stat-card" style="grid-column:1 / -1;display:flex;flex-wrap:wrap;gap:6px;align-items:center;">
            <span class="stat-label" style="margin-right:4px;">Tizim:</span>
            <span class="badge badge-info">Model: ${esc(sys.model || "-")}</span>
            ${pill(sys.supabase_configured, "Supabase")}
            ${pill(sys.supabase_anon_configured, "Auth Anon")}
            ${pill(sys.gemini_configured, "Gemini")}
            ${pill(sys.telegram_configured, "Telegram")}
            ${pill(sys.public_base_url_env_set, "PUBLIC_BASE_URL")}
            ${pill(sys.tg_webhook_secret_env_set, "Webhook Secret")}
            ${pill(sys.sites_sandbox_csp, "Sandbox CSP")}
            ${sys.admin_api_key_enabled ? '<span class="badge badge-warn">! ADMIN_API_KEY faol</span>' : ""}
          </div>`;
      }
      el.adminOverviewStats.innerHTML = html;
    } catch (err) {
      toast(err.message, "err");
    }
  }

  async function loadAdminPayments() {
    const st = el.admPayStatusSelect.value;
    const qs = st ? `?status=${encodeURIComponent(st)}` : "";
    try {
      const resp = await apiFetch(`/api/admin/payments${qs}`);
      const data = await resp.json();
      const rows = data.payments || [];
      if (!rows.length) {
        el.admPaymentsList.innerHTML = `<div class="muted">Bu filtr bo‘yicha to‘lovlar yo‘q.</div>`;
        return;
      }
      el.admPaymentsList.innerHTML = "";
      rows.forEach((pay) => {
        const card = document.createElement("div");
        card.className = "item-card";
        const pStatus = String(pay.status || "pending");
        card.innerHTML = `
          <div class="item-main">
            <div class="item-title">
              <code>${esc(pay.order_code)}</code> · ${esc(pay.item_title || pay.item_code)} · <span style="color:#6ee7b7;">${esc(fmtUzs(pay.amount_uzs))}</span>
              <span class="status-pill status-${esc(pStatus)}" style="margin-left:6px;">${esc(PAY_STATUS_LABELS[pStatus] || pStatus)}</span>
            </div>
            <div class="item-meta">
              ${esc(pay.user_email)} · ${esc(formatDate(pay.created_at))}
              ${pay.admin_note ? ` · ${esc(pay.admin_note)}` : ""}
            </div>
            ${pay.receipt_note ? `<div class="item-note">${esc(pay.receipt_note)}</div>` : ""}
          </div>`;

        const actions = document.createElement("div");
        actions.className = "item-actions wrap-gap";

        if (pay.has_receipt) {
          const rcBtn = document.createElement("button");
          rcBtn.type = "button";
          rcBtn.className = "btn btn-secondary btn-xs";
          rcBtn.textContent = "🧾 Chek";
          rcBtn.addEventListener("click", () => viewReceipt(pay.id));
          actions.appendChild(rcBtn);
        }

        if (pStatus === "pending") {
          const okBtn = document.createElement("button");
          okBtn.type = "button";
          okBtn.className = "btn btn-primary btn-xs";
          okBtn.textContent = "✓ Tasdiqlash";
          okBtn.addEventListener("click", async () => {
            okBtn.disabled = true;
            try {
              await apiFetch(`/api/admin/payments/${encodeURIComponent(pay.id)}/approve`, {
                method: "POST",
                body: JSON.stringify({ admin_note: "Admin paneldan tasdiqlandi" }),
              });
              toast("To‘lov tasdiqlandi!", "ok");
              loadAdminPayments();
              loadAdminOverview();
            } catch (err) {
              toast(err.message, "err");
              if (err.status === 409) loadAdminPayments();
              else okBtn.disabled = false;
            }
          });

          const noBtn = document.createElement("button");
          noBtn.type = "button";
          noBtn.className = "btn btn-danger btn-xs";
          noBtn.textContent = "✕ Rad";
          noBtn.addEventListener("click", async () => {
            noBtn.disabled = true;
            try {
              await apiFetch(`/api/admin/payments/${encodeURIComponent(pay.id)}/reject`, {
                method: "POST",
                body: JSON.stringify({ admin_note: "Admin paneldan rad etildi" }),
              });
              toast("To‘lov rad etildi.", "info");
              loadAdminPayments();
              loadAdminOverview();
            } catch (err) {
              toast(err.message, "err");
              if (err.status === 409) loadAdminPayments();
              else noBtn.disabled = false;
            }
          });

          actions.appendChild(okBtn);
          actions.appendChild(noBtn);
        }
        card.appendChild(actions);
        el.admPaymentsList.appendChild(card);
      });
    } catch (err) {
      toast(err.message, "err");
    }
  }

  async function viewReceipt(paymentId) {
    openModal("receiptModal");
    el.receiptImg.src = "";
    el.receiptImg.classList.add("hidden");
    el.receiptEmpty.textContent = "Chek rasmi yuklanmagan.";
    el.receiptEmpty.classList.add("hidden");
    try {
      const resp = await apiFetch(`/api/admin/payments/${encodeURIComponent(paymentId)}/receipt`);
      const data = await resp.json();
      const src = String(data.receipt_url || "").trim();
      const isSafeData = /^data:image\/(jpeg|jpg|png|webp);base64,/i.test(src);
      const isSafeHttps = /^https:\/\//i.test(src);
      if (isSafeData || isSafeHttps) {
        el.receiptImg.src = src;
        el.receiptImg.classList.remove("hidden");
      } else {
        el.receiptEmpty.classList.remove("hidden");
      }
    } catch (err) {
      el.receiptEmpty.textContent = err.message;
      el.receiptEmpty.classList.remove("hidden");
    }
  }

  function getSubscriptionPlanCodes() {
    const codes = new Set(["free", "start", "pro"]);
    const settingsPlans = state.adminSettings?.plans || {};
    Object.entries(settingsPlans).forEach(([k, v]) => {
      if (v && v.type !== "pack") codes.add(k);
    });
    return Array.from(codes);
  }

  async function loadAdminUsers() {
    try {
      const resp = await apiFetch("/api/admin/users");
      const data = await resp.json();
      const users = data.users || [];
      if (!users.length) {
        el.admUsersList.innerHTML = `<div class="muted">Foydalanuvchilar topilmadi.</div>`;
        return;
      }
      const myId = state.me?.user?.id || "";
      const subPlans = getSubscriptionPlanCodes();
      el.admUsersList.innerHTML = "";
      users.forEach((u) => {
        const isSelf = !!(myId && String(u.id) === String(myId));
        const expDate = u.plan_expires_at ? String(u.plan_expires_at).slice(0, 10) : "";
        const card = document.createElement("div");
        card.className = "item-card";
        card.style.flexDirection = "column";
        card.innerHTML = `
          <div style="width:100%;display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;">
            <div>
              <strong>${esc(u.full_name || "Foydalanuvchi")}</strong>${isSelf ? ' <span class="badge badge-info">Siz</span>' : ""}
              <span class="muted"> · ${esc(u.email || "-")}</span>
            </div>
            <div class="muted">
              Sayt: <strong>${u.projects_used ?? 0}</strong> · Bugun AI: <strong>${u.ai_used_today ?? 0}</strong>
              ${u.is_blocked ? ' · <span class="status-pill status-rejected">Bloklangan</span>' : ""}
            </div>
          </div>`;

        const ctrls = document.createElement("div");
        ctrls.className = "admin-row-controls";

        const roleSel = document.createElement("select");
        roleSel.className = "select";
        roleSel.innerHTML = `<option value="user">user</option><option value="admin">admin</option>`;
        roleSel.value = u.role || "user";
        if (isSelf) {
          roleSel.disabled = true;
          roleSel.title = "O‘zingizning admin huquqingizni olib tashlab bo‘lmaydi";
        }

        const planSel = document.createElement("select");
        planSel.className = "select";
        planSel.innerHTML = subPlans
          .map((k) => `<option value="${esc(k)}">${esc(k.toUpperCase())}</option>`)
          .join("");
        planSel.value = subPlans.includes(u.plan) ? u.plan : "free";

        const expInput = document.createElement("input");
        expInput.type = "date";
        expInput.className = "input";
        expInput.title = "Obuna tugash sanasi";
        expInput.value = expDate;

        const bonusInput = document.createElement("input");
        bonusInput.type = "number";
        bonusInput.min = "0";
        bonusInput.className = "input";
        bonusInput.style.width = "82px";
        bonusInput.title = "Bonus saytlar soni";
        bonusInput.placeholder = "+sayt";
        bonusInput.value = String(u.bonus_projects ?? 0);

        const credInput = document.createElement("input");
        credInput.type = "number";
        credInput.min = "0";
        credInput.className = "input";
        credInput.style.width = "88px";
        credInput.title = "Muddatsiz AI kreditlar";
        credInput.placeholder = "AI kredit";
        credInput.value = String(u.ai_credits ?? 0);

        const blkLabel = document.createElement("label");
        blkLabel.className = "checkbox-inline";
        const blkChk = document.createElement("input");
        blkChk.type = "checkbox";
        blkChk.checked = !!u.is_blocked;
        if (isSelf) {
          blkChk.disabled = true;
          blkLabel.title = "O‘zingizni bloklab bo‘lmaydi";
        }
        blkLabel.appendChild(blkChk);
        blkLabel.append(" Blok");

        const saveBtn = document.createElement("button");
        saveBtn.type = "button";
        saveBtn.className = "btn btn-primary btn-xs";
        saveBtn.textContent = "Saqlash";
        saveBtn.addEventListener("click", async () => {
          saveBtn.disabled = true;
          try {
            const isoExp = expInput.value ? `${expInput.value}T23:59:59+05:00` : "";
            const body = {
              plan: planSel.value,
              plan_expires_at: isoExp,
              bonus_projects: Math.max(0, Math.floor(Number(bonusInput.value || 0))),
              ai_credits: Math.max(0, Math.floor(Number(credInput.value || 0))),
            };
            if (!isSelf) {
              body.role = roleSel.value;
              body.is_blocked = blkChk.checked;
            }
            await apiFetch(`/api/admin/users/${encodeURIComponent(u.id)}`, {
              method: "PATCH",
              body: JSON.stringify(body),
            });
            toast("Foydalanuvchi yangilandi.", "ok");
            loadAdminUsers();
          } catch (err) {
            toast(err.message, "err");
          } finally {
            saveBtn.disabled = false;
          }
        });

        ctrls.append(roleSel, planSel, expInput, bonusInput, credInput, blkLabel, saveBtn);
        card.appendChild(ctrls);
        el.admUsersList.appendChild(card);
      });
    } catch (err) {
      toast(err.message, "err");
    }
  }

  async function loadAdminProjects() {
    try {
      const resp = await apiFetch("/api/admin/projects");
      const data = await resp.json();
      const rows = data.projects || [];
      if (!rows.length) {
        el.admProjectsList.innerHTML = `<div class="muted">Loyihalar yo‘q.</div>`;
        return;
      }
      el.admProjectsList.innerHTML = "";
      rows.forEach((p) => {
        const siteUrl = safeHttpUrl(p.site_url);
        const card = document.createElement("div");
        card.className = "item-card";
        card.style.flexDirection = "column";
        card.innerHTML = `
          <div style="width:100%;display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;align-items:center;">
            <div>
              <strong>${esc(p.name)}</strong> <code>${esc(p.slug)}</code>
              ${p.is_active ? '<span class="status-pill status-paid" style="margin-left:6px;">Faol</span>' : '<span class="status-pill status-rejected" style="margin-left:6px;">To‘xtatilgan</span>'}
              <div class="item-meta">Egasi: ${esc(p.owner_email || "—")} · ${esc(formatDate(p.updated_at || p.created_at))}</div>
            </div>
            <div class="row-gap">
              ${siteUrl ? `<a class="btn btn-secondary btn-xs" href="${esc(siteUrl)}" target="_blank" rel="noopener">↗ Sayt</a>` : ""}
            </div>
          </div>`;

        const ctrls = document.createElement("div");
        ctrls.className = "admin-row-controls";

        const openBtn = document.createElement("button");
        openBtn.type = "button";
        openBtn.className = "btn btn-secondary btn-xs";
        openBtn.textContent = "Studiyada ochish";
        openBtn.addEventListener("click", async () => {
          closeModal("adminModal");
          await openProject(p.slug);
        });

        const actLabel = document.createElement("label");
        actLabel.className = "checkbox-inline";
        const actChk = document.createElement("input");
        actChk.type = "checkbox";
        actChk.checked = !!p.is_active;
        actLabel.appendChild(actChk);
        actLabel.append(" Faol");

        const reasonInp = document.createElement("input");
        reasonInp.type = "text";
        reasonInp.className = "input";
        reasonInp.style.minWidth = "180px";
        reasonInp.placeholder = "To‘xtatish sababi (ixtiyoriy)";
        reasonInp.value = p.disabled_reason || "";

        const saveBtn = document.createElement("button");
        saveBtn.type = "button";
        saveBtn.className = "btn btn-primary btn-xs";
        saveBtn.textContent = "Saqlash";
        saveBtn.addEventListener("click", async () => {
          saveBtn.disabled = true;
          try {
            await apiFetch(`/api/admin/projects/${encodeURIComponent(p.slug)}`, {
              method: "PATCH",
              body: JSON.stringify({ is_active: actChk.checked, disabled_reason: reasonInp.value.trim() }),
            });
            toast("Loyiha holati yangilandi.", "ok");
            loadAdminProjects();
          } catch (err) {
            toast(err.message, "err");
          } finally {
            saveBtn.disabled = false;
          }
        });

        ctrls.append(openBtn, actLabel, reasonInp, saveBtn);
        card.appendChild(ctrls);
        el.admProjectsList.appendChild(card);
      });
    } catch (err) {
      toast(err.message, "err");
    }
  }

  async function loadAdminSettings() {
    try {
      const resp = await apiFetch("/api/admin/settings");
      const data = await resp.json();
      const s = data.settings || {};
      state.adminSettings = s;

      el.admSetBrand.value = s.brand_name || "Yasa AI";
      el.admSetBank.value = s.bank_name || "";
      el.admSetCard.value = s.card_number || "";
      el.admSetHolder.value = s.card_holder || "";
      el.admSetTgChat.value = s.admin_telegram_chat_id || "";
      el.admSetSupportTg.value = s.support_telegram || "";
      el.admSetSupportEmail.value = s.support_email || "";

      const plans = s.plans || {};
      el.admPlansEditor.innerHTML = "";
      Object.entries(plans).forEach(([code, cfg]) => {
        const card = document.createElement("div");
        card.className = "plan-edit-card";
        card.dataset.planCode = code;
        card.innerHTML = `
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <strong><code>${esc(code)}</code></strong>
            <label class="checkbox-inline">
              <input type="checkbox" data-field="active" ${cfg.active !== false ? "checked" : ""} />
              <span>Faol</span>
            </label>
          </div>
          <label class="tiny-label"><span>Nomi</span><input class="input" data-field="title" value="${esc(cfg.title || "")}" /></label>
          <div class="plan-edit-grid">
            <label class="tiny-label"><span>Narx (so‘m)</span><input class="input" type="number" min="0" data-field="price_uzs" value="${esc(cfg.price_uzs ?? 0)}" /></label>
            <label class="tiny-label"><span>Muddat (kun)</span><input class="input" type="number" min="0" data-field="duration_days" value="${esc(cfg.duration_days ?? 0)}" /></label>
            <label class="tiny-label"><span>Max sayt</span><input class="input" type="number" min="0" data-field="max_projects" value="${esc(cfg.max_projects ?? 0)}" /></label>
            <label class="tiny-label"><span>Kunlik AI</span><input class="input" type="number" min="0" data-field="daily_ai_limit" value="${esc(cfg.daily_ai_limit ?? 0)}" /></label>
            <label class="tiny-label"><span>Bonus sayt</span><input class="input" type="number" min="0" data-field="bonus_projects" value="${esc(cfg.bonus_projects ?? 0)}" /></label>
            <label class="tiny-label"><span>AI kredit</span><input class="input" type="number" min="0" data-field="ai_credits" value="${esc(cfg.ai_credits ?? 0)}" /></label>
          </div>
          <label class="tiny-label"><span>Tavsif</span><input class="input" data-field="description" value="${esc(cfg.description || "")}" /></label>
        `;
        el.admPlansEditor.appendChild(card);
      });
    } catch (err) {
      toast(err.message, "err");
    }
  }

  // ---------------- PROJECTS ---------------- //

  async function loadProjects(autoOpen = false) {
    const resp = await apiFetch("/api/projects");
    const data = await resp.json();
    state.projects = Array.isArray(data.projects) ? data.projects : [];
    renderProjectSelect();

    if (autoOpen) {
      const savedSlug = safeGet(LAST_SLUG_STORAGE, "");
      const found = state.projects.find((p) => p.slug === savedSlug);
      if (found) await openProject(found.slug);
      else if (state.projects.length > 0) await openProject(state.projects[0].slug);
      else {
        updateHeaderControls();
        renderLiveBrief();
        renderValidationBar();
        renderPageSelect();
        renderFileTree();
        renderEditor();
        renderMessages();
        renderPreview();
        renderVersions();
      }
    }
  }

  function renderProjectSelect() {
    if (!state.projects.length) {
      el.projectSelect.innerHTML = `<option value="">Loyiha yo‘q</option>`;
      return;
    }
    el.projectSelect.innerHTML = state.projects
      .map((p) => {
        const pausedTag = p.is_active === false ? " [To‘xtatilgan]" : "";
        return `<option value="${esc(p.slug)}" ${p.slug === state.slug ? "selected" : ""}>${esc(p.name)} (${esc(p.slug)})${pausedTag}</option>`;
      })
      .join("");
  }

  async function openProject(slug) {
    if (!slug) return;
    if (state.abortController) {
      state.abortController.abort();
      state.abortController = null;
    }
    const reqSeq = ++state.openProjectSeq;
    state.slug = slug;
    safeSet(LAST_SLUG_STORAGE, slug);
    resetTransientState();

    try {
      const resp = await apiFetch(`/api/projects/${encodeURIComponent(slug)}`);
      const data = await resp.json();
      if (reqSeq !== state.openProjectSeq) return; // Tez almashtirilgan eski so‘rov

      state.project = data.project;
      if (state.project && !state.projects.some((p) => p.slug === state.project.slug)) {
        state.projects.unshift(state.project);
      }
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

      if (state.activeTab === "leads") await loadLeads();
      if (state.project.migrated_from_legacy) {
        toast("Eski saytingiz avtomatik ravishda index.html sifatida ochildi.", "info");
      }
    } catch (err) {
      if (reqSeq !== state.openProjectSeq) return;
      if (err.message !== "401 Unauthorized") toast(`Loyihani ochishda xato: ${err.message}`, "err");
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
    const liveUrl = hasProj ? safeHttpUrl(state.project.site_url) : "";
    el.projectSettingsBtn.disabled = !hasProj;
    el.exportZipBtn.disabled = !hasFiles;
    if (hasProj && hasFiles && liveUrl) {
      el.openLiveBtn.href = liveUrl;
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

  function renderValidationBar() {
    const v = state.validation || {};
    const fileCount = Object.keys(state.files).length;
    if (!state.project || fileCount === 0) {
      el.validationBar.innerHTML = "";
      return;
    }
    const badges = [`<span class="badge badge-info">${fileCount} ta fayl</span>`];
    if (v.has_form) {
      badges.push(
        v.has_lead_api
          ? `<span class="badge badge-ok">✓ Ariza API ulangan</span>`
          : `<span class="badge badge-warn">! Forma API tekshiring</span>`
      );
    }
    if (Array.isArray(v.warnings) && v.warnings.length) {
      badges.push(`<span class="badge badge-warn" title="${esc(v.warnings.join(" | "))}">⚠ ${v.warnings.length} ogohlantirish</span>`);
    } else if (v.has_index) {
      badges.push(`<span class="badge badge-ok">✓ Sifat OK</span>`);
    }
    el.validationBar.innerHTML = badges.join("");
  }

  // ---------------- CHAT ---------------- //

  function renderMessages() {
    if (!state.project) {
      el.chatMessages.innerHTML = `
        <div class="empty-chat">
          <div class="empty-orb">✦</div>
          <h3>Yasa AI</h3>
          <p>Yuqoridan <strong>+ Yangi</strong> tugmasini bosib birinchi saytingizni yarating.</p>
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
    bubble.innerHTML = renderMarkdown(msg.content);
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

  function addImageFiles(fileList) {
    const arr = Array.from(fileList || []);
    for (const file of arr) {
      const mime = String(file.type || "").toLowerCase();
      if (!ALLOWED_CHAT_IMAGE_MIMES.includes(mime)) {
        toast("Faqat JPG, PNG, WEBP yoki GIF rasm biriktirish mumkin.", "warn");
        continue;
      }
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
          mime_type: mime === "image/jpg" ? "image/jpeg" : mime,
          data_b64: String(reader.result || ""),
          name: file.name || "image.png",
        });
        renderImageBar();
      };
      reader.readAsDataURL(file);
    }
  }

  function renderImageBar() {
    if (!el.imagePreviewBar) return;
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

  async function fetchChatWithRefresh(url, bodyObj, signal, retried = false) {
    const resp = await fetch(url, {
      method: "POST",
      headers: getAuthHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify(bodyObj),
      signal,
    });
    if (resp.status === 401 && !retried) {
      const refreshed = await tryRefreshSupabaseSession();
      if (refreshed) {
        return fetchChatWithRefresh(url, bodyObj, signal, true);
      }
    }
    return resp;
  }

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
    const rawImages = [...state.pendingImages];
    const imagesToSend = rawImages.map((i) => ({
      mime_type: i.mime_type,
      data_b64: i.data_b64,
    }));

    if (!msgText && !imagesToSend.length && !forceBuild && !runtimeError) return;

    const displayText =
      msgText ||
      (runtimeError ? `⚡ Avto-tuzatish: ${runtimeError.message}` : "") ||
      (forceBuild ? "Tayyor, barcha fayllarni hozir yaratib ber." : "Shu rasm asosida sayt yarat.");

    const selectedEl = state.selectedElement;
    const prevQuickOpts = [...state.quickOptions];
    el.chatInput.value = "";
    state.pendingImages = [];
    state.quickOptions = [];
    state.selectedElement = null;
    renderImageBar();
    renderQuickOptions();
    renderSelectedElement();

    const userMsgObj = { role: "user", content: displayText, changed_files: [] };
    state.messages.push(userMsgObj);
    const userNode = appendMessageNode(userMsgObj);

    const liveWrap = document.createElement("div");
    liveWrap.className = "msg msg-assistant";
    const statusLine = document.createElement("div");
    statusLine.className = "stream-status";
    statusLine.textContent = "Yasa AI tayyorlanmoqda...";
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

    const restoreDraft = () => {
      if (!el.chatInput.value && msgText) el.chatInput.value = msgText;
      if (!state.pendingImages.length && rawImages.length) {
        state.pendingImages = rawImages;
        renderImageBar();
      }
      if (!state.selectedElement && selectedEl) {
        state.selectedElement = selectedEl;
        renderSelectedElement();
      }
      if (!state.quickOptions.length && prevQuickOpts.length) {
        state.quickOptions = prevQuickOpts;
      }
    };

    const opChips = new Map();
    let proseAcc = "";
    let gotTerminalEvent = false;
    let streamStarted = false;

    state.isStreaming = true;
    state.abortController = new AbortController();
    el.sendBtn.textContent = "■ To‘xtatish";
    el.sendBtn.classList.remove("btn-primary");
    el.sendBtn.classList.add("btn-danger");

    try {
      const resp = await fetchChatWithRefresh(
        `/api/projects/${encodeURIComponent(state.slug)}/chat`,
        {
          message: msgText,
          images: imagesToSend,
          selected_element: selectedEl,
          runtime_error: runtimeError,
          active_page: state.activePage,
          force_build: forceBuild,
        },
        state.abortController.signal
      );

      if (resp.status === 401) {
        resetAuthState();
        showAuthOverlay("Sessiya tugagan. Qaytadan kiring.");
        throw new Error("401 Unauthorized");
      }
      if (!resp.ok) {
        let errTxt = `Server xatosi (${resp.status})`;
        try {
          const j = await resp.json();
          errTxt = extractErrorDetail(j, errTxt);
        } catch {}
        userNode.remove();
        liveWrap.remove();
        state.messages.pop();
        restoreDraft();

        if (resp.status === 429) {
          toast(errTxt, "warn");
          if (/limit/i.test(errTxt)) openBillingModal();
        } else {
          toast(errTxt, "err");
        }
        return;
      }

      if (!resp.body) {
        throw new Error("Serverdan oqim (stream) kelmadi.");
      }

      streamStarted = true;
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
          gotTerminalEvent = true;
          toast(payload.message || "AI xatosi", "err");
          statusLine.textContent = payload.message || "Xatolik yuz berdi";
          liveBubble.innerHTML = renderMarkdown(proseAcc || `**Xatolik:** ${payload.message || "Noma’lum xato"}`);
        } else if (eventName === "done") {
          gotTerminalEvent = true;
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
          if (!state.files[state.activePage]) state.activePage = pickDefaultPage(state.files);
          if (!state.files[state.activeFile]) state.activeFile = pickDefaultFile(state.files);
          if (payload.preview_html !== undefined) state.previewHtml = payload.preview_html;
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
          loadMyAccount().catch(() => {});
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

      if (!gotTerminalEvent) {
        statusLine.textContent = "Aloqa uzildi.";
        liveBubble.innerHTML = renderMarkdown(
          proseAcc || "*Server bilan aloqa uzildi. Javob to‘liq kelmadi — qayta urinib ko‘ring.*"
        );
        toast("Aloqa uzildi. Qayta urinib ko‘ring.", "warn");
      }
    } catch (err) {
      if (err.name === "AbortError") {
        statusLine.textContent = "To‘xtatildi.";
        liveBubble.innerHTML = renderMarkdown(proseAcc || "*Generatsiya to‘xtatildi.*");
      } else if (err.message !== "401 Unauthorized") {
        if (!streamStarted) {
          userNode.remove();
          liveWrap.remove();
          state.messages.pop();
          restoreDraft();
        } else {
          statusLine.textContent = "Xatolik.";
          liveBubble.innerHTML = renderMarkdown(`**Xatolik:** ${err.message}`);
        }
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
    if (!el.pageSelect) return;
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
    if (!el.selectModeBtn) return;
    el.selectModeBtn.classList.toggle("active-toggle", state.selectMode);
    el.selectModeBtn.textContent = state.selectMode ? "⌖ Tanlanmoqda..." : "⌖ Tanlash";
    try {
      el.previewFrame?.contentWindow?.postMessage({ type: "set_select_mode", enabled: state.selectMode }, "*");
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
    if (utf8Bytes(content) > MAX_FILE_BYTES) {
      toast("Fayl hajmi 500 KB dan oshmasligi kerak.", "warn");
      return;
    }
    el.saveFileBtn.disabled = true;
    try {
      const resp = await apiFetch(`/api/projects/${encodeURIComponent(state.slug)}/files`, {
        method: "PUT",
        body: JSON.stringify({ file_path: p, content, create_snapshot: !!el.saveSnapshotCheck.checked }),
      });
      const data = await resp.json();
      state.files[p] = content;
      if (state.drafts[p] === content) {
        delete state.drafts[p];
      }
      state.versions = data.versions || state.versions;
      state.validation = data.validation || state.validation;
      if (state.activePage === "index.html" && Object.keys(state.drafts).length === 0) {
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
        const ok = await confirmDialog("Versiyani qaytarish", `Loyiha «${v.label}» holatiga qaytarilsinmi?`, "Qaytarish");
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

  function escapeCsvCell(v) {
    let s = String(v ?? "");
    // Excel/Sheets formula injection himoyasi
    if (/^[=+\-@\t\r]/.test(s)) s = "'" + s;
    return `"${s.replace(/"/g, '""')}"`;
  }

  function exportLeadsCsv() {
    const rows = getFilteredLeads();
    if (!rows.length) return toast("Eksport qilish uchun ariza yo‘q.", "warn");
    const lines = [["ID", "Loyiha", "Ism", "Telefon", "Izoh", "Holat", "Sana"].map(escapeCsvCell).join(",")];
    rows.forEach((l) => {
      lines.push(
        [l.id, l.project_slug, l.customer_name, l.phone, l.note, l.status, formatDate(l.created_at)]
          .map(escapeCsvCell)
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

  function switchTab(tab) {
    state.activeTab = tab;
    document.querySelectorAll(".studio-tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${tab}`));
    el.previewTools.classList.toggle("hidden", tab !== "preview");
    if (tab === "preview" && Object.keys(state.drafts).length > 0) refreshPreview();
    else if (tab === "leads") loadLeads();
  }

  async function logout() {
    try {
      if (state.supabase) await state.supabase.auth.signOut();
    } catch {}
    safeSet(KEY_STORAGE, "");
    state.adminKey = "";
    resetAuthState();
    closeModal("accountModal");
    closeModal("adminModal");
    closeModal("billingModal");
    el.emailOtpForm.classList.remove("hidden");
    el.otpCodeStep.classList.add("hidden");
    showAuthOverlay();
  }

  // ---------------- EVENTS ---------------- //

  function bindEvents() {
    window.addEventListener("beforeunload", (e) => {
      if (state.isStreaming || Object.keys(state.drafts).length > 0) {
        e.preventDefault();
        e.returnValue = "";
      }
    });

    // Google OAuth
    el.googleLoginBtn.addEventListener("click", async () => {
      if (!state.supabase) return;
      showAuthError("");
      el.googleLoginBtn.disabled = true;
      try {
        const { error } = await state.supabase.auth.signInWithOAuth({
          provider: "google",
          options: { redirectTo: window.location.origin },
        });
        if (error) throw error;
      } catch (err) {
        showAuthError(err.message || "Google orqali kirishda xatolik.");
        el.googleLoginBtn.disabled = false;
      }
    });

    // Email OTP send
    el.emailOtpForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!state.supabase) return;
      const email = el.otpEmailInput.value.trim().toLowerCase();
      if (!email) return;
      showAuthError("");
      el.sendOtpBtn.disabled = true;
      try {
        const { error } = await state.supabase.auth.signInWithOtp({
          email,
          options: { shouldCreateUser: true, emailRedirectTo: window.location.origin },
        });
        if (error) throw error;
        state.pendingOtpEmail = email;
        el.otpTargetEmail.textContent = email;
        el.emailOtpForm.classList.add("hidden");
        el.otpCodeStep.classList.remove("hidden");
        el.otpCodeInput.value = "";
        setTimeout(() => el.otpCodeInput.focus(), 80);
      } catch (err) {
        showAuthError(err.message || "Kod yuborib bo‘lmadi.");
      } finally {
        el.sendOtpBtn.disabled = false;
      }
    });

    // Email OTP verify
    el.otpCodeStep.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!state.supabase) return;
      const token = el.otpCodeInput.value.replace(/\s+/g, "");
      if (!token || !state.pendingOtpEmail) return;
      showAuthError("");
      el.verifyOtpBtn.disabled = true;
      try {
        const { data, error } = await state.supabase.auth.verifyOtp({
          email: state.pendingOtpEmail,
          token,
          type: "email",
        });
        if (error) throw error;
        if (data?.session?.access_token) {
          state.authMode = "supabase";
          state.accessToken = data.session.access_token;
          await initAuthenticatedWorkspace();
        }
      } catch (err) {
        showAuthError(err.message || "Kod noto‘g‘ri yoki muddati o‘tgan.");
      } finally {
        el.verifyOtpBtn.disabled = false;
      }
    });

    el.resendOtpBtn.addEventListener("click", async () => {
      if (!state.supabase || !state.pendingOtpEmail) return;
      showAuthError("");
      try {
        const { error } = await state.supabase.auth.signInWithOtp({
          email: state.pendingOtpEmail,
          options: { shouldCreateUser: true, emailRedirectTo: window.location.origin },
        });
        if (error) throw error;
        toast("Yangi kod yuborildi!", "ok");
      } catch (err) {
        showAuthError(err.message || "Qayta yuborib bo‘lmadi.");
      }
    });

    el.changeEmailBtn.addEventListener("click", () => {
      el.otpCodeStep.classList.add("hidden");
      el.emailOtpForm.classList.remove("hidden");
      showAuthError("");
    });

    // Legacy ADMIN_API_KEY fallback
    el.authForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const key = el.authKeyInput.value.trim();
      if (!key) return;
      state.adminKey = key;
      state.authMode = "api_key";
      showAuthError("");
      try {
        await apiFetch("/api/auth/verify", { method: "POST" });
        safeSet(KEY_STORAGE, key);
        await initAuthenticatedWorkspace();
      } catch {
        safeSet(KEY_STORAGE, "");
        state.adminKey = "";
        state.authMode = "";
        showAuthError("Admin kaliti noto‘g‘ri.");
      }
    });

    el.authResetBtn.addEventListener("click", logout);
    el.accLogoutBtn.addEventListener("click", logout);

    // Topbar modals
    el.accountBtn.addEventListener("click", openAccountModal);
    el.plansBtn.addEventListener("click", openBillingModal);
    el.adminBtn.addEventListener("click", openAdminModal);
    el.accOpenPlansBtn.addEventListener("click", () => {
      closeModal("accountModal");
      openBillingModal();
    });
    el.accOpenAdminBtn.addEventListener("click", () => {
      closeModal("accountModal");
      openAdminModal();
    });

    // Billing
    el.billingBackBtn.addEventListener("click", () => {
      el.billingCheckoutStep.classList.add("hidden");
      el.billingPlansStep.classList.remove("hidden");
    });
    el.billCopyCardBtn.addEventListener("click", () => {
      const digits = String(el.billCardNumber.textContent || "").replace(/\s+/g, "");
      copyText(digits, "Karta raqami nusxalandi.");
    });
    el.billReceiptInput.addEventListener("change", () => {
      const f = el.billReceiptInput.files?.[0];
      state.receiptPayload = null;
      el.billReceiptPreview.innerHTML = "";
      el.billReceiptPreview.classList.add("hidden");
      if (!f) return;
      const mime = String(f.type || "").toLowerCase();
      if (!ALLOWED_RECEIPT_MIMES.includes(mime)) {
        toast("Faqat JPG, PNG yoki WEBP rasm yuklang.", "warn");
        el.billReceiptInput.value = "";
        return;
      }
      if (f.size > MAX_RECEIPT_BYTES) {
        toast("Chek rasmi 2 MB dan kichik bo‘lishi kerak.", "warn");
        el.billReceiptInput.value = "";
        return;
      }
      const reader = new FileReader();
      reader.onload = () => {
        const b64 = String(reader.result || "");
        state.receiptPayload = { mime_type: mime, data_b64: b64 };
        el.billReceiptPreview.innerHTML = `<img src="${esc(b64)}" alt="Chek" />`;
        el.billReceiptPreview.classList.remove("hidden");
      };
      reader.readAsDataURL(f);
    });
    el.billForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!state.selectedPlanCode) return;
      if (!state.paymentInfo?.configured || !state.paymentInfo?.card_number) {
        toast("To‘lov kartasi hali sozlanmagan.", "warn");
        return;
      }
      if (!state.receiptPayload || !state.receiptPayload.data_b64) {
        toast("To‘lov cheki skrinshotini yuklash majburiy.", "warn");
        el.billReceiptInput.focus();
        return;
      }
      el.billSubmitBtn.disabled = true;
      try {
        const resp = await apiFetch("/api/payments", {
          method: "POST",
          body: JSON.stringify({
            item_code: state.selectedPlanCode,
            receipt_note: el.billNoteInput.value.trim(),
            receipt_mime_type: state.receiptPayload.mime_type,
            receipt_data_b64: state.receiptPayload.data_b64,
          }),
        });
        const data = await resp.json();
        el.billOrderCode.textContent = data.payment?.order_code || "";
        el.billTgStatus.textContent = data.telegram_sent
          ? "Chek va buyurtma admin Telegram’iga yuborildi. Tasdiqlangach tarifingiz avtomatik ochiladi."
          : "So‘rovingiz bazaga yozildi va tez orada admin panelda ko‘rib chiqiladi.";
        el.billingCheckoutStep.classList.add("hidden");
        el.billingSuccessStep.classList.remove("hidden");
        loadMyAccount().catch(() => {});
      } catch (err) {
        toast(err.message, "err");
      } finally {
        el.billSubmitBtn.disabled = false;
      }
    });
    el.billDoneBtn.addEventListener("click", () => {
      closeModal("billingModal");
      openAccountModal();
    });

    // Admin tabs & actions
    document.querySelectorAll(".admin-tab").forEach((b) => {
      b.addEventListener("click", () => switchAdminTab(b.dataset.atab));
    });
    el.admPayStatusSelect.addEventListener("change", loadAdminPayments);
    el.admRefreshPayBtn.addEventListener("click", loadAdminPayments);
    el.admRefreshUsersBtn.addEventListener("click", loadAdminUsers);
    el.admRefreshProjectsBtn.addEventListener("click", loadAdminProjects);

    el.admSetupWebhookBtn.addEventListener("click", async () => {
      el.admSetupWebhookBtn.disabled = true;
      el.admWebhookResult.textContent = "Ulanmoqda...";
      try {
        const resp = await apiFetch("/api/admin/telegram/setup-webhook", { method: "POST" });
        const data = await resp.json();
        el.admWebhookResult.textContent = `✓ Webhook ulandi: ${data.webhook_url}`;
        toast("Telegram webhook muvaffaqiyatli ulandi!", "ok");
      } catch (err) {
        el.admWebhookResult.textContent = `Xato: ${err.message}`;
        toast(err.message, "err");
      } finally {
        el.admSetupWebhookBtn.disabled = false;
      }
    });

    el.admTestTgBtn.addEventListener("click", async () => {
      el.admTestTgBtn.disabled = true;
      try {
        await apiFetch("/api/admin/telegram/test", { method: "POST" });
        toast("Test xabar Telegram’ga yuborildi!", "ok");
      } catch (err) {
        toast(err.message, "err");
      } finally {
        el.admTestTgBtn.disabled = false;
      }
    });

    el.admSettingsForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      el.admSaveSettingsBtn.disabled = true;
      try {
        const basePlans = (state.adminSettings && state.adminSettings.plans) || {};
        const newPlans = {};
        const numVal = (node) => Math.max(0, Math.floor(Number(node?.value || 0)));
        el.admPlansEditor.querySelectorAll(".plan-edit-card").forEach((card) => {
          const code = card.dataset.planCode;
          const prev = basePlans[code] || {};
          const getVal = (f) => card.querySelector(`[data-field="${f}"]`);
          newPlans[code] = {
            ...prev,
            active: !!getVal("active").checked,
            title: getVal("title").value.trim() || code,
            price_uzs: numVal(getVal("price_uzs")),
            duration_days: numVal(getVal("duration_days")),
            max_projects: numVal(getVal("max_projects")),
            daily_ai_limit: numVal(getVal("daily_ai_limit")),
            bonus_projects: numVal(getVal("bonus_projects")),
            ai_credits: numVal(getVal("ai_credits")),
            description: getVal("description").value.trim(),
          };
        });

        await apiFetch("/api/admin/settings", {
          method: "PUT",
          body: JSON.stringify({
            brand_name: el.admSetBrand.value.trim() || "Yasa AI",
            bank_name: el.admSetBank.value.trim(),
            card_number: el.admSetCard.value.trim(),
            card_holder: el.admSetHolder.value.trim(),
            admin_telegram_chat_id: el.admSetTgChat.value.trim(),
            support_telegram: el.admSetSupportTg.value.trim(),
            support_email: el.admSetSupportEmail.value.trim(),
            plans: newPlans,
          }),
        });
        toast("Sozlamalar va tariflar saqlandi!", "ok");
        await loadAdminSettings();
      } catch (err) {
        toast(err.message, "err");
      } finally {
        el.admSaveSettingsBtn.disabled = false;
      }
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
    el.projectSelect.addEventListener("change", async () => {
      const nextSlug = el.projectSelect.value;
      if (!nextSlug || nextSlug === state.slug) return;
      if (Object.keys(state.drafts).length > 0) {
        const ok = await confirmDialog(
          "Saqlanmagan o‘zgarishlar",
          "Kod muharririda saqlanmagan fayllar bor. Boshqa loyihaga o‘tilsa ular yo‘qoladi. Davom etasizmi?",
          "Ha, o‘tish"
        );
        if (!ok) {
          el.projectSelect.value = state.slug;
          return;
        }
      }
      await openProject(nextSlug);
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
        loadMyAccount().catch(() => {});
        toast(`«${data.name}» loyihasi yaratildi.`, "ok");
      } catch (err) {
        toast(err.message, "err");
        if (err.status === 403 && /limit/i.test(err.message)) {
          closeModal("newProjectModal");
          openBillingModal();
        }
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
          body: JSON.stringify({ name: el.psName.value.trim(), telegram_chat_id: el.psTg.value.trim() }),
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
        state.drafts = {};
        state.versions = [];
        state.liveBrief = {};
        state.previewHtml = "";
        safeSet(LAST_SLUG_STORAGE, "");
        await loadProjects(true);
        loadMyAccount().catch(() => {});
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

    el.briefToggle.addEventListener("click", () => {
      state.briefExpanded = !state.briefExpanded;
      renderLiveBrief();
    });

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

    el.forceBuildBtn.addEventListener("click", () => sendChatMessage({ forceBuild: true }));
    el.clearElementBtn.addEventListener("click", () => {
      state.selectedElement = null;
      renderSelectedElement();
    });
    el.autoFixBtn.addEventListener("click", () => {
      if (!state.lastRuntimeError) return;
      sendChatMessage({ runtimeError: state.lastRuntimeError });
    });
    el.dismissErrorBtn.addEventListener("click", () => {
      state.lastRuntimeError = null;
      renderRuntimeError();
    });

    document.querySelectorAll(".studio-tab").forEach((b) => {
      b.addEventListener("click", () => switchTab(b.dataset.tab));
    });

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

    window.addEventListener("message", (e) => {
      if (e.source !== el.previewFrame.contentWindow) return;
      const d = e.data || {};
      if (d.type === "preview_ready") {
        if (state.selectMode) updateSelectModeUI();
      } else if (d.type === "element_selected" && d.info && typeof d.info === "object") {
        const info = d.info;
        state.selectedElement = {
          page: String(info.page || state.activePage).slice(0, 120),
          tag: String(info.tag || "element").slice(0, 40),
          selector: String(info.selector || "").slice(0, 240),
          text: String(info.text || "").slice(0, 200),
          html: String(info.html || "").slice(0, 460),
        };
        state.selectMode = false;
        updateSelectModeUI();
        renderSelectedElement();
        el.chatInput.focus();
        el.workspace.setAttribute("data-mobile-pane", "chat");
        document.querySelectorAll(".mob-tab").forEach((b) => b.classList.toggle("active", b.dataset.pane === "chat"));
      } else if (d.type === "preview_error" && d.message) {
        state.lastRuntimeError = {
          message: String(d.message).slice(0, 400),
          source: String(d.source || "preview").slice(0, 120),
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
      if (!hasValidExt) return toast(`Ruxsat etilgan kengaytmalar: ${ALLOWED_EXT.join(", ")}`, "warn");
      if (!(raw in state.files) && Object.keys(state.files).length >= MAX_PROJECT_FILES) {
        return toast(`Bitta loyihada ko‘pi bilan ${MAX_PROJECT_FILES} ta fayl bo‘lishi mumkin.`, "warn");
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

    el.leadScopeSelect.addEventListener("change", loadLeads);
    el.leadStatusSelect.addEventListener("change", renderLeads);
    el.refreshLeadsBtn.addEventListener("click", loadLeads);
    el.exportLeadsCsvBtn.addEventListener("click", exportLeadsCsv);
  }

  async function copyText(text, successMsg) {
    const str = String(text || "");
    try {
      await navigator.clipboard.writeText(str);
      toast(successMsg, "ok");
      return;
    } catch {}
    try {
      const ta = document.createElement("textarea");
      ta.value = str;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      ta.remove();
      toast(successMsg, "ok");
    } catch {
      toast("Nusxalab bo‘lmadi.", "warn");
    }
  }

  function cacheElements() {
    const ids = [
      "authOverlay", "authLoadingBox", "authMethodsBox", "authConfigWarning",
      "googleLoginBtn", "emailOtpForm", "otpEmailInput", "sendOtpBtn",
      "otpCodeStep", "otpTargetEmail", "otpCodeInput", "verifyOtpBtn", "resendOtpBtn", "changeEmailBtn",
      "legacyKeyDetails", "authForm", "authKeyInput", "authError", "authSubmitBtn", "authResetBtn",
      "projectSelect", "newProjectBtn", "projectSettingsBtn", "validationBar",
      "accountBtn", "accountBtnLabel", "plansBtn", "adminBtn", "exportZipBtn", "openLiveBtn",
      "chatPane", "briefPanel", "briefToggle", "briefTitle", "briefChevron", "briefBody",
      "chatMessages", "quickOptions", "runtimeErrorBanner", "runtimeErrorMsg", "autoFixBtn", "dismissErrorBtn",
      "selectedElementBar", "selectedElementText", "clearElementBtn",
      "imagePreviewBar", "chatComposer", "imageInput", "chatInput", "attachBtn", "forceBuildBtn", "sendBtn",
      "previewTools", "pageSelect", "selectModeBtn", "reloadPreviewBtn",
      "previewEmpty", "previewStage", "previewFrame",
      "fileTree", "newFileBtn", "activeFilePath", "dirtyDot", "saveSnapshotCheck", "copyCodeBtn", "saveFileBtn", "codeEditor",
      "versionsList",
      "leadScopeSelect", "leadStatusSelect", "exportLeadsCsvBtn", "refreshLeadsBtn", "leadsStats", "leadsList",
      "accountModal", "accAvatar", "accName", "accRoleBadge", "accEmail", "accLogoutBtn",
      "accPlanTitle", "accPlanMeta", "accOpenAdminBtn", "accOpenPlansBtn", "accUsageGrid", "accPaymentsList",
      "billingModal", "billingPlansStep", "billingPlansGrid", "billingCheckoutStep", "billingBackBtn",
      "billPlanTitle", "billPlanPrice", "billPlanDesc", "billCardBox", "billBankName", "billCardNumber", "billCopyCardBtn", "billCardHolder", "billCardMissing",
      "billForm", "billReceiptInput", "billReceiptPreview", "billNoteInput", "billSubmitBtn",
      "billingSuccessStep", "billOrderCode", "billTgStatus", "billDoneBtn",
      "adminModal", "adminOverviewStats", "admSetupWebhookBtn", "admTestTgBtn", "admWebhookResult",
      "admPayStatusSelect", "admRefreshPayBtn", "admPaymentsList",
      "admRefreshUsersBtn", "admUsersList",
      "admRefreshProjectsBtn", "admProjectsList",
      "admSettingsForm", "admSetBrand", "admSetBank", "admSetCard", "admSetHolder", "admSetTgChat", "admSetSupportTg", "admSetSupportEmail", "admPlansEditor", "admSaveSettingsBtn",
      "receiptModal", "receiptImg", "receiptEmpty",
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
