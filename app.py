import csv
import html
import io
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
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
    page_title="AI Veb-Ilova Arxitektori",
    page_icon="🛠️",
    layout="wide",
)

# ---------------- CONSTANTS ---------------- #

PAGE_BUILDER = "Arxitektor va Quruvchi"
PAGE_ADMIN = "Admin panel"
BACKEND_TIMEOUT = 45.0

STATUS_OPTIONS = ["yangi", "bog'lanildi", "yakunlandi", "bekor qilindi"]
STATUS_LABELS = {
    "yangi": "Yangi",
    "bog'lanildi": "Bog‘lanildi",
    "yakunlandi": "Yakunlandi",
    "bekor qilindi": "Bekor qilindi",
}
UZ_TZ = timezone(timedelta(hours=5))

# ---------------- SYSTEM PROMPTS ---------------- #

ARCHITECT_SYSTEM_PROMPT = """
Sen tajribali veb-arxitektor va biznes-tahlilchisan.
Mijoz senga oddiy o‘zbek tilida qanday veb-ilova yoki sayt kerakligini tushuntiradi.

Vazifang:
1. Talabni qisqa va aniq tahlil qilish.
2. Asosiy bo‘limlar va funksiyalar ro‘yxatini tuzish.
3. Mijoz esdan chiqargan, lekin foydali bo‘ladigan 4–6 ta amaliy maslahat berish.
   Kerak bo‘lsa mahalliy kontekstga mos yechimlarni ham taklif qil
   (masalan: +998 telefon raqam maskasi, Telegram orqali buyurtma/ariza xabarnomasi,
   UZ/RU til almashtirgich, ish vaqti va xarita havolasi, qulay mobil ko‘rinish).

Faqat bitta toza JSON obyekt qaytar (hech qanday qo‘shimcha izoh yozma):
{
  "loyiha_nomi": "Loyiha uchun qisqa nom",
  "qisqa_tahlil": "Mijoz maqsadi va sayt qanday muammoni hal qilishi (2-3 gap)",
  "rang_palitrasi": "Tavsiya etiladigan ranglar va vizual uslub",
  "asosiy_bolimlar": ["1-bo‘lim", "2-bo‘lim", "3-bo‘lim"],
  "ai_maslahatlari": [
    {
      "nomi": "Maslahat sarlavhasi",
      "sababi": "Nima uchun kerak va mijozga qanday foyda beradi (1 gap)",
      "default_tanlansin": true
    }
  ],
  "texnik_eslatma": "MVP sifatida ishlaydigan qismi va keyinchalik qo‘shilishi mumkin bo‘lgan imkoniyatlar"
}
"""

