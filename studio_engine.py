import base64
from datetime import datetime, timedelta, timezone
import html
import json
import posixpath
import re
from typing import Any, Callable
from urllib.parse import quote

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

_WINDOWS_RESERVED = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}

_STUDIO_SYSTEM_PROMPT_TEMPLATE = """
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

3. DIZAYN, SIFAT VA XAVFSIZLIK QOIDALARI (QAT’IY):
   - `<head>` ichida Tailwind CSS CDN (`https://cdn.tailwindcss.com`), Google Fonts (`Plus Jakarta Sans`) va Lucide Icons (`https://unpkg.com/lucide@latest`) ulashing mumkin; maxsus ranglar, shishasimon effektlar, silliq animatsiyalar va tipografiyani `css/style.css` da tartibli yoz.
   - `lucide.createIcons()` ni `DOMContentLoaded` ichida chaqir.
   - Buziladigan tashqi rasm havolalari ISHLATMA — chiroyli CSS gradientlar, glassmorphism kartochkalar, geometrik SVG illyustratsiyalar va Lucide ikonkalaridan foydalan.
   - Foydalanuvchi ilhom manbai sifatida tilga olgan begona/raqobatchi brend nomlarini (masalan, Tesla, Lucid, Apple, Stripe) HECH QACHON tayyor sayt matni yoki footer’iga yozma!
   - Footer’da doim joriy yil **© __CURRENT_YEAR__**, brend nomi va sohaga mos namuna manzil/telefon/ish vaqti tursin.
   - Kalkulyator va narx hisoblash sahifa yuklanishi bilan (`DOMContentLoaded`) real JS formula orqali qayta hisoblansin (HTML’dagi boshlang‘ich raqam bilan JS formulasi zid kelmasin).
   - "Faqat farqlarni ko‘rsatish" kabi taqqoslash jadvallarida albatta bir xil hamda farqli qatorlar aralash bo‘lsin.
   - `alert()`, `confirm()`, `prompt()` ISHLATMA — zamonaviy toast/bildirishnoma oynasi yoz.
   - `localStorage` ishlatsang, albatta `try { ... } catch (e) {}` ichiga ol.
   - Foydalanuvchi kiritgan matn yoki URL qiymatlarini DOM’ga qo‘yishda raw `innerHTML` emas, `textContent` yoki HTML escape funksiyadan foydalan.
   - Bank karta raqami, parol, SMS kod yig‘uvchi soxta (phishing) formalar yoki yashirin kuzatuv skriptlari HECH QACHON yaratma.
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

   - Mavjud faylda nuqtali tahrir (SEARCH bloki fayldagi aniq va YAGONA qatorlarga mos kelsin!):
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


def _current_uz_year() -> int:
    return datetime.now(timezone(timedelta(hours=5))).year


def get_system_prompt() -> str:
    """Joriy yilni (Toshkent vaqti bilan) dinamik qo‘ygan holda system prompt qaytaradi."""
    return _STUDIO_SYSTEM_PROMPT_TEMPLATE.replace(
        "__CURRENT_YEAR__", str(_current_uz_year())
    )


STUDIO_SYSTEM_PROMPT = get_system_prompt()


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
    if len(norm) > 160:
        raise ValueError(f"Fayl yo‘li juda uzun: {raw_path}")

    parts = norm.split("/")
    if len(parts) > 6:
        raise ValueError(f"Papka chuqurligi 6 tadan oshmasligi kerak: {raw_path}")

    for part in parts:
        if not part or part.startswith(".") or part.endswith("."):
            raise ValueError(
                f"Yashirin, bo‘sh yoki nuqta bilan tugaydigan papka/faylga ruxsat yo‘q: {raw_path}"
            )
        if not re.fullmatch(r"[A-Za-z0-9._-]+", part):
            raise ValueError(f"Fayl nomida ruxsat etilmagan belgi bor: {raw_path}")
        if part.split(".", 1)[0].upper() in _WINDOWS_RESERVED:
            raise ValueError(f"Bu tizim fayl nomidan foydalanib bo‘lmaydi: {raw_path}")

    ext = posixpath.splitext(norm)[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError(f"Bu fayl turi qo‘llab-quvvatlanmaydi ({ext}): {norm}")
    return norm


def guess_mime_type(file_path: str) -> str:
    ext = posixpath.splitext(file_path)[1].lower()
    return MIME_MAP.get(ext, "application/octet-stream")


def make_slug(text: str) -> str:
    cleaned = str(text or "").lower().strip()
    for ch in ("o‘", "o’", "o'", "oʻ", "oʼ", "o`"):
        cleaned = cleaned.replace(ch, "o")
    for ch in ("g‘", "g’", "g'", "gʻ", "gʼ", "g`"):
        cleaned = cleaned.replace(ch, "g")
    cleaned = re.sub(r"[^a-z0-9]+", "-", cleaned).strip("-")
    return cleaned[:48].rstrip("-") or "yangi-loyiha"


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
    m = re.match(r"^```[a-zA-Z0-9_-]*\r?\n(.*)\r?\n?```$", t, flags=re.DOTALL)
    if m:
        return m.group(1)
    return t


_PATCH_BLOCK_RE = re.compile(
    r"^<{5,}\s*SEARCH\s*\r?\n(.*?)\r?\n^={5,}\s*\r?\n(.*?)^>{5,}\s*REPLACE\s*$",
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
        if not search_txt:
            errors.append(f"{idx}-patch SEARCH qismi bo‘sh.")
            continue
        if replace_txt.endswith("\n") and not search_txt.endswith("\n"):
            replace_txt = replace_txt[:-1]

        exact_count = content.count(search_txt)
        if exact_count == 1:
            content = content.replace(search_txt, replace_txt, 1)
            applied += 1
            continue
        if exact_count > 1:
            errors.append(
                f"{idx}-patch bir nechta joyga ({exact_count} ta) mos keldi — aniqroq kontekst kerak."
            )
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
        if len(candidate) <= 1:
            return True
        inner = candidate[1:]
        if not inner:
            return True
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
        self.mode = "prose"
        self.buffer = ""
        self.current_tag = ""
        self.current_attrs = {}
        self.tag_content = ""
        return True, unfinished


_RAW_BLOCK_RE = re.compile(
    r"(<script\b[^>]*>.*?</script>|<style\b[^>]*>.*?</style>)",
    flags=re.IGNORECASE | re.DOTALL,
)
_SCRIPT_SPLIT_RE = re.compile(
    r"^(<script\b[^>]*>)(.*?)(</script>)$",
    flags=re.IGNORECASE | re.DOTALL,
)
_ATTR_REF_RE = re.compile(
    r'(?<![\w-])(href|src)\s*=\s*(["\'])([^"\']+)\2',
    flags=re.IGNORECASE,
)


def _safe_script_json(value: Any) -> str:
    return (
        json.dumps(value, ensure_ascii=False)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _escape_style_content(css: str) -> str:
    return re.sub(r"</(style)(?=[\s/>]|$)", r"\\3c /\1", css, flags=re.IGNORECASE)


def _escape_script_content(js: str) -> str:
    return re.sub(r"</(script)", r"<\/\1", js, flags=re.IGNORECASE)


def _svg_data_uri(svg_text: str) -> str:
    encoded = base64.b64encode(svg_text.encode("utf-8")).decode("ascii")
    return f"data:image/svg+xml;base64,{encoded}"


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
        or u.startswith("blob:")
        or u.startswith("javascript:")
        or u.startswith("/sites/")
        or u.startswith("/api/")
        or "${" in u
        or "{{" in u
        or "{%" in u
    )


def _resolve_relative(base_dir: str, rel_path: str) -> str:
    raw = rel_path.strip()
    if not raw or raw in ("/", "./"):
        return ""
    if raw.startswith("/"):
        norm = posixpath.normpath(raw.lstrip("/"))
    else:
        joined = posixpath.join(base_dir, raw) if base_dir else raw
        norm = posixpath.normpath(joined)
    if norm in ("", ".", "..") or norm.startswith("../") or norm.startswith("/"):
        return ""
    return norm


def _inject_after_head(doc: str, snippet: str) -> str:
    m = re.search(r"<head\b[^>]*>", doc, flags=re.IGNORECASE)
    if m:
        pos = m.end()
        return doc[:pos] + "\n" + snippet + "\n" + doc[pos:]
    dm = re.search(r"<!doctype[^>]*>", doc, flags=re.IGNORECASE)
    if dm:
        pos = dm.end()
        return doc[:pos] + "\n" + snippet + "\n" + doc[pos:]
    return snippet + "\n" + doc


def _inject_before_body_end(doc: str, snippet: str) -> str:
    idx = doc.lower().rfind("</body>")
    if idx != -1:
        return doc[:idx] + "\n" + snippet + "\n" + doc[idx:]
    return doc + "\n" + snippet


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

    missing_refs: list[str] = []
    js_chunks: list[str] = [content for p, content in files.items() if p.endswith(".js")]

    for path, content in files.items():
        if not path.endswith(".html"):
            continue
        base_dir = posixpath.dirname(path)
        for seg in _RAW_BLOCK_RE.split(content):
            ms = _SCRIPT_SPLIT_RE.match(seg)
            if ms:
                target_markup = ms.group(1)
                if ms.group(2).strip():
                    js_chunks.append(ms.group(2))
            elif seg.lower().startswith("<style"):
                continue
            else:
                target_markup = seg

            for m in _ATTR_REF_RE.finditer(target_markup):
                ref = m.group(3).strip()
                if _is_external_or_special_url(ref):
                    continue
                ref_path = ref.split("#", 1)[0].split("?", 1)[0].strip()
                if not ref_path or ref_path in ("/", "./"):
                    continue
                resolved = _resolve_relative(base_dir, ref_path)
                if resolved and resolved not in files and resolved not in missing_refs:
                    missing_refs.append(resolved)

    if missing_refs:
        warnings.append(f"Yetishmayotgan fayllar: {', '.join(missing_refs[:4])}")

    if js_chunks and re.search(r"(?<![.\w$])(alert|confirm|prompt)\s*\(", "\n".join(js_chunks)):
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


PREVIEW_BRIDGE_SCRIPT = r"""
<script data-studio-bridge="1">
(function () {
  var selectMode = false;
  var hoveredEl = null;
  var lastErrKey = '';
  var lastErrAt = 0;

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

  function emitRuntimeError(message, source, line) {
    var msg = String(message || '').trim();
    if (!msg || /ResizeObserver loop/i.test(msg)) return;
    var key = msg + '|' + source + '|' + line;
    var now = Date.now();
    if (key === lastErrKey && now - lastErrAt < 1500) return;
    lastErrKey = key;
    lastErrAt = now;
    send({
      type: 'preview_error',
      message: msg.slice(0, 400),
      source: source || 'preview',
      line: line || 0
    });
  }

  window.addEventListener('error', function (e) {
    if (!e.message && e.target !== window) return;
    emitRuntimeError(e.message || 'Noma’lum JavaScript xatosi', e.filename || 'preview', e.lineno || 0);
  });

  window.addEventListener('unhandledrejection', function (e) {
    var msg = (e.reason && (e.reason.message || String(e.reason))) || 'Unhandled promise rejection';
    emitRuntimeError(msg, 'promise', 0);
  });

  function resolveRelativePage(href) {
    var rawPath = href.split('#')[0].split('?')[0];
    if (!rawPath) return '';
    var activePage = window.__STUDIO_ACTIVE_PAGE__ || 'index.html';
    var slash = activePage.lastIndexOf('/');
    var baseDir = slash !== -1 ? activePage.slice(0, slash + 1) : '';
    var combined = rawPath.charAt(0) === '/' ? rawPath.slice(1) : baseDir + rawPath;
    var parts = combined.split('/');
    var norm = [];
    for (var i = 0; i < parts.length; i++) {
      var seg = parts[i];
      if (!seg || seg === '.') continue;
      if (seg === '..') {
        if (norm.length) norm.pop();
      } else {
        norm.push(seg);
      }
    }
    return norm.join('/');
  }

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
      if (href && !/^(https?:|mailto:|tel:|#|javascript:|data:|blob:)/i.test(href)) {
        var page = resolveRelativePage(href);
        if (page && /\.html$/i.test(page)) {
          e.preventDefault();
          send({ type: 'preview_navigate', page: page });
        }
      }
    }
  }, true);

  window.addEventListener('message', function (e) {
    if (e.source !== window.parent) return;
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
    Mahalliy CSS/JS/SVG fayllarni xavfsiz inline qilib, Preview Bridge skriptini ulaydi.
    """
    if not files:
        return ""
    page = (
        active_page
        if active_page in files
        else ("index.html" if "index.html" in files else sorted(files.keys())[0])
    )
    if not page.endswith(".html"):
        html_pages = sorted(p for p in files if p.endswith(".html"))
        page = html_pages[0] if html_pages else page

    doc = files.get(page, "")
    base_dir = posixpath.dirname(page)
    deferred_scripts: list[str] = []

    def _inline_link_tag(m: re.Match) -> str:
        tag = m.group(0)
        hm = re.search(r'href\s*=\s*(["\'])([^"\']+)\1', tag, flags=re.IGNORECASE)
        if not hm:
            return tag
        href = hm.group(2).strip()
        if _is_external_or_special_url(href):
            return tag
        target = _resolve_relative(base_dir, href.split("?", 1)[0].split("#", 1)[0])
        if target not in files:
            return tag
        if re.search(r'rel\s*=\s*["\'][^"\']*stylesheet', tag, flags=re.IGNORECASE):
            css = _escape_style_content(files[target])
            return f'<style data-source="{html.escape(target)}">\n{css}\n</style>'
        if target.endswith(".svg") and re.search(r'rel\s*=\s*["\'][^"\']*icon', tag, flags=re.IGNORECASE):
            data_uri = _svg_data_uri(files[target])
            return tag[: hm.start(2)] + data_uri + tag[hm.end(2) :]
        return tag

    def _inline_img_tag(m: re.Match) -> str:
        tag = m.group(0)
        sm = re.search(r'(?<![\w-])src\s*=\s*(["\'])([^"\']+)\1', tag, flags=re.IGNORECASE)
        if not sm:
            return tag
        src = sm.group(2).strip()
        if _is_external_or_special_url(src):
            return tag
        target = _resolve_relative(base_dir, src.split("?", 1)[0].split("#", 1)[0])
        if target in files and target.endswith(".svg"):
            data_uri = _svg_data_uri(files[target])
            return tag[: sm.start(2)] + data_uri + tag[sm.end(2) :]
        return tag

    def _inline_script_open_tag(open_tag: str, full_tag: str) -> str:
        sm = re.search(r'(?<![\w-])src\s*=\s*(["\'])([^"\']+)\1', open_tag, flags=re.IGNORECASE)
        if not sm:
            return full_tag
        src = sm.group(2).strip()
        if _is_external_or_special_url(src):
            return full_tag
        target = _resolve_relative(base_dir, src.split("?", 1)[0].split("#", 1)[0])
        if target not in files:
            return full_tag
        js = _escape_script_content(files[target])
        type_m = re.search(r'(?<![\w-])type\s*=\s*(["\'])([^"\']+)\1', open_tag, flags=re.IGNORECASE)
        t_val = type_m.group(2).strip() if type_m else ""
        t_attr = f' type="{html.escape(t_val)}"' if t_val else ""
        inlined = f'<script{t_attr} data-source="{html.escape(target)}">\n{js}\n</script>'
        has_defer = bool(re.search(r"\bdefer\b", open_tag, flags=re.IGNORECASE))
        if has_defer and t_val.lower() != "module":
            deferred_scripts.append(inlined)
            return ""
        return inlined

    rebuilt: list[str] = []
    for seg in _RAW_BLOCK_RE.split(doc):
        ms = _SCRIPT_SPLIT_RE.match(seg)
        if ms:
            if not ms.group(2).strip():
                rebuilt.append(_inline_script_open_tag(ms.group(1), seg))
            else:
                rebuilt.append(seg)
        elif seg.lower().startswith("<style"):
            rebuilt.append(seg)
        else:
            seg = re.sub(r"<link\b[^>]*>", _inline_link_tag, seg, flags=re.IGNORECASE)
            seg = re.sub(r"<img\b[^>]*>", _inline_img_tag, seg, flags=re.IGNORECASE)
            rebuilt.append(seg)
    doc = "".join(rebuilt)

    head_inject = (
        f"<script>window.LEAD_API_URL = {_safe_script_json(lead_url)};"
        f"window.__STUDIO_ACTIVE_PAGE__ = {_safe_script_json(page)};</script>"
    )
    doc = _inject_after_head(doc, head_inject)
    tail_inject = ("\n".join(deferred_scripts) + "\n" if deferred_scripts else "") + PREVIEW_BRIDGE_SCRIPT
    doc = _inject_before_body_end(doc, tail_inject)
    return doc


def render_published_page(
    files: dict[str, str],
    slug: str,
    page_path: str = "index.html",
    lead_url: str = "",
) -> str:
    """
    /sites/{slug} da chop etish uchun HTML sahifadagi nisbiy yo'llarni
    /sites/{slug}/... ko'rinishiga moslaydi (<script>/<style> matnlarini buzmasdan).
    """
    doc = files.get(page_path, "")
    base_dir = posixpath.dirname(page_path)
    safe_slug = quote(str(slug), safe="")
    prefix = f"/sites/{safe_slug}"

    def _rewrite_attr(m: re.Match) -> str:
        attr = m.group(1)
        quote_ch = m.group(2)
        val = m.group(3).strip()
        if _is_external_or_special_url(val):
            return m.group(0)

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
        if rest in ("/", "./"):
            return f"{attr}={quote_ch}{prefix}/{query_part}{hash_part}{quote_ch}"

        resolved = _resolve_relative(base_dir, rest)
        if not resolved:
            return m.group(0)
        return f"{attr}={quote_ch}{prefix}/{resolved}{query_part}{hash_part}{quote_ch}"

    rebuilt: list[str] = []
    for seg in _RAW_BLOCK_RE.split(doc):
        ms = _SCRIPT_SPLIT_RE.match(seg)
        if ms:
            rebuilt.append(_ATTR_REF_RE.sub(_rewrite_attr, ms.group(1)) + ms.group(2) + ms.group(3))
        elif seg.lower().startswith("<style"):
            rebuilt.append(seg)
        else:
            rebuilt.append(_ATTR_REF_RE.sub(_rewrite_attr, seg))
    doc = "".join(rebuilt)

    api_url = lead_url or f"/api/leads/{safe_slug}"
    doc = _inject_after_head(
        doc, f"<script>window.LEAD_API_URL = {_safe_script_json(api_url)};</script>"
    )
    return doc
