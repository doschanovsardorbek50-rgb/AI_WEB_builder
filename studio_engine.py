import html
import json
import posixpath
import re
from typing import Any, Callable

CONTROLLED_TAGS = (
    "live_brief",
    "quick_options",
    "project_meta",
    "file_write",
    "file_patch",
    "file_delete",
)

ALLOWED_EXTENSIONS = {".html", ".css", ".js", ".json", ".svg", ".txt", ".md"}

MIME_MAP = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
}

STUDIO_SYSTEM_PROMPT = """
Sen Lovable AI darajasidagi senior veb-arxitektor, UI/UX dizayner va full-stack frontend muhandissan.
Foydalanuvchi bilan oddiy, tabiiy o‘zbek tilida (lotin alifbosida) suhbatlashasan (agar foydalanuvchi boshqa til so‘rasa, o‘sha tilda).

SENING ISH USLUBING:
1. KO‘P FAYLLI TOZA ARXITEKTURA:
   - Saytlarni bitta ulkan HTML faylga tiqma! Har doim modullarga bo‘lib yarat:
     * `index.html` — asosiy sahifa tuzilmasi (toza, ixcham HTML5)
     * `css/style.css` — dizayn tizimi, ranglar, animatsiyalar, responsive moslashuv
     * `js/data.js` — barcha massiv ma’lumotlar (mahsulotlar, kurslar, tariflar, FAQ, tarjimalar) — `window.SITE_DATA = {...}` ko‘rinishida
     * `js/app.js` — interaktiv mantiq, filtr, savatcha, kalkulyator, mobil menyu, ariza formasi (`DOMContentLoaded` ichida)
     * Zarur bo‘lsa qo‘shimcha sahifalar: `about.html`, `catalog.html`, `contact.html` (ichki havolalar nisbiy bo‘lsin: `href="catalog.html"`).
   - Muhim: `js/data.js` ni `<script src="js/data.js"></script>` orqali `js/app.js` dan OLDIN ula. Ma’lumot olish uchun `fetch("data/...")` ISHLATMA — shunda sayt Preview oynasida ham, yuklab olingan `.zip` ichida ham bexato ishlaydi!

2. QACHON SAVOL BERISH, QACHON QURISH / TAHRIRLASH:
   - Agar loyihada hali fayl YO‘Q bo‘lsa va foydalanuvchi juda qisqa g‘oya yozsa (masalan, "Kofe do‘koni sayti kerak"):
     * Avval ko‘pi bilan 1–2 ta eng muhim qisqa savol ber, kuchli dizayn/funksiya variantlari taklif qil.
     * `<live_brief>` va `<quick_options>` yubor (masalan: `"O‘zing eng yaxshisini tanla"`, `"Shu reja bilan qurib ber"`).
     * Hali `<file_write>` ISHLATMA.
   - Agar foydalanuvchi "qurib ber", "yarat", "boshla", "tayyor", "o‘zing tanla", "ketdik" desa YOKI batafsil talab / skrinshot yuborib qurishni so‘rasa YOKI `force_build=true` bo‘lsa:
     * Qisqa 2–3 gapli o‘zbekcha xulosa yoz va DARHOL barcha kerakli fayllarni `<file_write path="...">...</file_write>` teglari bilan yarat.
   - Agar loyihada fayllar ALLAQACHON BOR bo‘lsa:
     * Foydalanuvchi shunchaki savol / tahlil / maslahat so‘rasa — fayl teglarisiz faqat suhbatda javob ber.
     * Kichik yoki o‘rta tahrir, **Click-to-Edit** (tanlangan element) yoki **runtime xatoni tuzatish** so‘ralsa — butun faylni qaytadan yozmasdan, **`<file_patch path="...">`** bilan FAQAT kerakli qatorlarni aniq almashtir!
     * Yangi sahifa/fayl qo‘shish yoki dizaynni butunlay qayta qurish so‘ralsa — `<file_write path="...">` ishlat.

3. DIZAYN VA SIFAT QOIDALARI (QAT’IY):
   - `<head>` ichida Tailwind CSS CDN (`https://cdn.tailwindcss.com`), Google Fonts (`Plus Jakarta Sans`) va Lucide Icons (`https://unpkg.com/lucide@latest`) ulashing mumkin; maxsus ranglar, shishasimon effektlar, silliq animatsiyalar va tipografiyani `css/style.css` da tartibli yoz.
   - `lucide.createIcons()` ni `DOMContentLoaded` ichida chaqir.
   - Buziladigan tashqi rasm havolalari ISHLATMA — chiroyli CSS gradientlar, glassmorphism kartochkalar, geometrik SVG illyustratsiyalar va Lucide ikonkalaridan foydalan.
   - Foydalanuvchi ilhom manbai sifatida tilga olgan begona/raqobatchi brend nomlarini (masalan, Tesla, Lucid, Apple, Stripe) HECH QACHON tayyor sayt matni yoki footer’iga yozma!
   - Footer’da doim joriy yil **© 2026**, brend nomi va sohaga mos namuna manzil/telefon/ish vaqti tursin.
   - Kalkulyator va narx hisoblash sahifa yuklanishi bilan (`DOMContentLoaded`) real JS formula orqali qayta hisoblansin (HTML’dagi boshlang‘ich raqam bilan JS formulasi zid kelmasin).
   - "Faqat farqlarni ko‘rsatish" kabi taqqoslash jadvallarida albatta bir xil hamda farqli qatorlar aralash bo‘lsin.
   - `alert()`, `confirm()`, `prompt()` ISHLATMA — zamonaviy toast/bildirishnoma oynasi yoz.
   - `localStorage` ishlatsang, albatta `try { ... } catch (e) {}` ichiga ol.
   - Har bir faylni ixcham, toza va tugallangan yoz — birorta faylni chala qoldirma!

4. REAL ARIZA / BUYURTMA FORMASI:
   - Forma yuborilganda `window.LEAD_API_URL || "KO'RSATILGAN_LEAD_API_URL"` manziliga haqiqiy POST `fetch` yubor:
     ```js
     fetch(apiUrl, {
       method: "POST",
       headers: { "Content-Type": "application/json" },
       body: JSON.stringify({
         customer_name: ism,
         phone: telefon,
         note: izohYokiSavatchaYokiKonfiguratsiya
       })
     })
     ```
   - Yuborishdan oldin ism bo‘sh emasligini va telefon kamida 7 belgidan iboratligini tekshir; yuborish paytida tugmani blokla; javob `res.ok && data.ok` bo‘lsa chiroyli tasdiq ko‘rsatib formani tozala.

5. JAVOB FORMATI (JUDA MUHIM):
   Avval foydalanuvchiga ko‘rinadigan qisqa, tabiiy o‘zbekcha javobingni yoz.
   Keyin faqat kerakli maxsus teglardan foydalan:

   - Jonli Brif yangilanishi:
   <live_brief>
   {"loyiha_nomi": "...", "soha": "...", "uslub": "...", "bolimlar": ["..."], "funksiyalar": ["..."], "eslatmalar": "..."}
   </live_brief>

   - Loyiha nomi / slug taklifi:
   <project_meta>
   {"name": "Loyiha nomi", "slug": "lotincha-slug"}
   </project_meta>

   - 1 bosishda javob tugmalari (2–3 ta qisqa matn):
   <quick_options>
   ["Variant 1", "O‘zing eng yaxshisini tanla", "Qurishni boshla"]
   </quick_options>

   - Yangi fayl yaratish yoki to‘liq qayta yozish:
   <file_write path="css/style.css">
   ...to'liq fayl kodi...
   </file_write>

   - Mavjud faylda nuqtali tahrir (SEARCH bloki fayldagi aniq qatorlarga mos kelsin!):
   <file_patch path="css/style.css">
   <<<<<<< SEARCH
   almashtiriladigan aniq eski qatorlar
   =======
   yangi qatorlar
   >>>>>>> REPLACE
   </file_patch>

   - Fayl o‘chirish (kerak bo‘lsa):
   <file_delete path="eski.js" />

   Diqqat: `<file_write>` va `<file_patch>` ichida markdown ``` belgilarini ISHLATMA — to‘g‘ridan-to‘g‘ri toza kodni yoz!
"""