BUILDER_SYSTEM_PROMPT = """
Sen senior frontend dasturchi va UI/UX dizaynersan.
Senga mijozning asl talabi, tasdiqlangan bo‘limlar, tanlangan AI maslahatlari
va REAL backend API manzili (LEAD_API_URL) beriladi.

Qat’iy qoidalar:
1. Faqat BITTA to‘liq, mustaqil ishlaydigan HTML5 fayl qaytar (<!DOCTYPE html> dan </html> gacha).
2. Dizayn uchun Tailwind CSS CDN (<script src="https://cdn.tailwindcss.com"></script>) dan foydalan.
3. Barcha matnlar tabiiy, xatosiz o‘zbek tilida (lotin alifbosida) bo‘lsin.
4. Mobil va kompyuter ekranlariga to‘liq moslashuvchan (responsive), zamonaviy va tartibli UI qil.
5. Tugmalar, filtrlar, modal oynalar va menyular haqiqiy vanilla JavaScript bilan ishlasin.
6. Hech qachon alert(), confirm() yoki prompt() ishlatma — ularning o‘rniga sahifa ichida xabar ko‘rsat.
7. localStorage ishlatsang, albatta try/catch ichiga ol.
8. ENG MUHIM — REAL ARIZA/BUYURTMA FORMASI:
   - Formada kamida Ism va Telefon maydonlari (ixtiyoriy Izoh bilan) bo‘lsin.
   - Forma yuborilganda imitatsiya QILMA: ko‘rsatilgan LEAD_API_URL manziliga haqiqiy POST fetch() yubor:
     fetch(LEAD_API_URL, {
       method: "POST",
       headers: { "Content-Type": "application/json" },
       body: JSON.stringify({
         customer_name: ismQiymati,
         phone: telefonQiymati,
         note: izohYokiTanlovlarQiymati
       })
     })
   - Yuborishdan oldin ism bo‘sh emasligini va telefon kamida 7 belgidan iboratligini tekshir.
   - So‘rov ketayotganda tugmani vaqtincha bloklab "Yuborilmoqda..." yozuvini ko‘rsat.
   - Javob ok (res.ok && data.ok) bo‘lsa muvaffaqiyatli xabar ko‘rsatib formani tozala; xato bo‘lsa xabarni chiqar.
9. Kod IXCHAM va TEZKOR bo‘lsin: taxminan 150–260 qator oralig‘ida yoz, ulkan SVG rasmlar yoki ortiqcha izohlar qo‘shma.
10. Faqat tayyor HTML kod qaytar, koddan oldin yoki keyin tushuntirish yozma.
"""

EDITOR_SYSTEM_PROMPT = """
Sen senior frontend dasturchisan.
Senga mavjud HTML fayl kodi, backend LEAD_API_URL manzili va mijozning o‘zgartirish so‘rovi beriladi.

Vazifang:
- Mavjud dizayn va ishlayotgan funksiyalarni saqlab qolgan holda FAQAT so‘ralgan o‘zgartirishni kirit.
- Formalardagi LEAD_API_URL ga ketadigan POST fetch() so‘rovini ({ customer_name, phone, note }) SAQLAB QOL va buzma.
- alert()/confirm()/prompt() ishlatma; localStorage ishlatsang try/catch ichida bo‘lsin.
- Kodni ixcham saqla va yangilangan TO‘LIQ HTML5 faylni (<!DOCTYPE html> dan </html> gacha) qaytar.
- Koddan tashqari hech qanday izoh yozma.
"""

# ---------------- HELPERS ---------------- #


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
            "Admin kaliti noto‘g‘ri yoki kiritilmagan (401). "
            "Chap paneldagi «Admin API kaliti» maydonini tekshiring."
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


def parse_json_safe(raw_text: str) -> dict:
    cleaned = raw_text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if not match:
            raise ValueError("AI javobidan JSON reja ajratib bo‘lmadi.")
        return json.loads(match.group(0))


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


