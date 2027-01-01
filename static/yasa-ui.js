(() => {
  const STARTERS = [
    {
      title: "O‘quv markazi",
      desc: "Kurslar, ustozlar va ariza formasi",
      name: "O‘quv markazi",
      prompt:
        "Zamonaviy o‘quv markazi uchun sayt yarat: kurslar katalogi, narxlar, o‘quvchilar fikrlari va ro‘yxatdan o‘tish formasi bo‘lsin.",
    },
    {
      title: "Kafe / Restoran",
      desc: "Menyu, manzil va stol band qilish",
      name: "Kafe menyusi",
      prompt:
        "Chiroyli kafe uchun sayt yarat: kategoriyalangan menyu, narxlar, ish vaqti, manzil va stol band qilish formasi bo‘lsin.",
    },
    {
      title: "Shaxsiy portfolio",
      desc: "Ishlar, ko‘nikmalar va bog‘lanish",
      name: "Shaxsiy portfolio",
      prompt:
        "Minimalistik shaxsiy portfolio sayt yarat: qisqa tanishtiruv, bajarilgan loyihalar, ko‘nikmalar va bog‘lanish qismi bo‘lsin.",
    },
    {
      title: "Biznes / Xizmat",
      desc: "Klinika, salon yoki ustaxona sahifasi",
      name: "Biznes sahifasi",
      prompt:
        "Xizmat ko‘rsatish biznesi uchun ishonchli landing sayt yarat: xizmatlar ro‘yxati, afzalliklar, savol-javob va buyurtma formasi bo‘lsin.",
    },
  ];

  const PENDING_PROMPT_KEY = "yasa_pending_prompt";
  const MAX_TARGET_BYTES = 1.75 * 1024 * 1024;
  const MAX_SERVER_BYTES = 2 * 1024 * 1024;

  function formatBytes(bytes) {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  }

  function safeTelegramUrl(raw) {
    const val = String(raw || "").trim();
    if (!val) return "";
    if (/^@[a-zA-Z0-9_]{4,}$/.test(val)) return `https://t.me/${val.slice(1)}`;
    if (/^https:\/\/(t\.me|telegram\.me)\//i.test(val)) return val;
    return "";
  }

  function readCachedUser() {
    try {
      for (let i = 0; i < localStorage.length; i++) {
        const k = localStorage.key(i);
        if (k && k.startsWith("sb-") && k.endsWith("-auth-token")) {
          const raw = localStorage.getItem(k);
          if (!raw) continue;
          const parsed = JSON.parse(raw);
          const user = parsed?.user || parsed?.currentSession?.user;
          if (user) {
            return {
              email: user.email || "",
              name: user.user_metadata?.full_name || user.user_metadata?.name || "",
              avatar: user.user_metadata?.avatar_url || user.user_metadata?.picture || "",
            };
          }
        }
      }
    } catch {}
    return null;
  }

  function loadImageFromFile(file) {
    return new Promise((resolve, reject) => {
      const url = URL.createObjectURL(file);
      const img = new Image();
      img.onload = () => {
        URL.revokeObjectURL(url);
        resolve(img);
      };
      img.onerror = (err) => {
        URL.revokeObjectURL(url);
        reject(err);
      };
      img.src = url;
    });
  }

  function canvasToBlob(canvas, type, quality) {
    return new Promise((resolve) => canvas.toBlob(resolve, type, quality));
  }

  async function compressReceiptImage(file) {
    if (typeof DataTransfer === "undefined") return file;
    const img = await loadImageFromFile(file);
    const passes = [
      { maxDim: 1600, q: 0.82 },
      { maxDim: 1200, q: 0.68 },
      { maxDim: 960, q: 0.56 },
    ];

    let bestBlob = null;
    for (const p of passes) {
      const ratio = Math.min(1, p.maxDim / Math.max(img.naturalWidth || 1, img.naturalHeight || 1));
      const w = Math.max(1, Math.round((img.naturalWidth || 1) * ratio));
      const h = Math.max(1, Math.round((img.naturalHeight || 1) * ratio));
      const canvas = document.createElement("canvas");
      canvas.width = w;
      canvas.height = h;
      const ctx = canvas.getContext("2d");
      if (!ctx) break;
      ctx.fillStyle = "#ffffff";
      ctx.fillRect(0, 0, w, h);
      ctx.drawImage(img, 0, 0, w, h);
      const blob = await canvasToBlob(canvas, "image/jpeg", p.q);
      if (!blob) continue;
      if (!bestBlob || blob.size < bestBlob.size) bestBlob = blob;
      if (blob.size <= MAX_TARGET_BYTES) break;
    }

    if (!bestBlob || bestBlob.size >= file.size) return file;
    const baseName = file.name.replace(/\.[^.]+$/, "") || "chek";
    return new File([bestBlob], `${baseName}.jpg`, {
      type: "image/jpeg",
      lastModified: Date.now(),
    });
  }

  function init() {
    const menuBtn = document.getElementById("yasaMenuBtn");
    const drawer = document.getElementById("yasaDrawer");
    const drawerClose = document.getElementById("yasaDrawerClose");
    const backdrop = document.getElementById("yasaDrawerBackdrop");
    const drawerList = document.getElementById("yasaDrawerProjects");

    const avatarBtn = document.getElementById("yasaAvatarBtn");
    const avatarContent = document.getElementById("yasaAvatarContent");
    const profileMenu = document.getElementById("yasaProfileMenu");
    const menuEmail = document.getElementById("yasaMenuEmail");
    const menuPlanHint = document.getElementById("yasaMenuPlanHint");
    const planChipText = document.getElementById("yasaPlanChipText");

    const projectSelect = document.getElementById("projectSelect");
    const accountLabel = document.getElementById("accountBtnLabel");
    const chatMessages = document.getElementById("chatMessages");
    const chatInput = document.getElementById("chatInput");
    const chatComposer = document.getElementById("chatComposer");
    const chatPane = document.getElementById("chatPane");
    const workspace = document.querySelector(".workspace");
    const newProjectBtn = document.getElementById("newProjectBtn");
    const npName = document.getElementById("npName");

    const previewStage = document.getElementById("previewStage");
    const previewFrame = document.getElementById("previewFrame");
    const authConfigWarning = document.getElementById("authConfigWarning");

    const billForm = document.getElementById("billForm");
    const billReceiptInput = document.getElementById("billReceiptInput");
    const billReceiptInfo = document.getElementById("billReceiptInfo");
    const billSubmitBtn = document.getElementById("billSubmitBtn");
    const billCardMissing = document.getElementById("billCardMissing");

    function openDrawer() {
      closeProfileMenu();
      syncDrawerProjects();
      drawer?.classList.add("open");
      drawer?.setAttribute("aria-hidden", "false");
      backdrop?.classList.remove("hidden");
    }

    function closeDrawer() {
      drawer?.classList.remove("open");
      drawer?.setAttribute("aria-hidden", "true");
      backdrop?.classList.add("hidden");
    }

    function openProfileMenu() {
      closeDrawer();
      syncProfileSummary();
      profileMenu?.classList.remove("hidden");
      avatarBtn?.setAttribute("aria-expanded", "true");
    }

    function closeProfileMenu() {
      profileMenu?.classList.add("hidden");
      avatarBtn?.setAttribute("aria-expanded", "false");
    }

    function syncDrawerProjects() {
      if (!drawerList || !projectSelect) return;
      const options = Array.from(projectSelect.options).filter((o) => o.value);
      drawerList.innerHTML = "";
      if (!options.length) {
        const empty = document.createElement("div");
        empty.className = "muted";
        empty.style.cssText = "font-size:0.8rem; padding:6px 8px;";
        empty.textContent = "Hali loyiha yo‘q. Yuqoridagi tugmadan boshlang.";
        drawerList.appendChild(empty);
        return;
      }
      options.forEach((opt) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = `yasa-drawer-proj ${opt.value === projectSelect.value ? "active" : ""}`;
        const title = document.createElement("span");
        // Faqat oxiridagi kichik lotincha (slug) qismini kesamiz; oddiy qavslar (Chilonzor) saqlanadi
        title.textContent =
          opt.dataset.name ||
          opt.textContent.replace(/\s*\([a-z0-9]+(?:-[a-z0-9]+)*\)\s*$/, "") ||
          opt.textContent;
        btn.appendChild(title);
        if (opt.value === projectSelect.value) {
          const dot = document.createElement("small");
          dot.textContent = "●";
          dot.style.color = "#818cf8";
          btn.appendChild(dot);
        }
        btn.addEventListener("click", () => {
          if (projectSelect.value !== opt.value) {
            projectSelect.value = opt.value;
            projectSelect.dispatchEvent(new Event("change", { bubbles: true }));
          }
          closeDrawer();
        });
        drawerList.appendChild(btn);
      });
    }

    function syncProfileSummary() {
      const labelTxt = (accountLabel?.textContent || "Kabinet").trim();
      if (planChipText) planChipText.textContent = labelTxt;
      if (menuPlanHint) {
        menuPlanHint.textContent = labelTxt === "Admin" ? "Administrator akkaunti" : `Limit: ${labelTxt}`;
      }

      const cached = readCachedUser();
      if (menuEmail) {
        menuEmail.textContent =
          cached?.name || cached?.email || (labelTxt === "Admin" ? "Admin" : "Foydalanuvchi");
      }

      if (avatarContent) {
        if (cached?.avatar && /^https:\/\//i.test(cached.avatar)) {
          const existingImg = avatarContent.querySelector("img");
          if (!existingImg || existingImg.getAttribute("src") !== cached.avatar) {
            avatarContent.innerHTML = "";
            const img = document.createElement("img");
            img.src = cached.avatar;
            img.alt = "Profil";
            img.referrerPolicy = "no-referrer";
            avatarContent.appendChild(img);
          }
        } else {
          const initial = String(cached?.name || cached?.email || (labelTxt === "Admin" ? "A" : "Y"))
            .slice(0, 1)
            .toUpperCase();
          avatarContent.textContent = initial;
        }
      }
    }

    function applyPendingPromptIfAny() {
      if (!projectSelect?.value || !chatInput) return;
      let pending = "";
      try {
        pending = sessionStorage.getItem(PENDING_PROMPT_KEY) || "";
      } catch {}
      if (!pending) return;
      setTimeout(() => {
        if (!chatInput.value.trim()) {
          chatInput.value = pending;
          chatInput.focus();
        }
        try {
          sessionStorage.removeItem(PENDING_PROMPT_KEY);
        } catch {}
      }, 280);
    }

    function buildStarterGrid() {
      const grid = document.createElement("div");
      grid.className = "yasa-starters";
      STARTERS.forEach((item) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "yasa-starter-btn";
        const strong = document.createElement("strong");
        strong.textContent = item.title;
        const desc = document.createElement("span");
        desc.textContent = item.desc;
        btn.appendChild(strong);
        btn.appendChild(desc);
        btn.addEventListener("click", () => {
          if (!projectSelect?.value) {
            try {
              sessionStorage.setItem(PENDING_PROMPT_KEY, item.prompt);
            } catch {}
            newProjectBtn?.click();
            if (npName) npName.value = item.name;
            if (chatInput) chatInput.value = item.prompt;
          } else if (chatInput) {
            chatInput.value = item.prompt;
            chatInput.focus();
          }
        });
        grid.appendChild(btn);
      });
      return grid;
    }

    function syncEmptyChatStarters() {
      if (!chatMessages) return;
      const hasMessages = chatMessages.querySelector(".msg");
      if (hasMessages) {
        chatMessages.querySelector(".yasa-welcome-box")?.remove();
        return;
      }
      if (chatMessages.querySelector(".yasa-starters")) return;

      const emptyCard = chatMessages.querySelector(".empty-chat");
      if (emptyCard) {
        emptyCard.appendChild(buildStarterGrid());
      } else if (!chatMessages.children.length) {
        const box = document.createElement("div");
        box.className = "yasa-welcome-box";
        box.innerHTML = `<div class="empty-orb" style="margin:0 auto;">✦</div><h3>Nima yaratamiz?</h3><p>Quyidan tayyor g‘oya tanlang yoki chatga o‘zingiz yozing.</p>`;
        box.appendChild(buildStarterGrid());
        chatMessages.appendChild(box);
      }
    }

    // ==================== RECEIPT COMPRESSION & VALIDATION ====================
    let isCompressing = false;

    function setReceiptStatus(text, tone = "") {
      if (!billReceiptInfo) return;
      if (!text) {
        billReceiptInfo.classList.add("hidden");
        billReceiptInfo.className = "yasa-receipt-info hidden";
        billReceiptInfo.textContent = "";
        return;
      }
      billReceiptInfo.className = `yasa-receipt-info ${tone}`.trim();
      billReceiptInfo.textContent = text;
    }

    if (billReceiptInput) {
      billReceiptInput.addEventListener(
        "change",
        async (e) => {
          if (e.__yasaProcessed) return;
          const file = billReceiptInput.files?.[0];
          if (!file) {
            setReceiptStatus("");
            return;
          }
          if (!file.type.startsWith("image/")) {
            setReceiptStatus("Faqat JPG, PNG yoki WEBP rasm tanlang.", "err");
            return;
          }
          if (file.size <= MAX_TARGET_BYTES) {
            setReceiptStatus(`Rasm tayyor: ${formatBytes(file.size)} ✓`, "ok");
            return;
          }

          e.stopImmediatePropagation();
          isCompressing = true;
          if (billSubmitBtn) billSubmitBtn.disabled = true;
          setReceiptStatus(`Rasm katta (${formatBytes(file.size)}), siqilmoqda...`);

          try {
            const compressed = await compressReceiptImage(file);
            if (typeof DataTransfer !== "undefined" && compressed !== file) {
              const dt = new DataTransfer();
              dt.items.add(compressed);
              billReceiptInput.files = dt.files;
            }
            const finalFile = billReceiptInput.files?.[0] || file;
            if (finalFile.size > MAX_SERVER_BYTES) {
              setReceiptStatus(
                `Rasm siqilgandan keyin ham katta (${formatBytes(finalFile.size)}). Kichikroq skrinshot tanlang.`,
                "err"
              );
            } else {
              setReceiptStatus(
                `Rasm avtomatik siqildi: ${formatBytes(file.size)} → ${formatBytes(finalFile.size)} ✓`,
                "ok"
              );
            }
          } catch {
            setReceiptStatus("Rasmni siqib bo‘lmadi. 2 MB dan kichik skrinshot yuklang.", "err");
          } finally {
            isCompressing = false;
            if (billSubmitBtn) billSubmitBtn.disabled = false;
            const reEvt = new Event("change", { bubbles: true });
            reEvt.__yasaProcessed = true;
            billReceiptInput.dispatchEvent(reEvt);
          }
        },
        true
      );
    }

    if (billForm) {
      billForm.addEventListener(
        "submit",
        (e) => {
          if (isCompressing) {
            e.preventDefault();
            e.stopImmediatePropagation();
            setReceiptStatus("Rasm tayyorlanmoqda, 1 soniya kuting...", "");
            return;
          }
          const file = billReceiptInput?.files?.[0];
          if (!file) {
            e.preventDefault();
            e.stopImmediatePropagation();
            setReceiptStatus("Avval to‘lov cheki skrinshotini yuklang.", "err");
            billReceiptInput?.focus();
            return;
          }
          if (file.size > MAX_SERVER_BYTES) {
            e.preventDefault();
            e.stopImmediatePropagation();
            setReceiptStatus("Rasm 2 MB dan kichik bo‘lishi kerak. Boshqa skrinshot tanlang.", "err");
          }
        },
        true
      );
    }

    // Add clickable Telegram support link in billing modal if server config provides it
    if (billCardMissing) {
      fetch("/api/config", { credentials: "same-origin" })
        .then((r) => (r.ok ? r.json() : null))
        .then((cfg) => {
          const raw =
            cfg?.support_telegram ||
            cfg?.billing?.support_telegram ||
            cfg?.settings?.support_telegram ||
            "";
          const href = safeTelegramUrl(raw);
          if (!href || billCardMissing.querySelector(".yasa-support-link")) return;
          const a = document.createElement("a");
          a.href = href;
          a.target = "_blank";
          a.rel = "noopener";
          a.className = "yasa-support-link";
          a.textContent = "Telegram orqali bog‘lanish →";
          billCardMissing.appendChild(a);
        })
        .catch(() => {});
    }

    // ==================== MOBILE "PREVIEW’DA KO‘RISH" NUDGE ====================
    let nudgeEl = null;
    if (chatPane && chatComposer) {
      nudgeEl = document.createElement("div");
      nudgeEl.className = "yasa-preview-nudge hidden";
      const goBtn = document.createElement("button");
      goBtn.type = "button";
      goBtn.className = "yasa-preview-nudge-go";
      goBtn.textContent = "Saytingiz tayyor — Preview’da ko‘rish →";
      goBtn.addEventListener("click", () => {
        document.querySelector('.mob-tab[data-pane="studio"]')?.click();
        nudgeEl.classList.add("hidden");
      });
      const closeX = document.createElement("button");
      closeX.type = "button";
      closeX.className = "yasa-preview-nudge-x";
      closeX.setAttribute("aria-label", "Yopish");
      closeX.textContent = "✕";
      closeX.addEventListener("click", () => nudgeEl.classList.add("hidden"));
      nudgeEl.appendChild(goBtn);
      nudgeEl.appendChild(closeX);
      chatPane.insertBefore(nudgeEl, chatComposer);
    }

    function maybeShowPreviewNudge() {
      if (!nudgeEl || !previewStage || !workspace) return;
      const isMobile = window.innerWidth <= 980;
      const onChat = workspace.dataset.mobilePane === "chat";
      const hasPreview = !previewStage.classList.contains("hidden");
      if (isMobile && onChat && hasPreview) {
        nudgeEl.classList.remove("hidden");
      }
    }

    if (previewStage) {
      new MutationObserver(maybeShowPreviewNudge).observe(previewStage, {
        attributes: true,
        attributeFilter: ["class"],
      });
    }
    if (previewFrame) {
      previewFrame.addEventListener("load", maybeShowPreviewNudge);
    }
    document.querySelectorAll(".mob-tab").forEach((tab) => {
      tab.addEventListener("click", () => {
        if (tab.dataset.pane === "studio") nudgeEl?.classList.add("hidden");
      });
    });

    // Distinguish CDN failure from missing SUPABASE_ANON_KEY
    function syncCdnHint() {
      if (!authConfigWarning) return;
      const existing = document.getElementById("yasaCdnHint");
      const visible = !authConfigWarning.classList.contains("hidden");
      if (visible && !window.supabase) {
        if (!existing) {
          const hint = document.createElement("div");
          hint.id = "yasaCdnHint";
          hint.className = "yasa-field-hint";
          hint.style.marginTop = "4px";
          hint.textContent =
            "Eslatma: brauzer yoki reklama bloklovchi (AdBlock) cdn.jsdelivr.net kutubxonasini to‘sgan bo‘lishi mumkin. Bloklovchini o‘chirib yoki boshqa tarmoqda qayta oching.";
          authConfigWarning.insertAdjacentElement("afterend", hint);
        }
      } else if (existing) {
        existing.remove();
      }
    }

    if (authConfigWarning) {
      new MutationObserver(syncCdnHint).observe(authConfigWarning, {
        attributes: true,
        attributeFilter: ["class"],
        childList: true,
      });
      syncCdnHint();
    }

    // Drawer listeners
    menuBtn?.addEventListener("click", () => {
      if (drawer?.classList.contains("open")) closeDrawer();
      else openDrawer();
    });
    drawerClose?.addEventListener("click", closeDrawer);
    backdrop?.addEventListener("click", closeDrawer);

    ["newProjectBtn", "projectSettingsBtn", "exportZipBtn"].forEach((id) => {
      document.getElementById(id)?.addEventListener("click", () => closeDrawer());
    });

    // Profile menu listeners
    avatarBtn?.addEventListener("click", (e) => {
      e.stopPropagation();
      if (profileMenu?.classList.contains("hidden")) openProfileMenu();
      else closeProfileMenu();
    });

    ["accountBtn", "plansBtn", "adminBtn", "authResetBtn"].forEach((id) => {
      document.getElementById(id)?.addEventListener("click", () => closeProfileMenu());
    });

    // Close safe read-only modals when clicking outside backdrop
    ["accountModal", "receiptModal"].forEach((id) => {
      const overlay = document.getElementById(id);
      overlay?.addEventListener("click", (e) => {
        if (e.target === overlay) overlay.classList.add("hidden");
      });
    });

    document.addEventListener("click", (e) => {
      if (!profileMenu?.classList.contains("hidden")) {
        if (!profileMenu.contains(e.target) && !avatarBtn?.contains(e.target)) {
          closeProfileMenu();
        }
      }
    });

    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        closeDrawer();
        closeProfileMenu();
        ["accountModal", "receiptModal"].forEach((id) => {
          document.getElementById(id)?.classList.add("hidden");
        });
      }
    });

    // Reset receipt status hint when modal back/close clicked
    document.getElementById("billingBackBtn")?.addEventListener("click", () => setReceiptStatus(""));
    document.querySelector('[data-close="billingModal"]')?.addEventListener("click", () => setReceiptStatus(""));

    // Keep synced automatically with studio.js updates
    if (projectSelect) {
      projectSelect.addEventListener("change", () => {
        syncDrawerProjects();
        applyPendingPromptIfAny();
      });
      new MutationObserver(() => {
        syncDrawerProjects();
        applyPendingPromptIfAny();
      }).observe(projectSelect, {
        childList: true,
        subtree: true,
      });
    }

    if (accountLabel) {
      new MutationObserver(syncProfileSummary).observe(accountLabel, {
        childList: true,
        characterData: true,
        subtree: true,
      });
    }

    if (chatMessages) {
      new MutationObserver(syncEmptyChatStarters).observe(chatMessages, {
        childList: true,
      });
    }

    syncDrawerProjects();
    syncProfileSummary();
    syncEmptyChatStarters();
  }

  document.addEventListener("DOMContentLoaded", init);
})();