def sanitize_file_path(raw_path: str) -> str:
    """Fayl yo'lini xavfsiz nisbiy ko'rinishga keltiradi."""
    if not raw_path:
        raise ValueError("Fayl yo‘li bo‘sh.")
    path = str(raw_path).strip().replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    path = path.lstrip("/")
    if not path or ".." in path.split("/"):
        raise ValueError(f"Ruxsat etilmagan fayl yo‘li: {raw_path}")
    norm = posixpath.normpath(path)
    if norm in ("", ".", "..") or norm.startswith("../") or norm.startswith("/"):
        raise ValueError(f"Noto‘g‘ri fayl yo‘li: {raw_path}")

    parts = norm.split("/")
    for part in parts:
        if not part or part.startswith("."):
            raise ValueError(f"Yashirin yoki bo‘sh papka/faylga ruxsat yo‘q: {raw_path}")
        if not re.match(r"^[A-Za-z0-9._-]+$", part):
            raise ValueError(f"Fayl nomida ruxsat etilmagan belgi bor: {raw_path}")

    ext = posixpath.splitext(norm)[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError(f"Bu fayl turi qo‘llab-quvvatlanmaydi ({ext}): {norm}")
    return norm


def guess_mime_type(file_path: str) -> str:
    ext = posixpath.splitext(file_path)[1].lower()
    return MIME_MAP.get(ext, "application/octet-stream")


def make_slug(text: str) -> str:
    cleaned = str(text or "").lower().strip()
    for ch in ("o‘", "o'", "oʻ", "o`"):
        cleaned = cleaned.replace(ch, "o")
    for ch in ("g‘", "g'", "gʻ", "g`"):
        cleaned = cleaned.replace(ch, "g")
    cleaned = re.sub(r"[^a-z0-9]+", "-", cleaned).strip("-")
    return cleaned[:48] or "yangi-loyiha"


def merge_live_brief(current: dict | None, incoming: dict | None) -> dict:
    base = {
        "loyiha_nomi": "",
        "soha": "",
        "uslub": "",
        "bolimlar": [],
        "funksiyalar": [],
        "eslatmalar": "",
    }
    if isinstance(current, dict):
        for k in base:
            if k in current and current[k] not in (None, ""):
                base[k] = current[k]
    if not isinstance(incoming, dict):
        return base

    for k in ("loyiha_nomi", "soha", "uslub", "eslatmalar"):
        val = str(incoming.get(k, "") or "").strip()
        if val:
            base[k] = val
    for k in ("bolimlar", "funksiyalar"):
        raw = incoming.get(k)
        if isinstance(raw, list):
            cleaned = [str(x).strip() for x in raw if str(x).strip()]
            if cleaned:
                base[k] = cleaned[:12]
    return base


def _strip_code_fences(text: str) -> str:
    t = text.strip("\r\n")
    m = re.match(r"^```[a-zA-Z0-9_-]*\r?\n(.*)\r?\n```$", t, flags=re.DOTALL)
    if m:
        return m.group(1)
    return t


_PATCH_BLOCK_RE = re.compile(
    r"^<{5,}\s*SEARCH\s*\r?\n(.*?)\r?\n={5,}\s*\r?\n(.*?)^>{5,}\s*REPLACE\s*$",
    flags=re.MULTILINE | re.DOTALL,
)


def apply_file_patches(original: str, patch_body: str) -> tuple[str, int, list[str]]:
    """
    <file_patch> ichidagi SEARCH/REPLACE bloklarini mavjud faylga qo'llaydi.
    Qaytaradi: (yangilangan_kod, qo'llangan_soni, xato_xabarlari)
    """
    norm_orig = original.replace("\r\n", "\n")
    norm_patch = _strip_code_fences(patch_body).replace("\r\n", "\n")

    matches = list(_PATCH_BLOCK_RE.finditer(norm_patch))
    if not matches:
        return original, 0, ["Patch bloki formati topilmadi (<<<<<<< SEARCH ... ======= ... >>>>>>> REPLACE)."]

    content = norm_orig
    applied = 0
    errors: list[str] = []

    for idx, m in enumerate(matches, start=1):
        search_txt = m.group(1)
        replace_txt = m.group(2)
        if replace_txt.endswith("\n") and not search_txt.endswith("\n"):
            replace_txt = replace_txt[:-1]

        if search_txt in content:
            content = content.replace(search_txt, replace_txt, 1)
            applied += 1
            continue

        # Fallback: qator bosh/oxiri bo'shliqlariga tolerant qidiruv
        s_lines = [ln.strip() for ln in search_txt.split("\n")]
        c_lines = content.split("\n")
        win = len(s_lines)
        hit_index = -1
        hit_count = 0
        if win > 0 and any(s_lines):
            for i in range(0, len(c_lines) - win + 1):
                if [c_lines[i + k].strip() for k in range(win)] == s_lines:
                    hit_index = i
                    hit_count += 1

        if hit_count == 1:
            rep_lines = replace_txt.split("\n") if replace_txt != "" else []
            c_lines[hit_index : hit_index + win] = rep_lines
            content = "\n".join(c_lines)
            applied += 1
        elif hit_count > 1:
            errors.append(f"{idx}-patch bir nechta joyga mos keldi — aniqroq kontekst kerak.")
        else:
            snippet = search_txt.strip().splitlines()[0][:60] if search_txt.strip() else ""
            errors.append(f"{idx}-patch topilmadi: «{snippet}»")

    return content, applied, errors


class VisibleProseFilter:
    """
    Gemini stream oqimidan boshqaruv teglarini ajratib oladi.
    Foydalanuvchi chatida faqat toza matn jonli yoziladi,
    <file_write>, <file_patch>, <live_brief> kabi teglar alohida callback'ga tushadi.
    """

    def __init__(
        self,
        on_prose: Callable[[str], None] | None = None,
        on_tag_start: Callable[[str, dict[str, str]], None] | None = None,
        on_tag_progress: Callable[[str, dict[str, str], int], None] | None = None,
        on_tag_end: Callable[[str, dict[str, str], str], None] | None = None,
    ):
        self.on_prose = on_prose
        self.on_tag_start = on_tag_start
        self.on_tag_progress = on_tag_progress
        self.on_tag_end = on_tag_end

        self.mode = "prose"
        self.buffer = ""
        self.current_tag = ""
        self.current_attrs: dict[str, str] = {}
        self.tag_content = ""
        self._last_progress_len = 0

    @staticmethod
    def _parse_attrs(raw: str) -> dict[str, str]:
        return {
            m.group(1): m.group(2)
            for m in re.finditer(r'([A-Za-z_][A-Za-z0-9_-]*)\s*=\s*["\']([^"\']*)["\']', raw)
        }

    @staticmethod
    def _could_be_controlled_prefix(candidate: str) -> bool:
        """candidate '<' bilan boshlanadi, lekin hali '>' yo'q."""
        if len(candidate) <= 1:
            return True
        inner = candidate[1:]
        if not inner:
            return True
        # Bo'shliq yoki '/' gacha bo'lgan qism
        first_token = re.split(r"[\s/>]", inner, maxsplit=1)[0].lower()
        if not first_token:
            return False
        for tag in CONTROLLED_TAGS:
            if tag.startswith(first_token) or first_token == tag:
                return True
        return False

    def _emit_prose(self, text: str):
        if text and self.on_prose:
            self.on_prose(text)

    def feed(self, chunk: str):
        if not chunk:
            return
        self.buffer += chunk

        while self.buffer:
            if self.mode == "prose":
                lt = self.buffer.find("<")
                if lt == -1:
                    self._emit_prose(self.buffer)
                    self.buffer = ""
                    break

                if lt > 0:
                    self._emit_prose(self.buffer[:lt])
                    self.buffer = self.buffer[lt:]

                gt = self.buffer.find(">")
                if gt == -1:
                    if len(self.buffer) > 220 or not self._could_be_controlled_prefix(self.buffer):
                        self._emit_prose("<")
                        self.buffer = self.buffer[1:]
                        continue
                    break

                head = self.buffer[: gt + 1]
                m = re.match(
                    r"^<(" + "|".join(CONTROLLED_TAGS) + r")\b([^>]*?)(/?)>$",
                    head,
                    flags=re.IGNORECASE | re.DOTALL,
                )
                if m:
                    tag_name = m.group(1).lower()
                    attrs = self._parse_attrs(m.group(2) or "")
                    self_closing = bool(m.group(3))
                    self.buffer = self.buffer[gt + 1 :]
                    if self_closing:
                        if self.on_tag_start:
                            self.on_tag_start(tag_name, attrs)
                        if self.on_tag_end:
                            self.on_tag_end(tag_name, attrs, "")
                    else:
                        self.mode = "tag"
                        self.current_tag = tag_name
                        self.current_attrs = attrs
                        self.tag_content = ""
                        self._last_progress_len = 0
                        if self.on_tag_start:
                            self.on_tag_start(tag_name, attrs)
                else:
                    self._emit_prose("<")
                    self.buffer = self.buffer[1:]

            else:
                close_tag = f"</{self.current_tag}>"
                idx = self.buffer.lower().find(close_tag.lower())
                if idx != -1:
                    self.tag_content += self.buffer[:idx]
                    self.buffer = self.buffer[idx + len(close_tag) :]
                    finished_tag = self.current_tag
                    finished_attrs = self.current_attrs
                    finished_body = self.tag_content
                    self.mode = "prose"
                    self.current_tag = ""
                    self.current_attrs = {}
                    self.tag_content = ""
                    if self.on_tag_end:
                        self.on_tag_end(finished_tag, finished_attrs, finished_body)
                else:
                    hold = len(close_tag)
                    if len(self.buffer) > hold:
                        cut = len(self.buffer) - hold
                        self.tag_content += self.buffer[:cut]
                        self.buffer = self.buffer[cut:]
                        if (
                            self.on_tag_progress
                            and len(self.tag_content) - self._last_progress_len >= 450
                        ):
                            self._last_progress_len = len(self.tag_content)
                            self.on_tag_progress(
                                self.current_tag, self.current_attrs, len(self.tag_content)
                            )
                    break

    def flush(self) -> tuple[bool, str]:
        """
        Oqim oxirida qolgan matnni chiqaradi.
        Qaytaradi: (uzilgan_teg_bormi, uzilgan_teg_nomi)
        """
        if self.mode == "prose":
            if self.buffer:
                self._emit_prose(self.buffer)
                self.buffer = ""
            return False, ""
        unfinished = self.current_tag
        return True, unfinished


def validate_project_files(files: dict[str, str]) -> dict[str, Any]:
    """Loyiha fayllari sifatini avtomatik tekshiradi."""
    warnings: list[str] = []
    index_html = files.get("index.html", "")
    has_index = bool(index_html.strip())

    if not has_index:
        warnings.append("Asosiy index.html fayli topilmadi.")
    elif "</html>" not in index_html.lower():
        warnings.append("index.html oxirida </html> tegi yo‘q (kod uzilib qolgan bo‘lishi mumkin).")

    all_code = "\n".join(files.values())
    lower_all = all_code.lower()

    has_lead_api = ("lead_api_url" in lower_all) or ("/api/leads/" in lower_all)
    has_form = "<form" in lower_all
    if has_form and not has_lead_api:
        warnings.append("Ariza formasi bor, lekin LEAD_API_URL ulanishi topilmadi.")

    # Nisbiy link/script tekshiruvi
    missing_refs: list[str] = []
    for path, content in files.items():
        if not path.endswith(".html"):
            continue
        base_dir = posixpath.dirname(path)
        for m in re.finditer(
            r'(?:href|src)\s*=\s*["\']([^"\']+)["\']', content, flags=re.IGNORECASE
        ):
            ref = m.group(1).strip()
            if _is_external_or_special_url(ref):
                continue
            ref_path = ref.split("#", 1)[0].split("?", 1)[0].strip()
            if not ref_path:
                continue
            resolved = _resolve_relative(base_dir, ref_path)
            if resolved and resolved not in files:
                if resolved not in missing_refs:
                    missing_refs.append(resolved)

    if missing_refs:
        warnings.append(f"Yetishmayotgan fayllar: {', '.join(missing_refs[:4])}")

    if re.search(r"\b(alert|confirm|prompt)\s*\(", all_code):
        warnings.append("JS ichida alert/confirm/prompt ishlatilgan (toast bilan almashtirish tavsiya etiladi).")

    total_lines = sum(len(v.splitlines()) for v in files.values())
    html_pages = sorted(p for p in files if p.endswith(".html"))

    return {
        "ok": len(warnings) == 0 and has_index,
        "has_index": has_index,
        "has_form": has_form,
        "has_lead_api": has_lead_api,
        "file_count": len(files),
        "total_lines": total_lines,
        "html_pages": html_pages,
        "missing_refs": missing_refs,
        "warnings": warnings,
    }


def _is_external_or_special_url(url: str) -> bool:
    u = url.strip().lower()
    return (
        not u
        or u.startswith("http://")
        or u.startswith("https://")
        or u.startswith("//")
        or u.startswith("#")
        or u.startswith("mailto:")
        or u.startswith("tel:")
        or u.startswith("data:")
        or u.startswith("javascript:")
        or u.startswith("/sites/")
        or u.startswith("/api/")
    )


def _resolve_relative(base_dir: str, rel_path: str) -> str:
    clean = rel_path.strip().lstrip("/")
    if rel_path.startswith("/"):
        return posixpath.normpath(clean)
    joined = posixpath.join(base_dir, clean) if base_dir else clean
    norm = posixpath.normpath(joined)
    if norm.startswith(".."):
        return ""
    return norm


def _inject_after_head(doc: str, snippet: str) -> str:
    m = re.search(r"<head[^>]*>", doc, flags=re.IGNORECASE)
    if m:
        pos = m.end()
        return doc[:pos] + "\n" + snippet + "\n" + doc[pos:]
    return snippet + "\n" + doc


def _inject_before_body_end(doc: str, snippet: str) -> str:
    idx = doc.lower().rfind("</body>")
    if idx != -1:
        return doc[:idx] + "\n" + snippet + "\n" + doc[idx:]
    return doc + "\n" + snippet


PREVIEW_BRIDGE_SCRIPT = r"""
<script data-studio-bridge="1">
(function () {
  var selectMode = false;
  var hoveredEl = null;

  var badge = document.createElement('div');
  badge.setAttribute('data-studio-ui', '1');
  badge.style.cssText = 'position:fixed;z-index:2147483647;pointer-events:none;display:none;background:#4F46E5;color:#fff;font:600 11px/1.2 system-ui,sans-serif;padding:3px 7px;border-radius:6px;box-shadow:0 4px 12px rgba(0,0,0,.35);';

  var box = document.createElement('div');
  box.setAttribute('data-studio-ui', '1');
  box.style.cssText = 'position:fixed;z-index:2147483646;pointer-events:none;display:none;border:2px solid #38BDF8;background:rgba(56,189,248,0.10);border-radius:4px;transition:all 60ms ease;';

  function ensureOverlays() {
    if (!document.body) return;
    if (!box.parentNode) document.body.appendChild(box);
    if (!badge.parentNode) document.body.appendChild(badge);
  }

  function hideOverlays() {
    box.style.display = 'none';
    badge.style.display = 'none';
    hoveredEl = null;
  }

  function send(payload) {
    try { window.parent.postMessage(payload, '*'); } catch (e) {}
  }

  // Runtime xatolarni tutib olish (Avto-tuzatish uchun)
  window.addEventListener('error', function (e) {
    send({
      type: 'preview_error',
      message: e.message || 'Noma’lum JavaScript xatosi',
      source: e.filename || 'preview',
      line: e.lineno || 0
    });
  });

  window.addEventListener('unhandledrejection', function (e) {
    var msg = (e.reason && (e.reason.message || String(e.reason))) || 'Unhandled promise rejection';
    send({
      type: 'preview_error',
      message: msg,
      source: 'promise',
      line: 0
    });
  });

  function buildSelector(el) {
    if (!el || el.nodeType !== 1) return '';
    if (el.id) return '#' + el.id;
    var parts = [];
    var cur = el;
    for (var i = 0; i < 4 && cur && cur.nodeType === 1 && cur.tagName.toLowerCase() !== 'body'; i++) {
      var seg = cur.tagName.toLowerCase();
      if (cur.id) {
        parts.unshift('#' + cur.id);
        break;
      }
      var cls = (typeof cur.className === 'string' ? cur.className : '')
        .trim().split(/\s+/).filter(Boolean).slice(0, 2);
      if (cls.length) seg += '.' + cls.join('.');
      parts.unshift(seg);
      cur = cur.parentElement;
    }
    return parts.join(' > ');
  }

  document.addEventListener('mousemove', function (e) {
    if (!selectMode) return;
    ensureOverlays();
    var el = e.target;
    if (!el || el.getAttribute('data-studio-ui') === '1' || el === document.body || el === document.documentElement) {
      hideOverlays();
      return;
    }
    hoveredEl = el;
    var rect = el.getBoundingClientRect();
    box.style.display = 'block';
    box.style.left = rect.left + 'px';
    box.style.top = rect.top + 'px';
    box.style.width = rect.width + 'px';
    box.style.height = rect.height + 'px';

    var tag = el.tagName.toLowerCase();
    var label = tag + (el.id ? '#' + el.id : '');
    badge.textContent = label;
    badge.style.display = 'block';
    badge.style.left = Math.max(4, rect.left) + 'px';
    badge.style.top = (rect.top > 24 ? rect.top - 22 : rect.bottom + 4) + 'px';
  }, true);

  document.addEventListener('click', function (e) {
    var link = e.target && e.target.closest ? e.target.closest('a[href]') : null;
    if (selectMode) {
      var el = e.target;
      if (!el || el.getAttribute('data-studio-ui') === '1') return;
      e.preventDefault();
      e.stopPropagation();
      var txt = (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 140);
      var rawHtml = (el.outerHTML || '').replace(/\s+/g, ' ').trim().slice(0, 460);
      send({
        type: 'element_selected',
        info: {
          tag: el.tagName.toLowerCase(),
          id: el.id || '',
          classes: (typeof el.className === 'string' ? el.className.trim() : ''),
          selector: buildSelector(el),
          text: txt,
          html: rawHtml,
          page: window.__STUDIO_ACTIVE_PAGE__ || 'index.html'
        }
      });
      return;
    }

    if (link) {
      var href = (link.getAttribute('href') || '').trim();
      if (href && !/^(https?:|mailto:|tel:|#|javascript:|data:)/i.test(href)) {
        var page = href.split('#')[0].split('?')[0].replace(/^\.?\//, '');
        if (page && /\.html$/i.test(page)) {
          e.preventDefault();
          send({ type: 'preview_navigate', page: page });
        }
      }
    }
  }, true);

  window.addEventListener('message', function (e) {
    var d = e.data || {};
    if (d.type === 'set_select_mode') {
      selectMode = !!d.enabled;
      document.documentElement.style.cursor = selectMode ? 'crosshair' : '';
      if (!selectMode) hideOverlays();
    }
  });

  if (document.readyState === 'complete' || document.readyState === 'interactive') {
    send({ type: 'preview_ready', page: window.__STUDIO_ACTIVE_PAGE__ || 'index.html' });
  } else {
    document.addEventListener('DOMContentLoaded', function () {
      send({ type: 'preview_ready', page: window.__STUDIO_ACTIVE_PAGE__ || 'index.html' });
    });
  }
})();
</script>
"""


def bundle_preview_html(
    files: dict[str, str],
    active_page: str = "index.html",
    lead_url: str = "",
) -> str:
    """
    Ko'p faylli loyihani Studio iframe (srcdoc) uchun yagona mustaqil HTML ga yig'adi.
    Mahalliy CSS va JS fayllarni ichkariga joylab, Preview Bridge skriptini ulaydi.
    """
    if not files:
        return ""
    page = active_page if active_page in files else ("index.html" if "index.html" in files else sorted(files.keys())[0])
    if not page.endswith(".html"):
        html_pages = sorted(p for p in files if p.endswith(".html"))
        page = html_pages[0] if html_pages else page

    doc = files.get(page, "")
    base_dir = posixpath.dirname(page)

    # CSS <link> larni inline <style> ga almashtirish
    def _inline_css(m: re.Match) -> str:
        tag = m.group(0)
        if not re.search(r'rel\s*=\s*["\']stylesheet["\']', tag, flags=re.IGNORECASE):
            return tag
        hm = re.search(r'href\s*=\s*["\']([^"\']+)["\']', tag, flags=re.IGNORECASE)
        if not hm:
            return tag
        href = hm.group(1).strip()
        if _is_external_or_special_url(href):
            return tag
        target = _resolve_relative(base_dir, href.split("?", 1)[0].split("#", 1)[0])
        if target in files:
            css = files[target]
            return f'<style data-source="{html.escape(target)}">\n{css}\n</style>'
        return tag

    doc = re.sub(r"<link\b[^>]*>", _inline_css, doc, flags=re.IGNORECASE)

    # JS <script src="..."> larni inline <script> ga almashtirish
    def _inline_js(m: re.Match) -> str:
        attrs = m.group(1)
        sm = re.search(r'src\s*=\s*["\']([^"\']+)["\']', attrs, flags=re.IGNORECASE)
        if not sm:
            return m.group(0)
        src = sm.group(1).strip()
        if _is_external_or_special_url(src):
            return m.group(0)
        target = _resolve_relative(base_dir, src.split("?", 1)[0].split("#", 1)[0])
        if target in files:
            js = re.sub(r"</(script)", r"<\/\1", files[target], flags=re.IGNORECASE)
            type_m = re.search(r'type\s*=\s*["\']([^"\']+)["\']', attrs, flags=re.IGNORECASE)
            t_attr = f' type="{html.escape(type_m.group(1))}"' if type_m else ""
            return f'<script{t_attr} data-source="{html.escape(target)}">\n{js}\n</script>'
        return m.group(0)

    doc = re.sub(
        r"<script\b([^>]*)>\s*</script>",
        _inline_js,
        doc,
        flags=re.IGNORECASE | re.DOTALL,
    )

    head_inject = (
        f'<script>window.LEAD_API_URL = {json.dumps(lead_url)};'
        f'window.__STUDIO_ACTIVE_PAGE__ = {json.dumps(page)};</script>'
    )
    doc = _inject_after_head(doc, head_inject)
    doc = _inject_before_body_end(doc, PREVIEW_BRIDGE_SCRIPT)
    return doc


def render_published_page(
    files: dict[str, str],
    slug: str,
    page_path: str = "index.html",
    lead_url: str = "",
) -> str:
    """
    /sites/{slug} da chop etish uchun HTML sahifadagi nisbiy yo'llarni
    /sites/{slug}/... ko'rinishiga moslaydi (#anchor larni buzmasdan).
    """
    doc = files.get(page_path, "")
    base_dir = posixpath.dirname(page_path)
    prefix = f"/sites/{slug}"

    def _rewrite_attr(m: re.Match) -> str:
        attr = m.group(1)
        quote_ch = m.group(2)
        val = m.group(3).strip()
        if _is_external_or_special_url(val):
            return m.group(0)

        # query / hash qismlarini ajratib saqlab qolamiz
        hash_part = ""
        rest = val
        if "#" in rest:
            rest, h = rest.split("#", 1)
            hash_part = "#" + h
        query_part = ""
        if "?" in rest:
            rest, q = rest.split("?", 1)
            query_part = "?" + q
        if not rest:
            return m.group(0)

        resolved = _resolve_relative(base_dir, rest)
        if not resolved:
            return m.group(0)
        return f"{attr}={quote_ch}{prefix}/{resolved}{query_part}{hash_part}{quote_ch}"

    doc = re.sub(
        r'\b(href|src)\s*=\s*(["\'])([^"\']+)\2',
        _rewrite_attr,
        doc,
        flags=re.IGNORECASE,
    )
    api_url = lead_url or f"/api/leads/{slug}"
    doc = _inject_after_head(
        doc, f"<script>window.LEAD_API_URL = {json.dumps(api_url)};</script>"
    )
    return doc

# --- FAYL OXIRI ---