def call_gemini(
    api_key: str,
    model_name: str,
    system_prompt: str,
    user_prompt: str,
    json_mode: bool = False,
    temperature: float = 0.4,
    retries: int = 2,
) -> str:
    models = [m.strip() for m in model_name.split(",") if m.strip()]
    if not models:
        raise ValueError("Model nomi kiritilmagan.")

    client = genai.Client(api_key=api_key)
    config_kwargs = {
        "system_instruction": system_prompt,
        "temperature": temperature,
    }
    if json_mode:
        config_kwargs["response_mime_type"] = "application/json"

    last_error = None
    for current_model in models:
        for attempt in range(retries):
            try:
                response = client.models.generate_content(
                    model=current_model,
                    contents=user_prompt,
                    config=types.GenerateContentConfig(**config_kwargs),
                )
                if not response.text:
                    raise ValueError("Model bo‘sh javob qaytardi.")
                return response.text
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
    temperature: float = 0.4,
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
                    on_progress(
                        f"1/2: {current_model} bilan ulanilmoqda (urinish {attempt + 1}/{retries})..."
                    )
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
                            total_chars == len(chunk_text) or now - last_ui_update >= 0.4
                        ):
                            last_ui_update = now
                            elapsed = int(now - start)
                            on_progress(
                                f"1/2: HTML yozilmoqda... {total_chars} belgi ({elapsed} s)"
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
                        on_progress(
                            f"{current_model} ishlamadi, keyingi model tekshirilmoqda..."
                        )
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
            "Chap paneldagi «Admin API kaliti» maydoniga kalitingizni kiriting "
            "(server.py / .env dagi ADMIN_API_KEY bilan bir xil bo‘lishi kerak)."
        )
        st.session_state.admin_loaded = True
        return

    try:
        st.session_state.admin_projects = fetch_projects(backend_url, admin_api_key)
        st.session_state.admin_leads = fetch_leads(backend_url, admin_api_key)
        st.session_state.admin_error = ""
    except httpx.ConnectError:
        st.session_state.admin_error = (
            "Backend serverga ulanib bo‘lmadi. Server URL to‘g‘riligini va "
            "`uvicorn server:app --reload --port 8000` (yoki onlayn server) ishlab turganini tekshiring."
        )
    except Exception as exc:
        st.session_state.admin_error = f"Ma’lumotlarni yuklashda xatolik: {exc}"
    st.session_state.admin_loaded = True


# ---------------- SESSION STATE ---------------- #


