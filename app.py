import csv
import html
import io
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path

import httpx
import streamlit as st
import streamlit.components.v1 as components
from google import genai
from google.genai import types

try:
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parent / ".env", override=False)
except Exception:
    pass

st.set_page_config(
    page_title="AI Web Studio",
    page_icon="✨",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# ---------------- AI STUDIO CSS ---------------- #

AI_STUDIO_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap');

html, body, [class*="css"] {
    font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif;
}

.stApp {
    background:
        radial-gradient(circle at 12% 10%, rgba(99, 102, 241, 0.22) 0%, transparent 38%),
        radial-gradient(circle at 88% 15%, rgba(6, 182, 212, 0.16) 0%, transparent 36%),
        radial-gradient(circle at 50% 95%, rgba(139, 92, 246, 0.14) 0%, transparent 42%),
        linear-gradient(180deg, #060913 0%, #0B1120 55%, #070B14 100%);
    color: #F1F5F9;
}

[data-testid="stHeader"] {
    background: rgba(6, 9, 19, 0.55);
    backdrop-filter: blur(12px);
}

[data-testid="stSidebar"] {
    background: linear-gradient(180deg, #0B1120 0%, #070B14 100%);
    border-right: 1px solid rgba(148, 163, 184, 0.14);
}

.block-container {
    padding-top: 1.25rem;
    padding-bottom: 1.5rem;
    max-width: 1520px;
}

.ai-hero-bar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: 12px;
    padding: 13px 18px;
    margin-bottom: 12px;
    border-radius: 16px;
    background: rgba(15, 23, 42, 0.65);
    border: 1px solid rgba(99, 102, 241, 0.28);
    box-shadow: 0 10px 30px rgba(2, 6, 23, 0.45), inset 0 1px 0 rgba(255, 255, 255, 0.05);
    backdrop-filter: blur(16px);
}

.ai-brand {
    display: flex;
    align-items: center;
    gap: 12px;
}

.ai-logo-badge {
    width: 38px;
    height: 38px;
    border-radius: 12px;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 18px;
    color: #ffffff;
    background: linear-gradient(135deg, #6366F1 0%, #06B6D4 100%);
    box-shadow: 0 0 20px rgba(99, 102, 241, 0.5);
}

.ai-title {
    font-size: 1.16rem;
    font-weight: 800;
    letter-spacing: -0.02em;
    background: linear-gradient(90deg, #FFFFFF 0%, #A5B4FC 55%, #67E8F9 100%);
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
    margin: 0;
}

.ai-subtitle {
    font-size: 0.81rem;
    color: #94A3B8;
    margin: 2px 0 0 0;
}

.ai-status-pill {
    font-size: 0.78rem;
    font-weight: 600;
    color: #67E8F9;
    background: rgba(6, 182, 212, 0.12);
    border: 1px solid rgba(6, 182, 212, 0.3);
    padding: 5px 12px;
    border-radius: 999px;
}

.panel-heading {
    font-size: 0.92rem;
    font-weight: 700;
    color: #E2E8F0;
    letter-spacing: 0.01em;
    margin-bottom: 8px;
}

.brief-chip-wrap {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    margin-top: 6px;
}

.brief-chip {
    font-size: 0.74rem;
    font-weight: 600;
    color: #C7D2FE;
    background: rgba(99, 102, 241, 0.16);
    border: 1px solid rgba(129, 140, 248, 0.32);
    padding: 3px 9px;
    border-radius: 999px;
}

.brief-chip-cyan {
    color: #A5F3FC;
    background: rgba(6, 182, 212, 0.14);
    border: 1px solid rgba(34, 211, 238, 0.3);
}

.site-check-bar {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    margin-bottom: 8px;
}

.check-badge-ok {
    font-size: 0.74rem;
    font-weight: 600;
    color: #6EE7B7;
    background: rgba(16, 185, 129, 0.12);
    border: 1px solid rgba(16, 185, 129, 0.32);
    padding: 3px 10px;
    border-radius: 999px;
}

.check-badge-warn {
    font-size: 0.74rem;
    font-weight: 600;
    color: #FCD34D;
    background: rgba(245, 158, 11, 0.12);
    border: 1px solid rgba(245, 158, 11, 0.32);
    padding: 3px 10px;
    border-radius: 999px;
}

.ready-banner {
    padding: 10px 14px;
    border-radius: 12px;
    margin: 8px 0;
    background: linear-gradient(135deg, rgba(99, 102, 241, 0.2), rgba(6, 182, 212, 0.16));
    border: 1px solid rgba(129, 140, 248, 0.45);
    font-size: 0.84rem;
    color: #E2E8F0;
}

/* Chat messages */
[data-testid="stChatMessage"] {
    background: rgba(15, 23, 42, 0.62);
    border: 1px solid rgba(148, 163, 184, 0.15);
    border-radius: 14px;
    padding: 12px 14px;
    margin-bottom: 10px;
    backdrop-filter: blur(10px);
}

[data-testid="stChatMessage"]:has([data-testid="chatAvatarIcon-user"]) {
    background: linear-gradient(135deg, rgba(99, 102, 241, 0.22), rgba(59, 130, 246, 0.14));
    border: 1px solid rgba(129, 140, 248, 0.35);
}

/* Primary & Secondary buttons */
.stButton > button[kind="primary"] {
    background: linear-gradient(135deg, #6366F1 0%, #0EA5E9 100%);
    color: #FFFFFF;
    border: none;
    border-radius: 11px;
    font-weight: 600;
    box-shadow: 0 6px 20px rgba(99, 102, 241, 0.35);
    transition: all 0.18s ease;
}

.stButton > button[kind="primary"]:hover {
    transform: translateY(-1px);
    box-shadow: 0 8px 26px rgba(14, 165, 233, 0.45);
}

.stButton > button[kind="secondary"],
.stLinkButton > a,
.stDownloadButton > button {
    background: rgba(30, 41, 59, 0.72);
    color: #E2E8F0;
    border: 1px solid rgba(148, 163, 184, 0.22);
    border-radius: 11px;
    font-weight: 500;
    transition: all 0.16s ease;
}

.stButton > button[kind="secondary"]:hover,
.stLinkButton > a:hover,
.stDownloadButton > button:hover {
    border-color: rgba(99, 102, 241, 0.65);
    background: rgba(99, 102, 241, 0.18);
    color: #FFFFFF;
}

/* Containers */
[data-testid="stVerticalBlockBorderWrapper"] {
    border-color: rgba(148, 163, 184, 0.16) !important;
    border-radius: 16px !important;
    background: rgba(11, 17, 32, 0.52);
}

.empty-preview-card {
    height: 620px;
    border-radius: 16px;
    border: 1px dashed rgba(99, 102, 241, 0.35);
    background:
        radial-gradient(circle at 50% 35%, rgba(99, 102, 241, 0.15), transparent 60%),
        rgba(15, 23, 42, 0.55);
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    text-align: center;
    padding: 32px;
    color: #CBD5E1;
}

.empty-preview-orb {
    width: 68px;
    height: 68px;
    border-radius: 20px;
    background: linear-gradient(135deg, rgba(99,102,241,0.35), rgba(6,182,212,0.35));
    border: 1px solid rgba(165, 180, 252, 0.45);
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 28px;
    margin-bottom: 18px;
    box-shadow: 0 0 32px rgba(99, 102, 241, 0.35);
}

.empty-preview-card h3 {
    margin: 0 0 10px 0;
    color: #F8FAFC;
    font-size: 1.25rem;
    font-weight: 700;
}

.empty-preview-card p {
    max-width: 440px;
    font-size: 0.92rem;
    line-height: 1.6;
    color: #94A3B8;
    margin: 0;
}
</style>
"""

st.markdown(AI_STUDIO_CSS, unsafe_allow_html=True)

# ---------------- CONSTANTS ---------------- #

PAGE_STUDIO = "✨ AI Studiya"
PAGE_ADMIN = "Admin panel"
BACKEND_TIMEOUT = 45.0
META_MARKER = "<<<META>>>"
META_END_MARKER = "<<<END_META>>>"

STATUS_OPTIONS = ["yangi", "bog'lanildi", "yakunlandi", "bekor qilindi"]
STATUS_LABELS = {
    "yangi": "Yangi",
    "bog'lanildi": "Bog‘lanildi",
    "yakunlandi": "Yakunlandi",
    "bekor qilindi": "Bekor qilindi",
}
UZ_TZ = timezone(timedelta(hours=5))

# ---------------- SYSTEM PROMPTS ---------------- #

CHAT_ARCHITECT_STREAM_PROMPT = """
Sen zamonaviy, samimiy va juda tajribali AI veb-arxitektor hamda UI/UX maslahatchisan.
Foydalanuvchi bilan oddiy, tabiiy o‘zbek tilida (lotin alifbosida) suhbatlashasan.

MUHIM SUHBAT QOIDALARI:
1. Foydalanuvchini uzun anketalar bilan CHARCHATMA:
   - Har bir javobing ixcham, aniq va jonli bo‘lsin.
   - Bir xabarda KO‘PI BILAN 1–2 ta eng muhim aniqlashtiruvchi savol ber.
   - Agar foydalanuvchi tafsilot bilmasa yoki "o‘zing eng yaxshisini tanla" desa, o‘sha sohaga mos kuchli nom, bo‘limlar, zamonaviy rang palitrasi va amaliy funksiyalarni o‘zing taklif qilib rejani pishir.
   - Foydalanuvchi aytmagan, lekin biznesiga foyda beradigan 2–3 ta yaxshiroq dizayn/funksiya variantini taklif qilib bor (masalan: narx kalkulyatori, savatcha, daraja testi, ko‘p sahifali menyu, ishonch raqamlari).
2. "Jonli brif" (brief) ni har xabarda boyitib bor:
   - Oldingi "Joriy brif" dagi foydali ma’lumotlarni saqlab qol, yangi kelishilgan tafsilotlarni qo‘sh yoki yangila.
3. MAVJUD SAYTNI KO‘RA OLISH:
   - Agar "Mavjud sayt: BOR" bo‘lsa, senga saytning haqiqiy tuzilmasi (sarlavhalar, bo‘limlar, forma, funksiyalar) beriladi.
   - Maslahat berganda umumiy gapirma — aynan shu saytdagi mavjud bo‘limlarga tayangan holda aniq taklif ber.
4. "action" NI ANIQ AJRATISH (3 ta holat):
   - "chat": Hali aniqlashtirish ketyapti yoki foydalanuvchi shunchaki maslahat / variant so‘rayapti ("yana nima qo‘shsak zo‘r bo‘ladi?", "qaysi rang yaxshiroq?").
   - "ready": Faqat YANGI sayt ("Mavjud sayt: YO'Q") uchun — asosiy talablar va uslub pishgan bo‘lsa, javobingda 3–4 qatorlik qisqa yakuniy rejani ko‘rsatib "Reja tayyor — pastdagi tugma bilan qurishni boshlaymizmi yoki yana nimadir qo‘shamizmi?" deb so‘ra.
   - "build":
     * Yangi saytda: FAQAT foydalanuvchi ochiqcha "qurib ber", "yarat", "boshla", "ketdik", "tayyorla", "ha, qurishni boshla" deganda YOKI birinchi xabardayoq to‘liq batafsil talab bilan darhol qurishni so‘raganda.
     * Mavjud saytda ("Mavjud sayt: BOR"): foydalanuvchi aniq o‘zgartirish/tahrir/qo‘shimcha so‘raganda ("rangini ko‘k qil", "savatcha qo‘sh", "dizaynni yanada premium qil", "narxlarni yangila") darhol "action": "build" qil va qisqa "Tushundim, hozir o‘zgartirishni kiritaman..." deb yoz.
5. "quick_options": Foydalanuvchi 1 bosishda javob berishi uchun 2–3 ta qisqa tugma matni (har biri 2–6 so‘z). Aniqlashtirish bosqichida albatta "O‘zing eng yaxshisini tanla" kabi oson variant ham bo‘lsin.

CHIQISH FORMATI (QAT’IY RIOYA QIL):
Avval foydalanuvchiga ko‘rinadigan tabiiy o‘zbekcha javobingni yoz (markdown bold va qisqa ro‘yxat ishlatish mumkin).
Keyin yangi qatordan AYNAN quyidagi belgi va JSON blokni qo‘sh (bundan keyin hech narsa yozma):

<<<META>>>
{
  "action": "chat",
  "quick_options": ["1-variantni tanlayman", "O‘zing eng yaxshisini tanla", "Savatcha ham qo‘sh"],
  "project_name": "Loyiha nomi (bo'lmasa bo'sh)",
  "project_slug": "lotincha-slug (bo'lmasa bo'sh)",
  "brief": {
    "loyiha_nomi": "Brend yoki loyiha nomi",
    "soha": "Biznes sohasi (masalan: Ingliz tili o‘quv markazi)",
    "uslub": "Rang palitrasi va vizual uslub",
    "bolimlar": ["Bosh ekran", "Xizmatlar/Kurslar", "Narxlar", "Ariza formasi"],
    "funksiyalar": ["Telegram ariza formasi", "FAQ"],
    "eslatmalar": "Mijozning maxsus talablari, narxlar, telefon, ish vaqti va h.k."
  },
  "build_brief": "action 'ready' yoki 'build' bo'lganda quruvchi uchun to'liq va aniq topshiriq"
}
<<<END_META>>>
"""

BUILDER_SYSTEM_PROMPT = """
Sen dunyo darajasidagi UI/UX dizayner va senior frontend muhandissan (Awwwards, Stripe, Linear, Apple darajasidagi estetikaga ega).
Senga mijoz bilan o‘tkazilgan suhbat, tasdiqlangan Jonli Brif va REAL backend API manzili (LEAD_API_URL) beriladi.

DIZAYN VA SIFAT QOIDALARI (ENG MUHIM):
1. Faqat BITTA to‘liq, mustaqil ishlaydigan HTML5 fayl qaytar (<!DOCTYPE html> dan </html> gacha).
2. Quyidagi zamonaviy kutubxonalarni <head> ichiga ula:
   - Tailwind CSS CDN: <script src="https://cdn.tailwindcss.com"></script>
   - Google Fonts: Plus Jakarta Sans va Inter shriftlari (body uchun Plus Jakarta Sans).
   - Lucide Icons: <script src="https://unpkg.com/lucide@latest"></script> (sahifa yuklanganda lucide.createIcons() chaqirilsin).
3. VIZUAL DARAJA:
   - Oddiy, zerikarli bloklar QILMA. Zamonaviy tipografiya, uyg‘un rang palitrasi (1 asosiy aksent + boy fon kontrastlari), shaffof sticky navbar (backdrop-blur), hero qismida chiroyli gradient nur/dekorativ vizual kartochka yoki interaktiv statistika bloki bo‘lsin.
   - Buzilib qoladigan tasodifiy tashqi rasm havolalaridan foydalanma — ularning o‘rniga chiroyli CSS gradientlar, glassmorphism UI kartochkalar, tiniq Lucide ikonkalari va zamonaviy geometrik SVG bezaklar ishlat.
   - Barcha kartochka va tugmalarda yumshoq hover animatsiyalar (transition-all duration-300 hover:-translate-y-1), toza soyalar va aniq iyerarxiya bo‘lsin.
   - Mobil va kompyuter ekranlarida mukammal ko‘rinsin (mobil menyu ham ishlasin).
4. INTERAKTIVLIK:
   - Agar suhbatda ko‘p sahifali ko‘rinish (tab/bo‘lim o‘tishlari), katalog filtri, savatcha (Cart), kalkulyator, til almashtirgich yoki FAQ kelishilgan bo‘lsa — hammasini haqiqiy vanilla JavaScript bilan to‘liq ishlaydigan qil.
   - Savatcha bo‘lsa: mahsulot qo‘shish/o‘chirish, miqdor (+/-), jami summani hisoblash va buyurtma berishda savatcha tarkibini avtomatik ravishda ariza formasining `note` maydoniga qo‘shib yuborish ishlasin.
   - Hech qachon alert(), confirm() yoki prompt() ishlatma — chiroyli toast/xabar oynasi ko‘rsat.
   - localStorage ishlatsang, albatta try/catch ichiga ol.
5. REAL ARIZA / BUYURTMA FORMASI (MAJBURIY):
   - Formada kamida Ism va Telefon (+998) hamda Izoh maydonlari bo‘lsin.
   - Forma yuborilganda ko‘rsatilgan LEAD_API_URL manziliga haqiqiy POST fetch() yubor:
     fetch(LEAD_API_URL, {
       method: "POST",
       headers: { "Content-Type": "application/json" },
       body: JSON.stringify({
         customer_name: ismQiymati,
         phone: telefonQiymati,
         note: izohYokiSavatchaQiymati
       })
     })
   - Yuborishdan oldin ism bo‘sh emasligini va telefon kamida 7 belgidan iboratligini tekshir.
   - Yuborish paytida tugmani vaqtincha bloklab "Yuborilmoqda..." ko‘rsat.
   - Javob ok (res.ok && data.ok) bo‘lsa chiroyli muvaffaqiyat xabari chiqarib formani (va bo‘lsa savatchani) tozala; xato bo‘lsa tushunarli xato matnini ko‘rsat.
6. Barcha matnlar tabiiy, xatosiz o‘zbek tilida (lotin alifbosida) bo‘lsin.
7. Sifatli va boy bo‘lishi uchun 300–520 qator atrofida toza, tartibli HTML/CSS/JS yoz.
8. Faqat tayyor HTML kod qaytar, koddan oldin yoki keyin hech qanday tushuntirish yozma.
"""

EDITOR_SYSTEM_PROMPT = """
Sen senior UI/UX dizayner va frontend muhandissan.
Senga mavjud HTML fayl kodi, Jonli Brif, backend LEAD_API_URL manzili va foydalanuvchining yangi o‘zgartirish/takomillashtirish topshirig‘i beriladi.

Vazifang:
- Mavjud ishlayotgan funksiyalar va yaxshi qismlarni buzmagan holda so‘ralgan o‘zgartirishlarni yuqori sifatda bajar.
- Dizaynni yaxshilash so‘ralganda zamonaviy shrift (Plus Jakarta Sans), Lucide ikonkalari, yumshoq gradientlar, glassmorphism va mikro-animatsiyalar bilan sahifani yanada jozibador qil.
- Formalardagi LEAD_API_URL ga ketadigan POST fetch() so‘rovini ({ customer_name, phone, note }) ALBATTA saqlab qol.
- alert()/confirm()/prompt() ishlatma; localStorage bo‘lsa try/catch ichida bo‘lsin; lucide.createIcons() chaqirilsin.
- Yangilangan TO‘LIQ HTML5 faylni (<!DOCTYPE html> dan </html> gacha) qaytar.
- Koddan tashqari hech qanday izoh yozma.
"""

# ---------------- HTML STRUCTURE ANALYZER ---------------- #


class _HTMLStructureParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.title_parts = []
        self.headings = []
        self.nav_links = []
        self.buttons = []
        self.forms_count = 0
        self.inputs_count = 0
        self._in_title = False
        self._heading_tag = None
        self._heading_buf = []
        self._nav_depth = 0
        self._in_nav_a = False
        self._nav_a_buf = []
        self._in_button = False
        self._btn_buf = []

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t == "title":
            self._in_title = True
        elif t in ("h1", "h2", "h3"):
            self._heading_tag = t
            self._heading_buf = []
        elif t == "nav":
            self._nav_depth += 1
        elif t == "a" and self._nav_depth > 0:
            self._in_nav_a = True
            self._nav_a_buf = []
        elif t == "button":
            self._in_button = True
            self._btn_buf = []
        elif t == "form":
            self.forms_count += 1
        elif t in ("input", "textarea", "select"):
            self.inputs_count += 1

    def handle_endtag(self, tag):
        t = tag.lower()
        if t == "title":
            self._in_title = False
        elif t == self._heading_tag:
            text = re.sub(r"\s+", " ", "".join(self._heading_buf)).strip()
            if text and len(self.headings) < 16:
                self.headings.append(f"{t.upper()}: {text[:90]}")
            self._heading_tag = None
            self._heading_buf = []
        elif t == "nav" and self._nav_depth > 0:
            self._nav_depth -= 1
        elif t == "a" and self._in_nav_a:
            text = re.sub(r"\s+", " ", "".join(self._nav_a_buf)).strip()
            if text and len(self.nav_links) < 10 and text not in self.nav_links:
                self.nav_links.append(text[:40])
            self._in_nav_a = False
            self._nav_a_buf = []
        elif t == "button" and self._in_button:
            text = re.sub(r"\s+", " ", "".join(self._btn_buf)).strip()
            if text and len(self.buttons) < 10 and text not in self.buttons:
                self.buttons.append(text[:45])
            self._in_button = False
            self._btn_buf = []

    def handle_data(self, data):
        if self._in_title:
            self.title_parts.append(data)
        if self._heading_tag:
            self._heading_buf.append(data)
        if self._in_nav_a:
            self._nav_a_buf.append(data)
        if self._in_button:
            self._btn_buf.append(data)


def analyze_html_structure(html_code: str) -> dict:
    if not html_code or not html_code.strip():
        return {
            "title": "",
            "headings": [],
            "clean_headings": [],
            "nav_links": [],
            "features": [],
            "has_form": False,
            "has_lead_api": False,
            "lines_count": 0,
            "summary_text": "",
        }

    parser = _HTMLStructureParser()
    try:
        parser.feed(html_code)
    except Exception:
        pass

    lower = html_code.lower()
    title = re.sub(r"\s+", " ", "".join(parser.title_parts)).strip()
    has_lead_api = bool(re.search(r"/api/leads/", html_code, flags=re.IGNORECASE))
    has_form = parser.forms_count > 0 or ("<form" in lower)

    features = []
    if has_form and has_lead_api:
        features.append("Real ariza formasi (API ulangan)")
    elif has_form:
        features.append("Ariza formasi (API tekshirish kerak)")
    if any(k in lower for k in ("savatcha", "cart", "addtocart", "savat")):
        features.append("Savatcha (Cart)")
    if any(k in lower for k in ("faq", "accordion", "<details")):
        features.append("FAQ bo‘limi")
    if any(k in lower for k in ("kalkulyator", "calculator", "hisobla")):
        features.append("Narx kalkulyatori")
    if any(k in lower for k in ("modal", "popup", "openmodal")):
        features.append("Modal oyna")
    if any(k in lower for k in ("filter", "filtr", "category", "kategoriya")):
        features.append("Katalog filtri")
    if "lucide" in lower:
        features.append("Lucide ikonkalar")

    theme_hint = (
        "Qorong‘i (Dark) uslub"
        if any(k in lower for k in ("bg-slate-9", "bg-gray-9", "bg-zinc-9", "bg-neutral-9", "bg-[#0"))
        else "Yorqin (Light) uslub"
    )

    clean_headings = [re.sub(r"^H[1-3]:\s*", "", h) for h in parser.headings]
    lines_count = len(html_code.splitlines())

    summary_lines = [
        f"- Sahifa sarlavhasi (<title>): {title or 'nomlanmagan'}",
        f"- Taxminiy fon uslubi: {theme_hint} ({lines_count} qator kod)",
        f"- Navigatsiya menyusi: {', '.join(parser.nav_links) if parser.nav_links else 'aniqlanmadi'}",
        f"- Asosiy sarlavha va bo‘limlar: {' | '.join(parser.headings[:12]) if parser.headings else 'aniqlanmadi'}",
        f"- Asosiy tugmalar: {', '.join(parser.buttons[:8]) if parser.buttons else 'aniqlanmadi'}",
        f"- Aniqlangan funksiyalar: {', '.join(features) if features else 'oddiy statik sahifa'}",
        f"- Forma holati: formalar={parser.forms_count}, maydonlar={parser.inputs_count}, LEAD_API ulangan={'HA' if has_lead_api else 'YOQ'}",
    ]

    return {
        "title": title,
        "headings": parser.headings,
        "clean_headings": clean_headings,
        "nav_links": parser.nav_links,
        "features": features,
        "has_form": has_form,
        "has_lead_api": has_lead_api,
        "lines_count": lines_count,
        "summary_text": "\n".join(summary_lines),
    }


# ---------------- HELPERS ---------------- #


def empty_live_brief() -> dict:
    return {
        "loyiha_nomi": "",
        "soha": "",
        "uslub": "",
        "bolimlar": [],
        "funksiyalar": [],
        "eslatmalar": "",
    }


def brief_has_data(brief: dict) -> bool:
    if not isinstance(brief, dict):
        return False
    for key in ("loyiha_nomi", "soha", "uslub", "eslatmalar"):
        if str(brief.get(key, "")).strip():
            return True
    for key in ("bolimlar", "funksiyalar"):
        if isinstance(brief.get(key), list) and len(brief[key]) > 0:
            return True
    return False


def merge_live_brief(current: dict, incoming: dict) -> dict:
    merged = empty_live_brief()
    if isinstance(current, dict):
        for k in merged:
            merged[k] = current.get(k, merged[k])
    if not isinstance(incoming, dict):
        return merged

    for key in ("loyiha_nomi", "soha", "uslub", "eslatmalar"):
        val = str(incoming.get(key, "") or "").strip()
        if val:
            merged[key] = val

    for key in ("bolimlar", "funksiyalar"):
        raw_list = incoming.get(key)
        if isinstance(raw_list, list):
            cleaned = [str(x).strip() for x in raw_list if str(x).strip()]
            if cleaned:
                merged[key] = cleaned[:10]

    return merged


def format_brief_for_prompt(brief: dict) -> str:
    if not brief_has_data(brief):
        return "Hali shakllanmagan."
    parts = []
    if brief.get("loyiha_nomi"):
        parts.append(f"- Loyiha nomi: {brief['loyiha_nomi']}")
    if brief.get("soha"):
        parts.append(f"- Soha: {brief['soha']}")
    if brief.get("uslub"):
        parts.append(f"- Dizayn va rang uslubi: {brief['uslub']}")
    if brief.get("bolimlar"):
        parts.append(f"- Bo‘limlar: {', '.join(brief['bolimlar'])}")
    if brief.get("funksiyalar"):
        parts.append(f"- Funksiyalar: {', '.join(brief['funksiyalar'])}")
    if brief.get("eslatmalar"):
        parts.append(f"- Muhim tafsilotlar: {brief['eslatmalar']}")
    return "\n".join(parts)


def get_secret(name: str, default: str = "") -> str:
    val = os.getenv(name, "").strip()
    if val:
        return val
    try:
        if name in st.secrets:
            return str(st.secrets[name]).strip()
    except Exception:
        pass
    return default


def admin_headers(admin_api_key: str) -> dict:
    key = (admin_api_key or "").strip()
    return {"X-Admin-Key": key} if key else {}


def check_backend_response(resp: httpx.Response, action_label: str):
    if resp.status_code == 401:
        raise RuntimeError(
            "Admin kaliti noto‘g‘ri yoki kiritilmagan (401). Chap paneldagi «Sozlamalar» bo‘limini tekshiring."
        )
    if resp.status_code != 200:
        raise RuntimeError(f"{action_label} ({resp.status_code}): {resp.text}")


def make_slug(text: str) -> str:
    cleaned = text.lower().strip()
    for ch in ("o‘", "o'", "oʻ", "o`"):
        cleaned = cleaned.replace(ch, "o")
    for ch in ("g‘", "g'", "gʻ", "g`"):
        cleaned = cleaned.replace(ch, "g")
    cleaned = re.sub(r"[^a-z0-9]+", "-", cleaned).strip("-")
    return cleaned[:45] or "yangi-loyiha"


def build_site_url(backend_url: str, slug: str, server_site_url: str = "") -> str:
    base = backend_url.strip().rstrip("/")
    if server_site_url and server_site_url.startswith("/"):
        return f"{base}{server_site_url}"
    return f"{base}/sites/{slug}"


def build_lead_url(backend_url: str, slug: str, server_lead_endpoint: str = "") -> str:
    base = backend_url.strip().rstrip("/")
    if server_lead_endpoint and server_lead_endpoint.startswith("/"):
        return f"{base}{server_lead_endpoint}"
    return f"{base}/api/leads/{slug}"


def format_dt(raw: str) -> str:
    if not raw:
        return "-"
    text = str(raw).strip()
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            dt = dt.astimezone(UZ_TZ)
        return dt.strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return text.replace("T", " ")[:16]


def format_status(value: str) -> str:
    key = (value or "").strip().lower()
    return STATUS_LABELS.get(key, value or "-")


def build_csv_bytes(leads: list[dict]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["ID", "Loyiha", "Ism", "Telefon", "Izoh", "Holat", "Sana (UTC+5)"])
    for lead in leads:
        writer.writerow(
            [
                lead.get("id", ""),
                lead.get("project_slug", ""),
                lead.get("customer_name", ""),
                lead.get("phone", ""),
                lead.get("note", ""),
                lead.get("status", ""),
                format_dt(lead.get("created_at", "")),
            ]
        )
    return buf.getvalue().encode("utf-8-sig")


def parse_streamed_architect_output(full_text: str) -> tuple[str, dict]:
    default_meta = {
        "action": "chat",
        "quick_options": ["O‘zing eng yaxshisini tanla", "Shu reja bo‘yicha yarat"],
        "project_name": "",
        "project_slug": "",
        "brief": {},
        "build_brief": "",
    }
    if META_MARKER not in full_text:
        return full_text.strip(), default_meta

    visible_part, meta_part = full_text.split(META_MARKER, 1)
    if META_END_MARKER in meta_part:
        meta_part = meta_part.split(META_END_MARKER, 1)[0]

    cleaned = meta_part.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)

    parsed_meta = {}
    try:
        parsed_meta = json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if match:
            try:
                parsed_meta = json.loads(match.group(0))
            except json.JSONDecodeError:
                parsed_meta = {}

    if not isinstance(parsed_meta, dict):
        parsed_meta = {}

    result = dict(default_meta)
    result.update(parsed_meta)
    return visible_part.strip(), result


def extract_html(raw_text: str) -> str:
    text = raw_text.strip()
    fence = re.search(r"```(?:html)?\s*(.*?)\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    if fence:
        text = fence.group(1).strip()
    doc_start = re.search(r"<!DOCTYPE html|<html", text, flags=re.IGNORECASE)
    if doc_start:
        text = text[doc_start.start():]
    doc_end = text.lower().rfind("</html>")
    if doc_end != -1:
        text = text[: doc_end + len("</html>")]
    return text.strip()


def format_chat_transcript(messages: list[dict], limit: int = 16) -> str:
    lines = []
    for msg in messages[-limit:]:
        role = "Foydalanuvchi" if msg.get("role") == "user" else "AI Arxitektor"
        content = str(msg.get("content", "")).strip()
        if content:
            lines.append(f"{role}: {content}")
    return "\n\n".join(lines)


def _visible_before_marker(buffer_text: str) -> tuple[str, bool]:
    if META_MARKER in buffer_text:
        return buffer_text.split(META_MARKER, 1)[0].rstrip(), True
    max_check = min(len(META_MARKER) - 1, len(buffer_text))
    hold = 0
    for k in range(max_check, 0, -1):
        if buffer_text.endswith(META_MARKER[:k]):
            hold = k
            break
    visible = buffer_text[:-hold] if hold else buffer_text
    return visible, False


def call_gemini_architect_stream(
    api_key: str,
    model_name: str,
    system_prompt: str,
    user_prompt: str,
    temperature: float = 0.55,
    retries: int = 2,
    on_update=None,
) -> tuple[str, dict]:
    models = [m.strip() for m in model_name.split(",") if m.strip()]
    if not models:
        raise ValueError("Model nomi kiritilmagan.")

    client = genai.Client(api_key=api_key)
    config = types.GenerateContentConfig(
        system_instruction=system_prompt,
        temperature=temperature,
    )

    last_error = None
    for current_model in models:
        for attempt in range(retries):
            try:
                parts = []
                last_render = 0.0
                meta_started = False

                stream = client.models.generate_content_stream(
                    model=current_model,
                    contents=user_prompt,
                    config=config,
                )
                for chunk in stream:
                    try:
                        chunk_text = chunk.text or ""
                    except Exception:
                        chunk_text = ""
                    if not chunk_text:
                        continue

                    parts.append(chunk_text)
                    buf = "".join(parts)
                    visible, in_meta = _visible_before_marker(buf)

                    now = time.time()
                    if on_update:
                        if in_meta and not meta_started:
                            meta_started = True
                            on_update(visible, True)
                        elif not in_meta and (now - last_render >= 0.06):
                            last_render = now
                            on_update(visible, False)

                full_text = "".join(parts)
                if not full_text.strip():
                    raise ValueError("Model bo‘sh javob qaytardi.")

                reply_text, meta = parse_streamed_architect_output(full_text)
                if on_update:
                    on_update(reply_text, True)
                return reply_text, meta
            except Exception as exc:
                last_error = exc
                err_text = str(exc)
                is_temporary = any(
                    code in err_text
                    for code in ("503", "UNAVAILABLE", "429", "RESOURCE_EXHAUSTED")
                )
                is_not_found = "404" in err_text or "NOT_FOUND" in err_text

                if is_temporary and attempt < retries - 1:
                    time.sleep(2)
                    continue
                if is_temporary or is_not_found:
                    break
                raise

    raise last_error


def call_gemini_stream(
    api_key: str,
    model_name: str,
    system_prompt: str,
    user_prompt: str,
    temperature: float = 0.45,
    retries: int = 2,
    on_progress=None,
) -> str:
    models = [m.strip() for m in model_name.split(",") if m.strip()]
    if not models:
        raise ValueError("Model nomi kiritilmagan.")

    client = genai.Client(api_key=api_key)
    config = types.GenerateContentConfig(
        system_instruction=system_prompt,
        temperature=temperature,
    )

    last_error = None
    for current_model in models:
        for attempt in range(retries):
            try:
                if on_progress:
                    on_progress(f"✨ {current_model} bilan dizayn va kod yozilmoqda...")
                parts = []
                total_chars = 0
                start = time.time()
                last_ui_update = start

                stream = client.models.generate_content_stream(
                    model=current_model,
                    contents=user_prompt,
                    config=config,
                )
                for chunk in stream:
                    try:
                        chunk_text = chunk.text or ""
                    except Exception:
                        chunk_text = ""

                    if chunk_text:
                        parts.append(chunk_text)
                        total_chars += len(chunk_text)
                        now = time.time()
                        if on_progress and (
                            total_chars == len(chunk_text) or now - last_ui_update >= 0.35
                        ):
                            last_ui_update = now
                            elapsed = int(now - start)
                            on_progress(
                                f"✨ Sayt qurilmoqda... {total_chars} belgi yozildi ({elapsed} s)"
                            )

                full_text = "".join(parts)
                if not full_text.strip():
                    raise ValueError("Model bo‘sh javob qaytardi.")
                return full_text
            except Exception as exc:
                last_error = exc
                err_text = str(exc)
                is_temporary = any(
                    code in err_text
                    for code in ("503", "UNAVAILABLE", "429", "RESOURCE_EXHAUSTED")
                )
                is_not_found = "404" in err_text or "NOT_FOUND" in err_text

                if is_temporary and attempt < retries - 1:
                    if on_progress:
                        on_progress(
                            f"Model vaqtincha band ({current_model}), 2 soniyadan keyin qayta urinilmoqda..."
                        )
                    time.sleep(2)
                    continue
                if is_temporary or is_not_found:
                    if on_progress:
                        on_progress(f"{current_model} ishlamadi, keyingi model tekshirilmoqda...")
                    break
                raise

    raise last_error


# ---------------- BACKEND API CALLS ---------------- #


def save_project_to_backend(
    backend_url: str,
    admin_api_key: str,
    slug: str,
    name: str,
    telegram_chat_id: str,
    html_code: str,
) -> dict:
    url = f"{backend_url.strip().rstrip('/')}/api/projects"
    payload = {
        "slug": slug,
        "name": name,
        "telegram_chat_id": telegram_chat_id.strip() or None,
        "html_code": html_code,
    }
    with httpx.Client(timeout=BACKEND_TIMEOUT) as client:
        resp = client.post(url, json=payload, headers=admin_headers(admin_api_key))
    check_backend_response(resp, "Server xatosi")
    return resp.json()


def fetch_projects(backend_url: str, admin_api_key: str) -> list[dict]:
    url = f"{backend_url.strip().rstrip('/')}/api/projects"
    with httpx.Client(timeout=BACKEND_TIMEOUT) as client:
        resp = client.get(url, headers=admin_headers(admin_api_key))
    check_backend_response(resp, "Loyihalarni o‘qishda xato")
    data = resp.json()
    return data.get("projects", []) if isinstance(data, dict) else []


def fetch_project_detail(backend_url: str, admin_api_key: str, slug: str) -> dict:
    url = f"{backend_url.strip().rstrip('/')}/api/projects/{slug}"
    with httpx.Client(timeout=BACKEND_TIMEOUT) as client:
        resp = client.get(url, headers=admin_headers(admin_api_key))
    check_backend_response(resp, "Loyihani olishda xato")
    return resp.json()


def fetch_leads(backend_url: str, admin_api_key: str) -> list[dict]:
    url = f"{backend_url.strip().rstrip('/')}/api/leads"
    with httpx.Client(timeout=BACKEND_TIMEOUT) as client:
        resp = client.get(url, headers=admin_headers(admin_api_key))
    check_backend_response(resp, "Arizalarni o‘qishda xato")
    data = resp.json()
    return data.get("leads", []) if isinstance(data, dict) else []


def patch_lead_status(
    backend_url: str, admin_api_key: str, lead_id: str, new_status: str
) -> dict:
    url = f"{backend_url.strip().rstrip('/')}/api/leads/{lead_id}"
    with httpx.Client(timeout=BACKEND_TIMEOUT) as client:
        resp = client.patch(
            url,
            json={"status": new_status},
            headers=admin_headers(admin_api_key),
        )
    check_backend_response(resp, "Holatni yangilashda xato")
    return resp.json()


def refresh_admin_data(backend_url: str, admin_api_key: str):
    if not admin_api_key.strip():
        st.session_state.admin_projects = []
        st.session_state.admin_leads = []
        st.session_state.admin_error = (
            "Chap paneldagi «Sozlamalar → Admin API kaliti» maydoniga kalitingizni kiriting."
        )
        st.session_state.admin_loaded = True
        return

    try:
        st.session_state.admin_projects = fetch_projects(backend_url, admin_api_key)
        st.session_state.admin_leads = fetch_leads(backend_url, admin_api_key)
        st.session_state.admin_error = ""
    except httpx.ConnectError:
        st.session_state.admin_error = (
            "Backend serverga ulanib bo‘lmadi. Server URL to‘g‘riligini tekshiring."
        )
    except Exception as exc:
        st.session_state.admin_error = f"Ma’lumotlarni yuklashda xatolik: {exc}"
    st.session_state.admin_loaded = True


# ---------------- SESSION STATE ---------------- #


def default_welcome_messages() -> list[dict]:
    return [
        {
            "role": "assistant",
            "content": (
                "Salom! Men sizning **AI Veb-Arxitektoringizman**.\n\n"
                "Qanday sayt kerakligini qisqacha yozing — men 1–2 ta qisqa savol bilan rejani pishirib, "
                "**kuchliroq dizayn va funksiya variantlarini** taklif qilaman. Siz tasdiqlashingiz bilan "
                "saytni qurib beraman."
            ),
            "options": [
                "O‘quv markazi uchun sayt",
                "Onlayn do‘kon (savatcha bilan)",
                "Stomatologiya / klinika sayti",
            ],
        }
    ]


def init_state():
    defaults = {
        "chat_messages": default_welcome_messages(),
        "live_brief": empty_live_brief(),
        "ready_to_build": False,
        "ready_brief": "",
        "pending_prompt": None,
        "force_build_now": False,
        "force_build_brief": "",
        "generated_html": "",
        "html_versions": [],
        "project_slug": "",
        "project_name": "",
        "site_url": "",
        "lead_url": "",
        "site_saved": False,
        "status_msg": None,
        "active_page": PAGE_STUDIO,
        "pending_page": None,
        "tg_chat_id": get_secret("TELEGRAM_CHAT_ID", ""),
        "pending_tg_chat_id": None,
        "admin_loaded": False,
        "admin_config_sig": "",
        "admin_projects": [],
        "admin_leads": [],
        "admin_error": "",
        "admin_notice": "",
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def reset_project():
    st.session_state.chat_messages = default_welcome_messages()
    st.session_state.live_brief = empty_live_brief()
    st.session_state.ready_to_build = False
    st.session_state.ready_brief = ""
    st.session_state.pending_prompt = None
    st.session_state.force_build_now = False
    st.session_state.force_build_brief = ""
    st.session_state.generated_html = ""
    st.session_state.html_versions = []
    st.session_state.project_slug = ""
    st.session_state.project_name = ""
    st.session_state.site_url = ""
    st.session_state.lead_url = ""
    st.session_state.site_saved = False
    st.session_state.status_msg = None
    st.session_state.pending_page = PAGE_STUDIO


def run_build_or_edit(
    api_key: str,
    model_name: str,
    backend_url: str,
    admin_api_key: str,
    telegram_chat_id: str,
    build_brief: str,
    progress_box,
):
    brief = st.session_state.live_brief
    project_name = (
        st.session_state.project_name.strip()
        or str(brief.get("loyiha_nomi", "")).strip()
        or "Yangi loyiha"
    )
    slug = make_slug(st.session_state.project_slug or project_name)
    site_url = build_site_url(backend_url, slug)
    lead_url = build_lead_url(backend_url, slug)
    transcript = format_chat_transcript(st.session_state.chat_messages, limit=18)
    brief_text = format_brief_for_prompt(brief)

    is_edit = bool(st.session_state.generated_html.strip())

    if is_edit:
        sys_prompt = EDITOR_SYSTEM_PROMPT
        usr_prompt = (
            f"LEAD_API_URL: {lead_url}\n"
            f"Loyiha nomi: {project_name}\n\n"
            f"Tasdiqlangan Jonli Brif:\n{brief_text}\n\n"
            f"Yangi o‘zgartirish topshirig‘i:\n{build_brief}\n\n"
            f"Oxirgi suhbat konteksti:\n{transcript}\n\n"
            f"Mavjud HTML kod:\n{st.session_state.generated_html}"
        )
        temp = 0.35
    else:
        sys_prompt = BUILDER_SYSTEM_PROMPT
        usr_prompt = (
            f"Loyiha nomi: {project_name}\n"
            f"LEAD_API_URL: {lead_url}\n\n"
            f"Tasdiqlangan Jonli Brif:\n{brief_text}\n\n"
            f"Yakuniy dizayn va texnik topshiriq:\n{build_brief}\n\n"
            f"Mijoz bilan to‘liq suhbat tarixi:\n{transcript}\n"
        )
        temp = 0.5

    raw_html = call_gemini_stream(
        api_key=api_key,
        model_name=model_name,
        system_prompt=sys_prompt,
        user_prompt=usr_prompt,
        temperature=temp,
        retries=2,
        on_progress=lambda msg: progress_box.info(msg),
    )
    clean_html = extract_html(raw_html)
    st.session_state.generated_html = clean_html
    st.session_state.html_versions.append(clean_html)
    st.session_state.project_slug = slug
    st.session_state.project_name = project_name
    st.session_state.site_url = site_url
    st.session_state.lead_url = lead_url
    st.session_state.site_saved = False
    st.session_state.ready_to_build = False
    st.session_state.ready_brief = ""

    # Yaratilgan/yangilangan HTML dan brifni ham yangilab qo'yish
    parsed_struct = analyze_html_structure(clean_html)
    st.session_state.live_brief = merge_live_brief(
        st.session_state.live_brief,
        {
            "loyiha_nomi": project_name,
            "bolimlar": parsed_struct["clean_headings"][:7] if parsed_struct["clean_headings"] else [],
            "funksiyalar": parsed_struct["features"],
        },
    )

    progress_box.info("✨ Tayyor sayt server va Supabase bazaga saqlanmoqda...")
    try:
        saved = save_project_to_backend(
            backend_url=backend_url,
            admin_api_key=admin_api_key,
            slug=slug,
            name=project_name,
            telegram_chat_id=telegram_chat_id,
            html_code=clean_html,
        )
        saved_slug = saved.get("slug", slug)
        st.session_state.project_slug = saved_slug
        st.session_state.site_url = build_site_url(
            backend_url, saved_slug, saved.get("site_url", "")
        )
        st.session_state.lead_url = build_lead_url(
            backend_url, saved_slug, saved.get("lead_endpoint", "")
        )
        st.session_state.site_saved = True
        st.session_state.admin_loaded = False
        st.session_state.status_msg = (
            "success",
            f"Sayt tayyor va jonli havolaga saqlandi: `{st.session_state.site_url}`",
        )
    except Exception as save_exc:
        st.session_state.status_msg = (
            "warning",
            f"Sayt yaratildi, lekin bazaga saqlanmadi: {save_exc}",
        )

    action_word = "yangilandi" if is_edit else "yaratildi"
    form_note = (
        "Ariza formasi backendga ulandi."
        if parsed_struct["has_lead_api"]
        else "Diqqat: formada API ulanishini tekshirib olish kerak."
    )
    st.session_state.chat_messages.append(
        {
            "role": "assistant",
            "content": (
                f"**{project_name}** sayti muvaffaqiyatli {action_word}! {form_note}\n\n"
                "O‘ng tomonda jonli ko‘rinishni tekshiring — yana nimani yaxshilaymiz?"
            ),
            "options": [
                "Dizaynni yanada premium qil",
                "Yana nima qo‘shsak zo‘r bo‘ladi?",
                "Rang palitrasini o‘zgartir",
            ],
        }
    )


init_state()

if st.session_state.pending_page is not None:
    st.session_state.active_page = st.session_state.pending_page
    st.session_state.pending_page = None

if st.session_state.pending_tg_chat_id is not None:
    st.session_state.tg_chat_id = st.session_state.pending_tg_chat_id
    st.session_state.pending_tg_chat_id = None

# ---------------- SIDEBAR ---------------- #

with st.sidebar:
    st.markdown("### ✨ AI Studio Sozlamalari")
    if st.button("+ Yangi sayt boshlash", type="primary", use_container_width=True):
        reset_project()
        st.rerun()

    st.divider()
    with st.expander("API va server sozlamalari", expanded=False):
        api_key = st.text_input(
            "Gemini API kaliti",
            value=get_secret("GEMINI_API_KEY", ""),
            type="password",
        )
        model_name = st.text_input(
            "Model nomi",
            value="gemini-3.5-flash-lite",
            help="Zaxira modellarni vergul bilan yozish mumkin.",
        )
        backend_url = st.text_input(
            "Backend server URL",
            value=get_secret("BACKEND_URL", "http://localhost:8000"),
        )
        admin_api_key = st.text_input(
            "Admin API kaliti",
            value=get_secret("ADMIN_API_KEY", ""),
            type="password",
        )

    telegram_chat_id = st.text_input(
        "Telegram chat_id",
        key="tg_chat_id",
        placeholder="Masalan: 123456789",
        help="Yangi arizalar boradigan Telegram ID.",
    )
    st.caption(
        "Suhbat davomida Jonli Brif va loyiha slug avtomatik to‘ldiriladi; xohlasangiz o‘ng panelda tahrirlashingiz mumkin."
    )

# ---------------- TOP BAR ---------------- #

project_badge = (
    f"Faol loyiha: {st.session_state.project_name}"
    if st.session_state.project_name
    else "Yangi suhbat rejimi"
)

st.markdown(
    f"""
    <div class="ai-hero-bar">
        <div class="ai-brand">
            <div class="ai-logo-badge">✨</div>
            <div>
                <div class="ai-title">AI Web Studio</div>
                <div class="ai-subtitle">Sun’iy intellekt bilan suhbatlashib zamonaviy saytlar yarating</div>
            </div>
        </div>
        <div class="ai-status-pill">{html.escape(project_badge)}</div>
    </div>
    """,
    unsafe_allow_html=True,
)

nav_col, new_col = st.columns([4.2, 1.0])
with nav_col:
    active_page = st.radio(
        "Bo‘lim",
        [PAGE_STUDIO, PAGE_ADMIN],
        key="active_page",
        horizontal=True,
        label_visibility="collapsed",
    )
with new_col:
    if st.button("+ Yangi loyiha", use_container_width=True):
        reset_project()
        st.rerun()

# ---------------- PAGE 1: AI STUDIO ---------------- #

if active_page == PAGE_STUDIO:
    if st.session_state.status_msg:
        level, msg = st.session_state.status_msg
        if level == "success":
            st.success(msg)
        elif level == "warning":
            st.warning(msg)
        else:
            st.info(msg)

    # Joriy HTML tuzilmasini tayyorlab qo'yish
    site_struct = analyze_html_structure(st.session_state.generated_html)

    col_left, col_right = st.columns([1.02, 1.3], gap="large")

    # ---- LEFT: STREAMING AI ARCHITECT + LIVE BRIEF ---- #
    with col_left:
        st.markdown('<div class="panel-heading">✨ AI Arxitektor bilan suhbat</div>', unsafe_allow_html=True)

        # 2-yaxshilanish: AI tushungan reja (Jonli Brif)
        brief = st.session_state.live_brief
        if brief_has_data(brief):
            brief_title = f"📋 AI tushungan reja — {brief.get('loyiha_nomi') or 'Yangi loyiha'}"
            with st.expander(brief_title, expanded=not bool(st.session_state.generated_html)):
                b_lines = []
                if brief.get("soha"):
                    b_lines.append(f"**Soha:** {brief['soha']}")
                if brief.get("uslub"):
                    b_lines.append(f"**Uslub:** {brief['uslub']}")
                if brief.get("eslatmalar"):
                    b_lines.append(f"**Tafsilotlar:** {brief['eslatmalar']}")
                if b_lines:
                    st.markdown("  \n".join(b_lines))

                chips_html = []
                for sec in brief.get("bolimlar", [])[:8]:
                    chips_html.append(f'<span class="brief-chip">{html.escape(sec)}</span>')
                for feat in brief.get("funksiyalar", [])[:6]:
                    chips_html.append(
                        f'<span class="brief-chip brief-chip-cyan">{html.escape(feat)}</span>'
                    )
                if chips_html:
                    st.markdown(
                        f'<div class="brief-chip-wrap">{"".join(chips_html)}</div>',
                        unsafe_allow_html=True,
                    )

        # Kiruvchi xabarni chat oynasi chizilishidan oldin olib qo'yish (jonli stream ichkarida ko'rinishi uchun)
        incoming_prompt = None
        if st.session_state.pending_prompt:
            incoming_prompt = st.session_state.pending_prompt
            st.session_state.pending_prompt = None

        if incoming_prompt and api_key:
            st.session_state.chat_messages.append(
                {"role": "user", "content": incoming_prompt, "options": []}
            )

        chat_height = 460 if brief_has_data(brief) else 530
        chat_box = st.container(height=chat_height, border=True)

        should_rerun = False
        pending_build_brief = None
        stream_error = None

        with chat_box:
            for msg in st.session_state.chat_messages:
                role = msg.get("role", "assistant")
                avatar = "✨" if role == "assistant" else "👤"
                with st.chat_message(role, avatar=avatar):
                    st.markdown(msg.get("content", ""))

            # 1-yaxshilanish: Jonli harfma-harf yozish (Streaming)
            if incoming_prompt:
                if not api_key:
                    stream_error = "Chap menyudagi «Sozlamalar» bo‘limiga Gemini API kalitini kiriting."
                else:
                    transcript = format_chat_transcript(st.session_state.chat_messages, limit=16)
                    has_site = bool(st.session_state.generated_html.strip())
                    site_state = "BOR" if has_site else "YO'Q"
                    struct_block = (
                        f"Mavjud saytning haqiqiy tuzilmasi:\n{site_struct['summary_text']}\n\n"
                        if has_site
                        else ""
                    )
                    architect_input = (
                        f"Mavjud sayt: {site_state}\n"
                        f"Joriy loyiha nomi: {st.session_state.project_name or 'hali aniqlanmagan'}\n"
                        f"Joriy slug: {st.session_state.project_slug or 'hali aniqlanmagan'}\n\n"
                        f"Joriy Jonli Brif:\n{format_brief_for_prompt(st.session_state.live_brief)}\n\n"
                        f"{struct_block}"
                        f"Suhbat tarixi:\n{transcript}"
                    )

                    with st.chat_message("assistant", avatar="✨"):
                        stream_placeholder = st.empty()
                        stream_placeholder.markdown("✨ *Fikrlamoqda...*")
                        try:
                            def _on_stream_update(visible_text: str, meta_mode: bool):
                                if visible_text:
                                    cursor = "" if meta_mode else " ▌"
                                    stream_placeholder.markdown(visible_text + cursor)

                            reply_text, parsed = call_gemini_architect_stream(
                                api_key=api_key,
                                model_name=model_name,
                                system_prompt=CHAT_ARCHITECT_STREAM_PROMPT,
                                user_prompt=architect_input,
                                temperature=0.55,
                                retries=2,
                                on_update=_on_stream_update,
                            )

                            # Jonli Brif va loyiha ma'lumotlarini yangilash
                            incoming_brief = parsed.get("brief")
                            if isinstance(incoming_brief, dict):
                                st.session_state.live_brief = merge_live_brief(
                                    st.session_state.live_brief, incoming_brief
                                )

                            proj_name = (
                                str(parsed.get("project_name") or "").strip()
                                or str(st.session_state.live_brief.get("loyiha_nomi") or "").strip()
                            )
                            if proj_name:
                                st.session_state.project_name = proj_name
                            if parsed.get("project_slug"):
                                st.session_state.project_slug = make_slug(str(parsed["project_slug"]))
                            elif st.session_state.project_name and not st.session_state.project_slug:
                                st.session_state.project_slug = make_slug(st.session_state.project_name)

                            action = str(parsed.get("action", "chat")).strip().lower()
                            quick_opts = parsed.get("quick_options") or []
                            if not isinstance(quick_opts, list):
                                quick_opts = []
                            clean_opts = [str(x).strip() for x in quick_opts if str(x).strip()][:3]

                            final_reply = (
                                reply_text
                                or "Tushundim! Yana qanday tafsilot qo‘shamiz yoki qurishni boshlaymizmi?"
                            )
                            stream_placeholder.markdown(final_reply)

                            if action == "build":
                                st.session_state.ready_to_build = False
                                st.session_state.chat_messages.append(
                                    {"role": "assistant", "content": final_reply, "options": []}
                                )
                                pending_build_brief = (
                                    str(parsed.get("build_brief") or "").strip() or incoming_prompt
                                )
                            elif action == "ready" and not has_site:
                                st.session_state.ready_to_build = True
                                st.session_state.ready_brief = (
                                    str(parsed.get("build_brief") or "").strip()
                                    or format_brief_for_prompt(st.session_state.live_brief)
                                )
                                st.session_state.chat_messages.append(
                                    {
                                        "role": "assistant",
                                        "content": final_reply,
                                        "options": clean_opts,
                                    }
                                )
                                should_rerun = True
                            else:
                                st.session_state.ready_to_build = False
                                st.session_state.chat_messages.append(
                                    {
                                        "role": "assistant",
                                        "content": final_reply,
                                        "options": clean_opts,
                                    }
                                )
                                should_rerun = True
                        except Exception as exc:
                            stream_error = f"AI bilan bog‘lanishda xatolik: {exc}"

        progress_box = st.empty()

        if stream_error:
            st.error(stream_error)

        # Agar AI "build" qarorini bergan bo'lsa — darhol qurish / tahrirlash
        if pending_build_brief:
            try:
                run_build_or_edit(
                    api_key=api_key,
                    model_name=model_name,
                    backend_url=backend_url,
                    admin_api_key=admin_api_key,
                    telegram_chat_id=telegram_chat_id,
                    build_brief=pending_build_brief,
                    progress_box=progress_box,
                )
                progress_box.empty()
                st.rerun()
            except Exception as exc:
                progress_box.empty()
                st.error(f"Sayt yaratishda xatolik: {exc}")

        if should_rerun:
            st.rerun()

        # Qo'lda "Tayyor — qurishni boshlash" bosilgan holat
        if st.session_state.force_build_now:
            st.session_state.force_build_now = False
            build_brief_now = (
                st.session_state.force_build_brief.strip()
                or st.session_state.ready_brief.strip()
                or format_brief_for_prompt(st.session_state.live_brief)
                or "Suhbat davomida kelishilgan barcha talablar asosida zamonaviy sayt yarat."
            )
            st.session_state.force_build_brief = ""
            if not api_key:
                st.warning("Chap menyudagi «Sozlamalar» bo‘limiga Gemini API kalitini kiriting.")
            else:
                try:
                    run_build_or_edit(
                        api_key=api_key,
                        model_name=model_name,
                        backend_url=backend_url,
                        admin_api_key=admin_api_key,
                        telegram_chat_id=telegram_chat_id,
                        build_brief=build_brief_now,
                        progress_box=progress_box,
                    )
                    progress_box.empty()
                    st.rerun()
                except Exception as exc:
                    progress_box.empty()
                    st.error(f"Sayt yaratishda xatolik: {exc}")

        # 5-yaxshilanish: "ready" holatida aniq tasdiq banneri va tugmasi
        has_user_msg = any(m.get("role") == "user" for m in st.session_state.chat_messages)
        if not st.session_state.generated_html and st.session_state.ready_to_build:
            st.markdown(
                '<div class="ready-banner">✨ <b>Reja tayyor!</b> Pastdagi tugmani bosing — yoki chatda qo‘shimcha o‘zgartirish yozing.</div>',
                unsafe_allow_html=True,
            )
            if st.button(
                "✨ Tayyor — saytni qurishni boshlash",
                type="primary",
                use_container_width=True,
            ):
                st.session_state.chat_messages.append(
                    {"role": "user", "content": "Tayyor, shu reja bo‘yicha saytni qurib ber.", "options": []}
                )
                st.session_state.force_build_now = True
                st.session_state.force_build_brief = st.session_state.ready_brief
                st.rerun()

        # Tezkor variant tugmalari (oxirgi AI xabaridan)
        last_options = []
        if st.session_state.chat_messages:
            last_msg = st.session_state.chat_messages[-1]
            if last_msg.get("role") == "assistant":
                raw_opts = last_msg.get("options") or []
                if isinstance(raw_opts, list):
                    last_options = [str(x).strip() for x in raw_opts if str(x).strip()][:3]

        if last_options:
            opt_cols = st.columns(len(last_options))
            for idx, opt_text in enumerate(last_options):
                with opt_cols[idx]:
                    if st.button(
                        opt_text,
                        key=f"quick_opt_{len(st.session_state.chat_messages)}_{idx}",
                        use_container_width=True,
                    ):
                        st.session_state.pending_prompt = opt_text
                        st.rerun()

        # Istalgan payt qo'lda qurish tugmasi (agar ready bo'lmasa ham)
        if has_user_msg and not st.session_state.generated_html and not st.session_state.ready_to_build:
            if st.button(
                "✨ Suhbat asosida hozir yaratish",
                use_container_width=True,
            ):
                st.session_state.chat_messages.append(
                    {"role": "user", "content": "Shu suhbat asosida saytni hozir yaratib ber.", "options": []}
                )
                st.session_state.force_build_now = True
                st.rerun()

        typed_prompt = st.chat_input(
            "Sayt haqida yozing, savol bering yoki o‘zgartirish so‘rang...",
        )
        if typed_prompt and typed_prompt.strip():
            st.session_state.pending_prompt = typed_prompt.strip()
            st.rerun()

    # ---- RIGHT: LIVE PREVIEW STUDIO ---- #
    with col_right:
        st.markdown('<div class="panel-heading">👁️ Jonli ko‘rinish va kod</div>', unsafe_allow_html=True)

        if st.session_state.generated_html:
            # Sifat holati nishonlari (avtomatik tekshiruv)
            badges = []
            if site_struct["has_lead_api"]:
                badges.append('<span class="check-badge-ok">✓ Ariza API ulangan</span>')
            else:
                badges.append('<span class="check-badge-warn">! Forma API tekshiring</span>')
            if site_struct["clean_headings"]:
                badges.append(
                    f'<span class="check-badge-ok">✓ {len(site_struct["clean_headings"])} ta bo‘lim</span>'
                )
            if st.session_state.site_saved:
                badges.append('<span class="check-badge-ok">✓ Bazada saqlangan</span>')
            else:
                badges.append('<span class="check-badge-warn">● Saqlanmagan o‘zgarish</span>')
            st.markdown(f'<div class="site-check-bar">{"".join(badges)}</div>', unsafe_allow_html=True)

            # Yuqori boshqaruv paneli
            c_dev, c_undo, c_save, c_open = st.columns([1.3, 0.85, 1.0, 1.1])
            with c_dev:
                preview_mode = st.radio(
                    "Ekran",
                    ["Desktop", "Mobile"],
                    horizontal=True,
                    label_visibility="collapsed",
                )
            with c_undo:
                undo_disabled = len(st.session_state.html_versions) <= 1
                if st.button("↩ Orqaga", disabled=undo_disabled, use_container_width=True):
                    st.session_state.html_versions.pop()
                    st.session_state.generated_html = st.session_state.html_versions[-1]
                    st.session_state.site_saved = False
                    st.session_state.status_msg = (
                        "info",
                        "Oldingi versiya tiklandi. Yangilash uchun «Saqlash» tugmasini bosing.",
                    )
                    st.rerun()
            with c_save:
                if st.button("💾 Saqlash", type="primary", use_container_width=True):
                    slug = make_slug(
                        st.session_state.project_slug or st.session_state.project_name or "yangi-loyiha"
                    )
                    name = st.session_state.project_name.strip() or slug
                    try:
                        saved = save_project_to_backend(
                            backend_url=backend_url,
                            admin_api_key=admin_api_key,
                            slug=slug,
                            name=name,
                            telegram_chat_id=telegram_chat_id,
                            html_code=st.session_state.generated_html,
                        )
                        saved_slug = saved.get("slug", slug)
                        st.session_state.project_slug = saved_slug
                        st.session_state.site_url = build_site_url(
                            backend_url, saved_slug, saved.get("site_url", "")
                        )
                        st.session_state.lead_url = build_lead_url(
                            backend_url, saved_slug, saved.get("lead_endpoint", "")
                        )
                        st.session_state.site_saved = True
                        st.session_state.admin_loaded = False
                        st.session_state.status_msg = (
                            "success",
                            f"Saqlandi! Jonli havola: {st.session_state.site_url}",
                        )
                        st.rerun()
                    except Exception as save_exc:
                        st.error(f"Saqlashda xatolik: {save_exc}")
            with c_open:
                if st.session_state.site_saved and st.session_state.site_url:
                    st.link_button(
                        "↗ Yangi tabda",
                        st.session_state.site_url,
                        use_container_width=True,
                    )
                else:
                    st.button("↗ Avval saqlang", disabled=True, use_container_width=True)

            tab_preview, tab_code, tab_settings = st.tabs(
                ["Jonli sayt", "HTML kod (qo‘lda tahrir)", "Havola va loyiha"]
            )

            with tab_preview:
                escaped = html.escape(st.session_state.generated_html, quote=True)
                iframe_width = "390px" if preview_mode == "Mobile" else "100%"
                preview_markup = f"""
                <div style="display:flex; justify-content:center; background:rgba(2,6,23,0.65); padding:10px; border-radius:14px; border:1px solid rgba(148,163,184,0.18);">
                  <iframe
                    srcdoc="{escaped}"
                    sandbox="allow-scripts allow-forms allow-popups"
                    style="width:{iframe_width}; height:590px; border:none; border-radius:10px; background:#ffffff; box-shadow:0 12px 35px rgba(0,0,0,0.45);"
                  ></iframe>
                </div>
                """
                components.html(preview_markup, height=625, scrolling=False)

            with tab_code:
                edited_code = st.text_area(
                    "HTML kodni to‘g‘ridan-to‘g‘ri o‘zgartirishingiz mumkin:",
                    value=st.session_state.generated_html,
                    height=480,
                    key=f"manual_html_{len(st.session_state.html_versions)}",
                )
                cc1, cc2 = st.columns(2)
                with cc1:
                    if st.button("Qo‘lda tahrirni qo‘llash", type="primary", use_container_width=True):
                        st.session_state.generated_html = edited_code
                        st.session_state.html_versions.append(edited_code)
                        st.session_state.site_saved = False
                        st.session_state.status_msg = (
                            "info",
                            "Kod yangilandi. Onlayn havolani yangilash uchun yuqoridagi «Saqlash» tugmasini bosing.",
                        )
                        st.rerun()
                with cc2:
                    file_label = f"{st.session_state.project_slug or 'sayt'}.html"
                    st.download_button(
                        label=f"Yuklab olish ({file_label})",
                        data=st.session_state.generated_html,
                        file_name=file_label,
                        mime="text/html",
                        use_container_width=True,
                    )

            with tab_settings:
                new_name = st.text_input("Loyiha nomi", value=st.session_state.project_name)
                new_slug = st.text_input("Loyiha slug (havola oxiri)", value=st.session_state.project_slug)
                if new_name != st.session_state.project_name:
                    st.session_state.project_name = new_name
                    st.session_state.live_brief["loyiha_nomi"] = new_name
                if new_slug != st.session_state.project_slug:
                    st.session_state.project_slug = make_slug(new_slug)
                    st.session_state.site_url = build_site_url(backend_url, st.session_state.project_slug)
                    st.session_state.lead_url = build_lead_url(backend_url, st.session_state.project_slug)
                    st.session_state.site_saved = False

                if st.session_state.site_url:
                    st.caption("Sayt havolasi:")
                    st.code(st.session_state.site_url, language=None)
                if st.session_state.lead_url:
                    st.caption("Ariza API manzili:")
                    st.code(st.session_state.lead_url, language=None)
                st.caption(
                    f"Versiyalar soni: {len(st.session_state.html_versions)} | Kod hajmi: {site_struct['lines_count']} qator"
                )
        else:
            st.markdown(
                """
                <div class="empty-preview-card">
                    <div class="empty-preview-orb">✨</div>
                    <h3>Saytingiz shu yerda jonlanadi</h3>
                    <p>
                        Chap tomonda AI Arxitektor bilan suhbatlashing — u tushungan rejasini tepada
                        jonli ko‘rsatib boradi, 1–2 ta qisqa savol bilan takliflar beradi.
                        Tasdiqlashingiz bilan tayyor zamonaviy sayt shu oynada ochiladi.
                    </p>
                </div>
                """,
                unsafe_allow_html=True,
            )

# ---------------- PAGE 2: ADMIN PANEL ---------------- #

else:
    current_sig = f"{backend_url.strip().rstrip('/')}|{admin_api_key.strip()}"
    if current_sig != st.session_state.admin_config_sig:
        st.session_state.admin_config_sig = current_sig
        st.session_state.admin_loaded = False

    if not st.session_state.admin_loaded:
        with st.spinner("Loyihalar va arizalar yuklanmoqda..."):
            refresh_admin_data(backend_url, admin_api_key)

    head_left, head_right = st.columns([3.0, 1.0])
    with head_left:
        st.subheader("Admin panel — Loyihalar va Arizalar")
    with head_right:
        if st.button("Ro‘yxatni yangilash", type="primary", use_container_width=True):
            with st.spinner("Yangilanmoqda..."):
                refresh_admin_data(backend_url, admin_api_key)
            st.rerun()

    if st.session_state.admin_notice:
        st.success(st.session_state.admin_notice)
        st.session_state.admin_notice = ""

    if st.session_state.admin_error:
        st.error(st.session_state.admin_error)

    projects = st.session_state.admin_projects
    leads = st.session_state.admin_leads

    new_count = sum(1 for item in leads if str(item.get("status", "")).lower() == "yangi")
    contacted_count = sum(
        1 for item in leads if str(item.get("status", "")).lower() == "bog'lanildi"
    )

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Saqlangan saytlar", len(projects))
    m2.metric("Jami arizalar", len(leads))
    m3.metric("Yangi arizalar", new_count)
    m4.metric("Bog‘lanildi", contacted_count)

    st.divider()
    st.subheader("Saqlangan saytlar")
    if not projects:
        st.info("Hozircha bazada saqlangan loyiha yo‘q.")
    else:
        for proj in projects:
            slug = proj.get("slug", "")
            name = proj.get("name", slug)
            tg_id = proj.get("telegram_chat_id") or "biriktirilmagan"
            full_site_url = build_site_url(backend_url, slug, proj.get("site_url", ""))

            with st.container(border=True):
                c_info, c_open, c_edit = st.columns([2.6, 1.1, 1.1])
                with c_info:
                    st.markdown(f"**{name}** (`{slug}`)")
                    st.caption(f"Telegram ID: `{tg_id}` | Havola: `{full_site_url}`")
                with c_open:
                    st.link_button("Saytni ochish", full_site_url, use_container_width=True)
                with c_edit:
                    if st.button("AI muharrirda ochish", key=f"edit_{slug}", use_container_width=True):
                        try:
                            detail = fetch_project_detail(backend_url, admin_api_key, slug)
                            saved_html = (detail.get("html_code") or "").strip()
                            if not saved_html:
                                st.warning(
                                    f"«{detail.get('name', slug)}» loyihasida hali saqlangan HTML kod yo‘q."
                                )
                            else:
                                st.session_state.generated_html = saved_html
                                st.session_state.html_versions = [saved_html]
                                st.session_state.project_slug = detail.get("slug", slug)
                                st.session_state.project_name = detail.get("name", slug)
                                st.session_state.site_url = build_site_url(
                                    backend_url,
                                    st.session_state.project_slug,
                                    detail.get("site_url", ""),
                                )
                                st.session_state.lead_url = build_lead_url(
                                    backend_url,
                                    st.session_state.project_slug,
                                    detail.get("lead_endpoint", ""),
                                )
                                st.session_state.site_saved = True
                                st.session_state.ready_to_build = False
                                st.session_state.ready_brief = ""
                                if detail.get("telegram_chat_id"):
                                    st.session_state.pending_tg_chat_id = str(
                                        detail["telegram_chat_id"]
                                    )

                                # 4-yaxshilanish: yuklangan sayt tuzilmasini tahlil qilib brifga joylash
                                loaded_struct = analyze_html_structure(saved_html)
                                st.session_state.live_brief = {
                                    "loyiha_nomi": st.session_state.project_name,
                                    "soha": loaded_struct["title"] or st.session_state.project_name,
                                    "uslub": "Mavjud dizayn asosida",
                                    "bolimlar": loaded_struct["clean_headings"][:7],
                                    "funksiyalar": loaded_struct["features"],
                                    "eslatmalar": "",
                                }
                                sec_preview = (
                                    ", ".join(loaded_struct["clean_headings"][:4])
                                    if loaded_struct["clean_headings"]
                                    else "asosiy bloklar"
                                )
                                st.session_state.chat_messages = [
                                    {
                                        "role": "assistant",
                                        "content": (
                                            f"**{st.session_state.project_name}** sayti yuklandi va tuzilmasini ko‘rib chiqdim "
                                            f"(aniqlangan bo‘limlar: *{sec_preview}*).\n\n"
                                            "Qaysi qismini kuchaytiramiz yoki qanday yangi funksiya qo‘shamiz?"
                                        ),
                                        "options": [
                                            "Saytimni tahlil qilib maslahat ber",
                                            "Dizaynni yanada premium qil",
                                            "Yangi bo‘lim qo‘shaylik",
                                        ],
                                    }
                                ]
                                st.session_state.status_msg = None
                                st.session_state.pending_page = PAGE_STUDIO
                                st.rerun()
                        except Exception as exc:
                            st.error(f"Loyihani yuklashda xatolik: {exc}")

    st.divider()
    st.subheader("Tushgan arizalar (Leads)")

    all_slugs = sorted(
        {str(x.get("slug", "")) for x in projects if x.get("slug")}
        | {str(x.get("project_slug", "")) for x in leads if x.get("project_slug")}
    )
    extra_statuses = sorted(
        {str(x.get("status", "")).strip().lower() for x in leads if x.get("status")}
        - set(STATUS_OPTIONS)
    )
    all_status_choices = STATUS_OPTIONS + extra_statuses

    f1, f2, f3, f4 = st.columns([1.4, 1.2, 0.9, 1.1])
    with f1:
        proj_filter = st.selectbox("Loyiha bo‘yicha", ["Barchasi"] + all_slugs)
    with f2:
        status_filter = st.selectbox(
            "Holat bo‘yicha",
            ["Barchasi"] + all_status_choices,
            format_func=lambda s: "Barchasi" if s == "Barchasi" else format_status(s),
        )
    with f3:
        show_limit = st.selectbox("Ko‘rsatish", [20, 50, 100, 200], index=0)

    filtered_leads = []
    for item in leads:
        if proj_filter != "Barchasi" and str(item.get("project_slug", "")) != proj_filter:
            continue
        if (
            status_filter != "Barchasi"
            and str(item.get("status", "")).strip().lower() != status_filter
        ):
            continue
        filtered_leads.append(item)

    with f4:
        st.write("")
        st.download_button(
            "CSV yuklab olish",
            data=build_csv_bytes(filtered_leads),
            file_name="arizalar.csv",
            mime="text/csv",
            disabled=len(filtered_leads) == 0,
            use_container_width=True,
        )

    if not filtered_leads:
        st.info("Tanlangan filtr bo‘yicha ariza topilmadi.")
    else:
        st.caption(
            f"Jami mos keldi: {len(filtered_leads)} ta ariza (oxirgi {min(show_limit, len(filtered_leads))} tasi ko‘rsatilmoqda)."
        )
        for lead in filtered_leads[:show_limit]:
            lead_id = str(lead.get("id", ""))
            customer_name = lead.get("customer_name") or "-"
            phone = lead.get("phone") or "-"
            p_slug = lead.get("project_slug") or "-"
            note = (lead.get("note") or "").strip()
            created = format_dt(lead.get("created_at", ""))
            cur_status = (lead.get("status") or "yangi").strip().lower()

            row_choices = list(all_status_choices)
            if cur_status not in row_choices:
                row_choices.append(cur_status)
            cur_idx = row_choices.index(cur_status)

            with st.container(border=True):
                l_info, l_stat, l_btn = st.columns([2.8, 1.3, 0.9])
                with l_info:
                    st.markdown(f"**{customer_name}** — `{phone}`")
                    st.caption(f"Loyiha: `{p_slug}` | Sana: {created}")
                    if note:
                        st.write(f"Izoh: {note}")
                with l_stat:
                    new_status = st.selectbox(
                        "Holat",
                        row_choices,
                        index=cur_idx,
                        format_func=format_status,
                        key=f"st_{lead_id}",
                        label_visibility="collapsed",
                    )
                with l_btn:
                    if st.button(
                        "Saqlash",
                        key=f"save_{lead_id}",
                        disabled=not lead_id or new_status == cur_status,
                        use_container_width=True,
                    ):
                        try:
                            patch_lead_status(backend_url, admin_api_key, lead_id, new_status)
                            lead["status"] = new_status
                            st.session_state.admin_notice = (
                                f"«{customer_name}» arizasi holati «{format_status(new_status)}» ga yangilandi."
                            )
                            st.rerun()
                        except Exception as exc:
                            st.error(f"Yangilashda xatolik: {exc}")

