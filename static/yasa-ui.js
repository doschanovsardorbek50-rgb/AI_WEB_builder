(() => {
  const STARTERS = [
    {
      title: "O‘quv markazi",
      desc: "Kurslar, ustozlar va ariza formasi",
      name: "O‘quv markazi",
      prompt: "Zamonaviy o‘quv markazi uchun sayt yarat: kurslar katalogi, narxlar, o‘quvchilar fikrlari va ro‘yxatdan o‘tish formasi bo‘lsin.",
    },
    {
      title: "Kafe / Restoran",
      desc: "Menyu, manzil va stol band qilish",
      name: "Kafe menyusi",
      prompt: "Chiroyli kafe uchun sayt yarat: kategoriyalangan menyu, narxlar, ish vaqti, manzil va stol band qilish formasi bo‘lsin.",
    },
    {
      title: "Shaxsiy portfolio",
      desc: "Ishlar, ko‘nikmalar va bog‘lanish",
      name: "Shaxsiy portfolio",
      prompt: "Minimalistik shaxsiy portfolio sayt yarat: qisqa tanishtiruv, bajarilgan loyihalar, ko‘nikmalar va bog‘lanish qismi bo‘lsin.",
    },
    {
      title: "Biznes / Xizmat",
      desc: "Klinika, salon yoki ustaxona sahifasi",
      name: "Biznes sahifasi",
      prompt: "Xizmat ko‘rsatish biznesi uchun ishonchli landing sayt yarat: xizmatlar ro‘yxati, afzalliklar, savol-javob va buyurtma formasi bo‘lsin.",
    },
  ];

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
    const newProjectBtn = document.getElementById("newProjectBtn");
    const npName = document.getElementById("npName");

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
        title.textContent = opt.textContent.replace(/\s*\([^)]*\)\s*$/, "") || opt.textContent;
        btn.appendChild(title);
        if (opt.value === projectSelect.value) {
          const check = document.createElement("small");
          check.textContent = "●";
          check.style.color = "#818cf8";
          btn.appendChild(check);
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
        menuEmail.textContent = cached?.name || cached?.email || (labelTxt === "Admin" ? "Admin" : "Foydalanuvchi");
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
      }
    });

    // Keep synced automatically with studio.js updates
    if (projectSelect) {
      projectSelect.addEventListener("change", syncDrawerProjects);
      new MutationObserver(syncDrawerProjects).observe(projectSelect, {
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