def init_state():
    defaults = {
        "plan": None,
        "plan_version": 0,
        "user_idea": "",
        "generated_html": "",
        "html_versions": [],
        "edit_log": [],
        "project_slug": "",
        "project_name": "",
        "site_url": "",
        "lead_url": "",
        "site_saved": False,
        "status_msg": None,
        "active_page": PAGE_BUILDER,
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
    st.session_state.plan = None
    st.session_state.plan_version += 1
    st.session_state.generated_html = ""
    st.session_state.html_versions = []
    st.session_state.edit_log = []
    st.session_state.project_slug = ""
    st.session_state.project_name = ""
    st.session_state.site_url = ""
    st.session_state.lead_url = ""
    st.session_state.site_saved = False
    st.session_state.status_msg = None
    st.session_state.pending_page = PAGE_BUILDER


init_state()

# Widgetlar chizilishidan oldin pending holatlarni qo'llash
if st.session_state.pending_page is not None:
    st.session_state.active_page = st.session_state.pending_page
    st.session_state.pending_page = None

if st.session_state.pending_tg_chat_id is not None:
    st.session_state.tg_chat_id = st.session_state.pending_tg_chat_id
    st.session_state.pending_tg_chat_id = None

# ---------------- SIDEBAR ---------------- #

with st.sidebar:
    st.header("Sozlamalar")
    api_key = st.text_input(
        "Gemini API kaliti",
        value=get_secret("GEMINI_API_KEY", ""),
        type="password",
        help="Google AI Studio’dan olingan kalit.",
    )
    model_name = st.text_input(
        "Model nomi",
        value="gemini-3.5-flash-lite",
        help="Bir nechta zaxira modelni vergul bilan yozish mumkin.",
    )
    backend_url = st.text_input(
        "Backend server URL",
        value=get_secret("BACKEND_URL", "http://localhost:8000"),
        help="server.py ishlayotgan manzil (masalan: https://sizning-server.onrender.com).",
    )
    admin_api_key = st.text_input(
        "Admin API kaliti",
        value=get_secret("ADMIN_API_KEY", ""),
        type="password",
        help="server.py / .env dagi ADMIN_API_KEY bilan bir xil bo‘lishi kerak.",
    )
    telegram_chat_id = st.text_input(
        "Telegram chat_id",
        key="tg_chat_id",
        placeholder="Masalan: 123456789",
        help="Arizalar keladigan Telegram ID (@userinfobot). Bo‘sh qolsa ham baza saqlaydi.",
    )
    preview_mode = st.radio(
        "Ko‘rish rejimi",
        ["Desktop (100%)", "Mobile (390px)"],
        horizontal=False,
    )
    st.divider()
    if st.button("Yangi loyiha boshlash", use_container_width=True):
        reset_project()
        st.rerun()

    st.caption(
        "Eslatma: Saytni saqlash va Admin panel ishlashi uchun Backend URL va Admin API kaliti to‘g‘ri kiritilgan bo‘lishi kerak."
    )

# ---------------- HEADER & NAV ---------------- #

st.title("AI Veb-Ilova Arxitektori")
st.caption(
    "Avval g‘oyangizni tahlil qilib maslahat beradi, keyin real Supabase + Telegram’ga ulangan sayt yaratadi."
)

active_page = st.radio(
    "Bo‘lim",
    [PAGE_BUILDER, PAGE_ADMIN],
    key="active_page",
    horizontal=True,
    label_visibility="collapsed",
)
st.divider()

# ---------------- PAGE 1: BUILDER ---------------- #

if active_page == PAGE_BUILDER:
    if st.session_state.status_msg:
        level, msg = st.session_state.status_msg
        if level == "success":
            st.success(msg)
        elif level == "warning":
            st.warning(msg)
        else:
            st.info(msg)

    col_left, col_right = st.columns([1.0, 1.25], gap="large")

    with col_left:
        # 1-bosqich: Talab va tahlil
        st.subheader("1. G‘oyangizni tasvirlang")
        idea_input = st.text_area(
            "Sayt yoki veb-ilova nima vazifa bajarishi kerak?",
            value=st.session_state.user_idea,
            height=130,
            placeholder=(
                "Masalan: Kichik ingliz tili o‘quv markazim uchun zamonaviy sayt kerak. "
                "Kurslar ro‘yxati, narxlar va sinov darsiga yozilish formasi bo‘lsin."
            ),
        )

        if st.button("Tahlil qilish va maslahat olish", type="primary", use_container_width=True):
            if not api_key:
                st.warning("Avval chap paneldan Gemini API kalitini kiriting.")
            elif not idea_input.strip():
                st.warning("Iltimos, avval loyiha haqida qisqacha yozing.")
            else:
                st.session_state.user_idea = idea_input.strip()
                with st.spinner("Arxitektor talabni tahlil qilmoqda..."):
                    try:
                        raw = call_gemini(
                            api_key=api_key,
                            model_name=model_name,
                            system_prompt=ARCHITECT_SYSTEM_PROMPT,
                            user_prompt=idea_input.strip(),
                            json_mode=True,
                            temperature=0.4,
                        )
                        parsed_plan = parse_json_safe(raw)
                        st.session_state.plan = parsed_plan
                        st.session_state.project_name = str(
                            parsed_plan.get("loyiha_nomi", "Yangi loyiha")
                        ).strip()
                        st.session_state.project_slug = make_slug(st.session_state.project_name)
                        st.session_state.plan_version += 1
                        st.session_state.status_msg = None
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Xatolik yuz berdi: {exc}")

        # 2-bosqich: AI maslahatlari va tasdiqlash
        plan = st.session_state.plan
        if plan:
            st.divider()
            st.subheader(f"2. Reja: {plan.get('loyiha_nomi', 'Yangi loyiha')}")
            st.write(plan.get("qisqa_tahlil", ""))
            st.markdown(f"**Dizayn va ranglar:** {plan.get('rang_palitrasi', 'Zamonaviy minimal')}")

            sections = plan.get("asosiy_bolimlar", [])
            if isinstance(sections, list) and sections:
                st.markdown("**Asosiy bo‘limlar:** " + ", ".join(str(s) for s in sections))

            st.markdown("**AI maslahatlari (keraklilarini belgilang):**")
            selected_advice = []
            raw_advice = plan.get("ai_maslahatlari", [])
            if isinstance(raw_advice, list):
                for idx, item in enumerate(raw_advice):
                    if not isinstance(item, dict):
                        continue
                    title = str(item.get("nomi", f"Tavsiya {idx + 1}"))
                    reason = str(item.get("sababi", ""))
                    default_val = bool(item.get("default_tanlansin", True))
                    checked = st.checkbox(
                        f"**{title}** — {reason}",
                        value=default_val,
                        key=f"adv_{st.session_state.plan_version}_{idx}",
                    )
                    if checked:
                        selected_advice.append(f"{title}: {reason}")

            slug_input = st.text_input(
                "Loyiha slug (bazadagi qisqa lotincha nom)",
                value=st.session_state.project_slug or "yangi-loyiha",
                key=f"slug_{st.session_state.plan_version}",
                help="Supabase’dagi projects jadvalida shu nom bilan saqlanadi.",
            )

            extra_notes = st.text_area(
                "Qo‘shimcha talab yoki o‘zgartirish (ixtiyoriy)",
                height=80,
                placeholder="Masalan: Asosiy rang to‘q ko‘k bo‘lsin, to‘lov bo‘limi shart emas.",
            )

            if plan.get("texnik_eslatma"):
                st.info(f"Texnik eslatma: {plan['texnik_eslatma']}")

            if st.button("Real saytni yaratish", type="primary", use_container_width=True):
                if not api_key:
                    st.warning("Avval chap paneldan Gemini API kalitini kiriting.")
                else:
                    slug = make_slug(slug_input or str(plan.get("loyiha_nomi", "yangi-loyiha")))
                    project_name = str(plan.get("loyiha_nomi", slug)).strip() or slug
                    site_url = build_site_url(backend_url, slug)
                    lead_url = build_lead_url(backend_url, slug)

                    build_prompt = (
                        f"Mijozning asl talabi:\n{st.session_state.user_idea}\n\n"
                        f"Loyiha nomi: {project_name}\n"
                        f"LEAD_API_URL: {lead_url}\n"
                        f"Tavsiya etilgan rang/uslub: {plan.get('rang_palitrasi', '')}\n"
                        f"Asosiy bo‘limlar: {json.dumps(sections, ensure_ascii=False)}\n"
                        f"Tasdiqlangan AI maslahatlari: {json.dumps(selected_advice, ensure_ascii=False)}\n"
                        f"Mijozning qo‘shimcha izohi: {extra_notes.strip() or 'Yo‘q'}\n"
                    )
                    progress_box = st.empty()
                    try:
                        raw_html = call_gemini_stream(
                            api_key=api_key,
                            model_name=model_name,
                            system_prompt=BUILDER_SYSTEM_PROMPT,
                            user_prompt=build_prompt,
                            temperature=0.5,
                            retries=2,
                            on_progress=lambda msg: progress_box.info(msg),
                        )
                        clean_html = extract_html(raw_html)
                        st.session_state.generated_html = clean_html
                        st.session_state.html_versions = [clean_html]
                        st.session_state.edit_log = []
                        st.session_state.project_slug = slug
                        st.session_state.project_name = project_name
                        st.session_state.site_url = site_url
                        st.session_state.lead_url = lead_url
                        st.session_state.site_saved = False

                        progress_box.info(
                            "2/2: Tayyor sayt server.py va Supabase bazaga saqlanmoqda..."
                        )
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
                                f"Sayt yaratildi va saqlandi! Sayt havolasi: {st.session_state.site_url}",
                            )
                        except Exception as save_exc:
                            st.session_state.status_msg = (
                                "warning",
                                f"Sayt yaratildi, lekin server.py ga saqlanmadi: {save_exc}",
                            )
                        progress_box.empty()
                        st.rerun()
                    except Exception as exc:
                        progress_box.empty()
                        st.error(f"Kod yaratishda xatolik: {exc}")

        # 3-bosqich: Jonli tahrirlash va yuklab olish
        if st.session_state.generated_html:
            st.divider()
            st.subheader("3. Jonli tahrirlash")
            if st.session_state.project_name:
                st.markdown(
                    f"**Joriy loyiha:** {st.session_state.project_name} (`{st.session_state.project_slug}`)"
                )
            if st.session_state.site_url:
                st.caption(f"Sayt havolasi (brauzer uchun): `{st.session_state.site_url}`")
            if st.session_state.lead_url:
                st.caption(f"Ariza API (faqat forma uchun): `{st.session_state.lead_url}`")

            edit_request = st.text_area(
                "Nimani o‘zgartirmoqchisiz?",
                height=80,
                placeholder="Masalan: Narxlar blokini teparoqqa ko‘tar, tugmalarni yashil qil.",
            )

            b1, b2, b3 = st.columns(3)
            with b1:
                apply_edit = st.button("O‘zgartirishni qo‘llash", use_container_width=True)
            with b2:
                undo_disabled = len(st.session_state.html_versions) <= 1
                if st.button("Orqaga (Undo)", disabled=undo_disabled, use_container_width=True):
                    st.session_state.html_versions.pop()
                    st.session_state.generated_html = st.session_state.html_versions[-1]
                    if st.session_state.edit_log:
                        st.session_state.edit_log.pop()
                    st.session_state.site_saved = False
                    st.session_state.status_msg = (
                        "info",
                        "Oldingi versiya tiklandi. Havoladagi saytni yangilash uchun «Bazaga saqlash» tugmasini bosing.",
                    )
                    st.rerun()
            with b3:
                resave_clicked = st.button("Bazaga saqlash", use_container_width=True)

            if resave_clicked:
                slug = st.session_state.project_slug or "yangi-loyiha"
                name = st.session_state.project_name or "Yangi loyiha"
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
                        f"Sayt Supabase’da yangilandi! Havola: {st.session_state.site_url}",
                    )
                    st.rerun()
                except Exception as save_exc:
                    st.error(f"Bazaga saqlashda xatolik: {save_exc}")

            if apply_edit:
                if not api_key:
                    st.warning("Avval chap paneldan Gemini API kalitini kiriting.")
                elif not edit_request.strip():
                    st.warning("Qanday o‘zgartirish kiritish kerakligini yozing.")
                else:
                    slug = st.session_state.project_slug or "yangi-loyiha"
                    name = st.session_state.project_name or "Yangi loyiha"
                    lead_url = st.session_state.lead_url or build_lead_url(backend_url, slug)
                    editor_prompt = (
                        f"LEAD_API_URL: {lead_url}\n"
                        f"O‘zgartirish so‘rovi:\n{edit_request.strip()}\n\n"
                        f"Mavjud HTML kod:\n{st.session_state.generated_html}"
                    )
                    progress_box = st.empty()
                    try:
                        updated_raw = call_gemini_stream(
                            api_key=api_key,
                            model_name=model_name,
                            system_prompt=EDITOR_SYSTEM_PROMPT,
                            user_prompt=editor_prompt,
                            temperature=0.3,
                            retries=2,
                            on_progress=lambda msg: progress_box.info(msg),
                        )
                        updated_html = extract_html(updated_raw)
                        st.session_state.generated_html = updated_html
                        st.session_state.html_versions.append(updated_html)
                        st.session_state.edit_log.append(edit_request.strip())
                        st.session_state.site_saved = False

                        progress_box.info("2/2: O‘zgarish bazada yangilanmoqda...")
                        try:
                            saved = save_project_to_backend(
                                backend_url=backend_url,
                                admin_api_key=admin_api_key,
                                slug=slug,
                                name=name,
                                telegram_chat_id=telegram_chat_id,
                                html_code=updated_html,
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
                                f"O‘zgartirish qo‘llandi va yangilandi! Havola: {st.session_state.site_url}",
                            )
                        except Exception as save_exc:
                            st.session_state.status_msg = (
                                "warning",
                                f"Kod yangilandi, lekin bazaga saqlanmadi: {save_exc}",
                            )
                        progress_box.empty()
                        st.rerun()
                    except Exception as exc:
                        progress_box.empty()
                        st.error(f"Tahrirlashda xatolik: {exc}")

            if st.session_state.edit_log:
                with st.expander(f"Kiritilgan o‘zgarishlar ({len(st.session_state.edit_log)})"):
                    for i, msg in enumerate(st.session_state.edit_log, 1):
                        st.write(f"{i}. {msg}")

            file_label = f"{st.session_state.project_slug or 'sayt'}.html"
            st.download_button(
                label=f"HTML faylni yuklab olish ({file_label})",
                data=st.session_state.generated_html,
                file_name=file_label,
                mime="text/html",
                use_container_width=True,
            )

            with st.expander("HTML kodni ko‘rish"):
                st.code(st.session_state.generated_html, language="html")

    with col_right:
        st.subheader("Jonli ko‘rinish (Preview)")
        if st.session_state.generated_html:
            if st.session_state.site_url:
                link_col, btn_col = st.columns([2.2, 1.0])
                with link_col:
                    st.code(st.session_state.site_url, language=None)
                with btn_col:
                    if st.session_state.site_saved:
                        st.link_button(
                            "Yangi tabda ochish",
                            st.session_state.site_url,
                            use_container_width=True,
                        )
                    else:
                        st.button(
                            "Avval bazaga saqlang",
                            disabled=True,
                            use_container_width=True,
                        )
                if not st.session_state.site_saved:
                    st.caption(
                        "Diqqat: joriy versiya hali bazaga saqlanmagan — havolani ochishdan oldin «Bazaga saqlash» tugmasini bosing."
                    )

            escaped = html.escape(st.session_state.generated_html, quote=True)
            iframe_width = "390px" if preview_mode == "Mobile (390px)" else "100%"
            preview_markup = f"""
            <div style="display:flex; justify-content:center; background:#f1f5f9; padding:12px; border-radius:12px;">
              <iframe
                srcdoc="{escaped}"
                sandbox="allow-scripts allow-forms"
                style="width:{iframe_width}; height:680px; border:1px solid #cbd5e1; border-radius:10px; background:#ffffff; box-shadow:0 6px 18px rgba(15,23,42,0.08);"
              ></iframe>
            </div>
            """
            components.html(preview_markup, height=730, scrolling=False)
        else:
            st.info(
                "Bu yerda AI yaratgan sayt jonli ko‘rinadi.\n\n"
                "1. Chap panelga Gemini API kaliti, **Admin API kaliti** va **Telegram chat_id** ingizni kiriting.\n"
                "2. G‘oyangizni yozib **Tahlil qilish va maslahat olish** tugmasini bosing.\n"
                "3. **Real saytni yaratish** tugmasini bosing — yoki oldingi saytlarni **Admin panel** dan oching."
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

    # ---- Saqlangan saytlar ---- #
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
                    st.link_button(
                        "Saytni ochish",
                        full_site_url,
                        use_container_width=True,
                    )
                with c_edit:
                    if st.button("Muharrirda ochish", key=f"edit_{slug}", use_container_width=True):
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
                                st.session_state.edit_log = []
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
                                if detail.get("telegram_chat_id"):
                                    st.session_state.pending_tg_chat_id = str(
                                        detail["telegram_chat_id"]
                                    )
                                st.session_state.status_msg = (
                                    "success",
                                    f"«{st.session_state.project_name}» loyihasi tahrirlash uchun ochildi.",
                                )
                                st.session_state.pending_page = PAGE_BUILDER
                                st.rerun()
                        except Exception as exc:
                            st.error(f"Loyihani yuklashda xatolik: {exc}")

    # ---- Tushgan arizalar ---- #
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

