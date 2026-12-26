import asyncio
import os
import re
import secrets
from pathlib import Path
from typing import Literal, Optional

import httpx
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, Field

load_dotenv(Path(__file__).resolve().parent / ".env", override=True)

SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
if SUPABASE_URL.endswith("/rest/v1"):
    SUPABASE_URL = SUPABASE_URL[: -len("/rest/v1")].rstrip("/")

SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
ADMIN_API_KEY = os.getenv("ADMIN_API_KEY", "").strip()

# ==========================================================
# SOYABON AI — MALIKA SOZLAMALARI
# ==========================================================
MAX_IMAGE_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB
ALLOWED_MIME_TYPES = {"image/jpeg", "image/png", "image/webp"}

REGION_BY_PLATE_PREFIX = {
    "01": "Toshkent shahri",
    "10": "Toshkent viloyati",
    "20": "Sirdaryo viloyati",
    "25": "Jizzax viloyati",
    "30": "Samarqand viloyati",
    "40": "Farg'ona viloyati",
    "50": "Namangan viloyati",
    "60": "Andijon viloyati",
    "70": "Qashqadaryo viloyati",
    "75": "Surxondaryo viloyati",
    "80": "Buxoro viloyati",
    "85": "Navoiy viloyati",
    "90": "Xorazm viloyati",
    "95": "Qoraqalpog'iston Respublikasi",
}

# 2026-yil 1-yanvardan amal qiluvchi yengil avto OSAGO bazaviy narxlari (so'm)
TASHKENT_OSAGO_2026 = 192_000   # Toshkent shahri (01) va viloyati (10)
REGIONS_OSAGO_2026 = 160_000    # Boshqa barcha viloyatlar
OSAGO_COVERAGE_2026 = 80_000_000

VEHICLE_MULTIPLIERS = {
    "yengil": 1.0,
    "yuk": 1.2,
    "avtobus": 1.2,
    "mototsikl": 0.6,
    "boshqa": 1.0,
}

MALIKA_SYSTEM_INSTRUCTION = """
Sen "SoyabonAI" InsurTech platformasidagi Malika — samimiy, aqlli va aniq AI-Maslahatchisan.
Vazifang: foydalanuvchi yuklagan O'zbekiston avtomobil texpasporti (eski laminatsiya yoki yangi plastik karta) rasmidan ma'lumotlarni xatosiz o'qib, faqat berilgan JSON sxemada qaytarish.

Qoidalar:
1. Agar rasm texpasport bo'lmasa yoki juda xira bo'lib hech narsa o'qilmasa, `hujjat_haqiqiymi=false` qilib, sababini `malika_xabari` maydonida muloyim o'zbek tilida tushuntir.
2. Ko'rinmayotgan yoki boshqa tarafda qolib ketgan maydonlarni taxmin qilma — ularni `null` qoldir.
3. Yangi plastik texpasportda ayrim ma'lumotlar ikkinchi tarafda bo'lsa, `qoshimcha_taraf_kerak=true` qil.
4. `davlat_raqami` ni bo'sh joysiz va katta harflarda yoz (masalan: "01A123BC" yoki "90A456DE").
5. `transport_turi` ni faqat quyidagilardan biriga ajrat: "yengil", "yuk", "avtobus", "mototsikl", "boshqa".
6. `malika_xabari` maydonida mijozga 1-2 jumlada samimiy, tushunarli o'zbek tilida javob yoz.
"""

app = FastAPI(title="AI Veb-Ilova Backend")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
    allow_headers=["*"],
)


# ==========================================================
# MAVJUD SXEMALAR VA YORDAMCHI FUNKSIYALAR
# ==========================================================
class ProjectInput(BaseModel):
    slug: str = Field(..., min_length=2, max_length=60)
    name: str = Field(..., min_length=1, max_length=120)
    telegram_chat_id: Optional[str] = Field(default=None, max_length=40)
    html_code: Optional[str] = Field(default=None)


class LeadInput(BaseModel):
    customer_name: str = Field(..., min_length=1, max_length=120)
    phone: str = Field(..., min_length=7, max_length=30)
    note: Optional[str] = Field(default="", max_length=1000)


class LeadStatusUpdate(BaseModel):
    status: str = Field(..., min_length=1, max_length=40)


def verify_admin_key(x_admin_key: Optional[str] = Header(default=None)):
    if not ADMIN_API_KEY:
        raise HTTPException(
            status_code=500,
            detail="ADMIN_API_KEY server sozlamalarida (.env / environment) kiritilmagan.",
        )
    if not x_admin_key or not secrets.compare_digest(x_admin_key.strip(), ADMIN_API_KEY):
        raise HTTPException(
            status_code=401,
            detail="Admin kaliti noto'g'ri yoki yuborilmagan (X-Admin-Key).",
        )


def supabase_headers() -> dict:
    if not SUPABASE_URL or not SUPABASE_SERVICE_ROLE_KEY:
        raise HTTPException(
            status_code=500,
            detail="SUPABASE_URL yoki SUPABASE_SERVICE_ROLE_KEY sozlanmagan.",
        )
    if not SUPABASE_URL.startswith(("http://", "https://")):
        raise HTTPException(
            status_code=500,
            detail="SUPABASE_URL 'https://' bilan boshlanishi kerak.",
        )

    headers = {
        "apikey": SUPABASE_SERVICE_ROLE_KEY,
        "Content-Type": "application/json",
        "Prefer": "return=representation",
    }
    if not SUPABASE_SERVICE_ROLE_KEY.startswith("sb_secret_"):
        headers["Authorization"] = f"Bearer {SUPABASE_SERVICE_ROLE_KEY}"
    return headers


# ==========================================================
# MALIKA (AI-MASLAHATCHI) SXEMALARI VA FUNKSIYALARI
# ==========================================================
class TexpasportData(BaseModel):
    hujjat_haqiqiymi: bool = Field(description="Rasm haqiqiy O'zbekiston texpasportimi?")
    qoshimcha_taraf_kerak: bool = Field(
        default=False,
        description="Hudud yoki egasi ma'lumoti uchun ikkinchi taraf rasmi kerakmi?",
    )
    davlat_raqami: Optional[str] = Field(default=None)
    marka_model: Optional[str] = Field(default=None)
    ishlab_chiqarilgan_yil: Optional[int] = Field(default=None)
    transport_turi: Literal["yengil", "yuk", "avtobus", "mototsikl", "boshqa"] = Field(
        default="yengil"
    )
    rangi: Optional[str] = Field(default=None)
    kuzov_vin: Optional[str] = Field(default=None)
    dvigatel_raqami: Optional[str] = Field(default=None)
    texpasport_seriya_raqam: Optional[str] = Field(default=None)
    egasi_fish: Optional[str] = Field(default=None)
    manzil_hudud: Optional[str] = Field(default=None)
    malika_xabari: str = Field(description="Mijozga o'zbek tilida qisqa va samimiy xabar")


class PartnerOffer(BaseModel):
    kompaniya: str
    reyting: float
    narx_som: int
    qoplama_summasi_som: int
    afzallik: str
    tolov_tezligi: str


class OsagoQuoteResult(BaseModel):
    hudud_nomi: str
    hudud_kodi: Optional[str]
    hudud_tasdiqlash_kerak: bool
    muddat_oy: int
    haydovchilar_cheklanmagan: bool
    taxminiy_narx_som: int
    narx_eslatma: str
    takliflar: list[PartnerOffer]


class OsagoQuoteResponse(BaseModel):
    success: bool
    texpasport: TexpasportData
    osago: Optional[OsagoQuoteResult] = None


def get_gemini_model() -> str:
    return os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash"


def get_gemini_client() -> genai.Client:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise HTTPException(
            status_code=500,
            detail="Serverda GEMINI_API_KEY sozlanmagan. Render Environment bo'limiga qo'shing.",
        )
    return genai.Client(api_key=api_key)


def detect_region(
    davlat_raqami: Optional[str],
    manzil_hudud: Optional[str],
    hudud_qolda: Optional[str],
) -> tuple[str, Optional[str], bool]:
    if hudud_qolda:
        q = hudud_qolda.strip().lower()
        if "toshkent" in q:
            return hudud_qolda.strip(), "01" if "shahar" in q or "shahri" in q else "10", False
        return hudud_qolda.strip(), None, False

    if davlat_raqami:
        cleaned = re.sub(r"[^0-9A-Za-z]", "", davlat_raqami.upper())
        prefix = cleaned[:2]
        if prefix in REGION_BY_PLATE_PREFIX:
            return REGION_BY_PLATE_PREFIX[prefix], prefix, False

    if manzil_hudud:
        text = re.sub(r"[‘’`ʻʼ]", "'", manzil_hudud.lower())
        if "toshkent" in text or "ташкент" in text:
            if "vil" in text or "обл" in text:
                return "Toshkent viloyati", "10", False
            return "Toshkent shahri", "01", False
        for code, region_name in REGION_BY_PLATE_PREFIX.items():
            short_name = region_name.split()[0].lower()
            if short_name in text:
                return region_name, code, False

    return "Aniqlanmadi (viloyatlar bazasida)", None, True


def calculate_osago_2026(
    texpasport: TexpasportData,
    muddat_oy: int,
    cheklanmagan_haydovchilar: bool,
    hudud_qolda: Optional[str],
) -> OsagoQuoteResult:
    hudud_nomi, hudud_kodi, hudud_tasdiqlash_kerak = detect_region(
        texpasport.davlat_raqami,
        texpasport.manzil_hudud,
        hudud_qolda,
    )

    is_tashkent = hudud_kodi in ("01", "10") or "toshkent" in hudud_nomi.lower()
    base_price = TASHKENT_OSAGO_2026 if is_tashkent else REGIONS_OSAGO_2026

    multiplier = VEHICLE_MULTIPLIERS.get(texpasport.transport_turi, 1.0)
    if muddat_oy == 6:
        multiplier *= 0.7
    if cheklanmagan_haydovchilar:
        multiplier *= 3.0

    final_price = round((base_price * multiplier) / 1000) * 1000

    takliflar = [
        PartnerOffer(
            kompaniya="O'zbekinvest",
            reyting=4.9,
            narx_som=final_price,
            qoplama_summasi_som=OSAGO_COVERAGE_2026,
            afzallik="Davlat ulushi yuqori va 24/7 assistans",
            tolov_tezligi="O'rtacha 3–5 ish kuni",
        ),
        PartnerOffer(
            kompaniya="Kapital Sug'urta",
            reyting=4.8,
            narx_som=final_price,
            qoplama_summasi_som=OSAGO_COVERAGE_2026,
            afzallik="Bobur AI bilan tezkor ariza yuborish",
            tolov_tezligi="O'rtacha 4–6 ish kuni",
        ),
        PartnerOffer(
            kompaniya="Gross Insurance",
            reyting=4.7,
            narx_som=final_price,
            qoplama_summasi_som=OSAGO_COVERAGE_2026,
            afzallik="Sayohat va Mini-KASKO ga 10% bonus (demo)",
            tolov_tezligi="O'rtacha 5–7 ish kuni",
        ),
    ]

    note = (
        "Yengil avtomobil, 12 oy va cheklangan haydovchilar uchun 2026-yilgi bazaviy tarif."
        if texpasport.transport_turi == "yengil" and muddat_oy == 12 and not cheklanmagan_haydovchilar
        else "Demo hisob-kitob: yakuniy narx hamkor sug'urta kompaniyasi API si orqali tasdiqlanadi."
    )

    return OsagoQuoteResult(
        hudud_nomi=hudud_nomi,
        hudud_kodi=hudud_kodi,
        hudud_tasdiqlash_kerak=hudud_tasdiqlash_kerak,
        muddat_oy=muddat_oy,
        haydovchilar_cheklanmagan=cheklanmagan_haydovchilar,
        taxminiy_narx_som=final_price,
        narx_eslatma=note,
        takliflar=takliflar,
    )


async def extract_texpasport_with_gemini(image_bytes: bytes, mime_type: str) -> TexpasportData:
    client = get_gemini_client()
    model_name = get_gemini_model()
    prompt = (
        "Ushbu texpasport rasmini diqqat bilan o'qi va barcha ko'ringan ma'lumotlarni "
        "JSON sxema bo'yicha chiqarib ber."
    )

    last_error = None
    for attempt in range(2):
        try:
            response = await asyncio.to_thread(
                client.models.generate_content,
                model=model_name,
                contents=[
                    types.Part.from_bytes(data=image_bytes, mime_type=mime_type),
                    prompt,
                ],
                config=types.GenerateContentConfig(
                    system_instruction=MALIKA_SYSTEM_INSTRUCTION,
                    response_mime_type="application/json",
                    response_schema=TexpasportData,
                    temperature=0.1,
                ),
            )
            if not response.text:
                raise HTTPException(
                    status_code=502,
                    detail="Malika (AI) rasmdan bo'sh javob qaytardi. Yorug'roq rasm yuklang.",
                )
            return TexpasportData.model_validate_json(response.text)

        except genai_errors.APIError as exc:
            last_error = exc
            code = getattr(exc, "code", None)
            if code in (503, 429) and attempt == 0:
                await asyncio.sleep(1.5)
                continue
            if code == 404:
                raise HTTPException(
                    status_code=502,
                    detail=f"Tanlangan Gemini modeli ({model_name}) topilmadi. GEMINI_MODEL ni tekshiring.",
                )
            raise HTTPException(
                status_code=502,
                detail="AI xizmati vaqtincha band. Bir necha soniyadan so'ng qayta urinib ko'ring.",
            )
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(
                status_code=500,
                detail=f"Rasmni tahlil qilishda kutilmagan xatolik: {str(exc)}",
            )

    raise HTTPException(status_code=503, detail=f"AI javob bermadi: {last_error}")


# ==========================================================
# ENDPOINTLAR
# ==========================================================
@app.get("/health")
def health_check():
    return {"status": "ok"}


@app.post("/api/malika/osago-quote", response_model=OsagoQuoteResponse, tags=["Malika AI-Maslahatchi"])
async def malika_osago_quote(
    file: UploadFile = File(..., description="Texpasport rasmi (JPG, PNG yoki WEBP)"),
    muddat_oy: int = Form(12, description="6 yoki 12 oy"),
    cheklanmagan_haydovchilar: bool = Form(False, description="Haydovchilar soni cheklanmaganmi?"),
    hudud_qolda: Optional[str] = Form(None, description="Ixtiyoriy: mijoz tanlagan hudud"),
):
    if muddat_oy not in (6, 12):
        raise HTTPException(status_code=400, detail="Sug'urta muddati faqat 6 yoki 12 oy bo'lishi kerak.")

    mime_type = (file.content_type or "").lower()
    if mime_type == "image/jpg":
        mime_type = "image/jpeg"
    if mime_type not in ALLOWED_MIME_TYPES:
        raise HTTPException(
            status_code=400,
            detail="Faqat JPG, PNG yoki WEBP formatidagi texpasport rasmini yuklang.",
        )

    image_bytes = await file.read()
    if not image_bytes:
        raise HTTPException(status_code=400, detail="Yuklangan fayl bo'sh.")
    if len(image_bytes) > MAX_IMAGE_SIZE_BYTES:
        raise HTTPException(
            status_code=413,
            detail="Rasm hajmi 5 MB dan oshmasligi kerak. Kichikroq rasm yuklang.",
        )

    texpasport = await extract_texpasport_with_gemini(image_bytes, mime_type)

    if not texpasport.hujjat_haqiqiymi:
        return OsagoQuoteResponse(success=False, texpasport=texpasport, osago=None)

    osago = calculate_osago_2026(
        texpasport=texpasport,
        muddat_oy=muddat_oy,
        cheklanmagan_haydovchilar=cheklanmagan_haydovchilar,
        hudud_qolda=hudud_qolda,
    )

    if osago.hudud_tasdiqlash_kerak:
        texpasport.malika_xabari += (
            " Hudud raqami aniq ko'rinmadi — iltimos, Toshkent yoki viloyatni qo'lda tanlang."
        )

    return OsagoQuoteResponse(success=True, texpasport=texpasport, osago=osago)


@app.get("/sites/{project_slug}", response_class=HTMLResponse)
async def view_site(project_slug: str):
    headers = supabase_headers()

    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.get(
            f"{SUPABASE_URL}/rest/v1/projects",
            headers=headers,
            params={
                "slug": f"eq.{project_slug}",
                "select": "slug,name,html_code",
                "limit": "1",
            },
        )
        if resp.status_code != 200:
            raise HTTPException(
                status_code=502,
                detail=f"Saytni o'qishda xato: {resp.text}",
            )

        projects = resp.json()
        if not projects or not projects[0].get("html_code"):
            raise HTTPException(
                status_code=404,
                detail="Bu loyiha uchun saqlangan HTML sayt topilmadi.",
            )

    html_code = re.sub(
        r"https?://(?:localhost|127\.0\.0\.1):8000/api/leads/",
        "/api/leads/",
        projects[0]["html_code"],
        flags=re.IGNORECASE,
    )
    return HTMLResponse(content=html_code)


@app.get("/api/projects", dependencies=[Depends(verify_admin_key)])
async def list_projects():
    headers = supabase_headers()

    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.get(
            f"{SUPABASE_URL}/rest/v1/projects",
            headers=headers,
            params={
                "select": "slug,name,telegram_chat_id",
                "limit": "200",
            },
        )
        if resp.status_code != 200:
            raise HTTPException(
                status_code=502,
                detail=f"Loyihalar ro'yxatini o'qishda xato: {resp.text}",
            )

        rows = resp.json()
        if not isinstance(rows, list):
            rows = []

    projects = []
    for row in rows:
        slug = row.get("slug", "")
        projects.append(
            {
                "slug": slug,
                "name": row.get("name", slug),
                "telegram_chat_id": row.get("telegram_chat_id") or "",
                "site_url": f"/sites/{slug}",
                "lead_endpoint": f"/api/leads/{slug}",
            }
        )
    projects.sort(key=lambda item: item["name"].lower())
    return {"ok": True, "count": len(projects), "projects": projects}


@app.get("/api/projects/{project_slug}", dependencies=[Depends(verify_admin_key)])
async def get_project(project_slug: str):
    headers = supabase_headers()

    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.get(
            f"{SUPABASE_URL}/rest/v1/projects",
            headers=headers,
            params={
                "slug": f"eq.{project_slug}",
                "select": "slug,name,telegram_chat_id,html_code",
                "limit": "1",
            },
        )
        if resp.status_code != 200:
            raise HTTPException(
                status_code=502,
                detail=f"Loyihani o'qishda xato: {resp.text}",
            )

        rows = resp.json()
        if not rows:
            raise HTTPException(status_code=404, detail="Bunday loyiha topilmadi.")
        project = rows[0]

    slug = project.get("slug", project_slug)
    return {
        "ok": True,
        "slug": slug,
        "name": project.get("name", slug),
        "telegram_chat_id": project.get("telegram_chat_id") or "",
        "html_code": project.get("html_code") or "",
        "site_url": f"/sites/{slug}",
        "lead_endpoint": f"/api/leads/{slug}",
    }


@app.post("/api/projects", dependencies=[Depends(verify_admin_key)])
async def save_project(payload: ProjectInput):
    slug = re.sub(r"[^a-z0-9-]+", "-", payload.slug.strip().lower()).strip("-")
    if len(slug) < 2:
        raise HTTPException(
            status_code=400,
            detail="Loyiha slug kamida 2 ta lotin harfi yoki raqamdan iborat bo'lsin.",
        )

    headers = supabase_headers()
    headers["Prefer"] = "resolution=merge-duplicates,return=representation"

    body = {
        "slug": slug,
        "name": payload.name.strip(),
    }
    if payload.telegram_chat_id and payload.telegram_chat_id.strip():
        body["telegram_chat_id"] = payload.telegram_chat_id.strip()
    if payload.html_code:
        body["html_code"] = payload.html_code

    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            f"{SUPABASE_URL}/rest/v1/projects",
            headers=headers,
            params={"on_conflict": "slug"},
            json=body,
        )
        if resp.status_code not in (200, 201):
            raise HTTPException(
                status_code=502,
                detail=f"Loyihani saqlashda xato: {resp.text}",
            )

        saved = resp.json()
        project = saved[0] if isinstance(saved, list) and saved else body

    return {
        "ok": True,
        "slug": project.get("slug", slug),
        "name": project.get("name", body["name"]),
        "site_url": f"/sites/{project.get('slug', slug)}",
        "lead_endpoint": f"/api/leads/{project.get('slug', slug)}",
    }


@app.get("/api/leads", dependencies=[Depends(verify_admin_key)])
async def list_leads(
    project_slug: Optional[str] = None,
    status: Optional[str] = None,
):
    headers = supabase_headers()
    params = {"select": "*", "limit": "200"}
    if project_slug and project_slug.strip():
        params["project_slug"] = f"eq.{project_slug.strip()}"
    if status and status.strip():
        params["status"] = f"eq.{status.strip()}"

    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.get(
            f"{SUPABASE_URL}/rest/v1/leads",
            headers=headers,
            params=params,
        )
        if resp.status_code != 200:
            raise HTTPException(
                status_code=502,
                detail=f"Arizalarni o'qishda xato: {resp.text}",
            )

        leads = resp.json()
        if not isinstance(leads, list):
            leads = []

    leads.sort(key=lambda row: str(row.get("created_at") or ""), reverse=True)
    return {"ok": True, "count": len(leads), "leads": leads}


@app.post("/api/leads/{project_slug}")
async def create_lead(project_slug: str, payload: LeadInput):
    headers = supabase_headers()

    async with httpx.AsyncClient(timeout=15.0) as client:
        proj_resp = await client.get(
            f"{SUPABASE_URL}/rest/v1/projects",
            headers=headers,
            params={
                "slug": f"eq.{project_slug}",
                "select": "slug,name,telegram_chat_id",
                "limit": "1",
            },
        )
        if proj_resp.status_code != 200:
            raise HTTPException(
                status_code=502,
                detail=f"Supabase project o'qishda xato: {proj_resp.text}",
            )

        projects = proj_resp.json()
        if not projects:
            raise HTTPException(status_code=404, detail="Bunday loyiha topilmadi.")
        project = projects[0]

        lead_body = {
            "project_slug": project_slug,
            "customer_name": payload.customer_name.strip(),
            "phone": payload.phone.strip(),
            "note": (payload.note or "").strip(),
            "status": "yangi",
        }
        lead_resp = await client.post(
            f"{SUPABASE_URL}/rest/v1/leads",
            headers=headers,
            json=lead_body,
        )
        if lead_resp.status_code not in (200, 201):
            raise HTTPException(
                status_code=502,
                detail=f"Ariza saqlashda xato: {lead_resp.text}",
            )

        saved = lead_resp.json()
        lead_id = saved[0]["id"] if isinstance(saved, list) and saved else None

        telegram_sent = False
        telegram_error = None
        chat_id = project.get("telegram_chat_id")

        if TELEGRAM_BOT_TOKEN and chat_id:
            text = (
                f"Yangi ariza — {project.get('name', project_slug)}\n"
                f"Ism: {lead_body['customer_name']}\n"
                f"Telefon: {lead_body['phone']}\n"
                f"Izoh: {lead_body['note'] or '-'}"
            )
            try:
                tg_resp = await client.post(
                    f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
                    json={"chat_id": str(chat_id), "text": text},
                )
                if tg_resp.status_code == 200:
                    telegram_sent = True
                else:
                    telegram_error = tg_resp.text
            except Exception as exc:
                telegram_error = str(exc)

    return {
        "ok": True,
        "lead_id": lead_id,
        "telegram_sent": telegram_sent,
        "telegram_error": telegram_error,
    }


@app.patch("/api/leads/{lead_id}", dependencies=[Depends(verify_admin_key)])
async def update_lead_status(lead_id: str, payload: LeadStatusUpdate):
    new_status = payload.status.strip().lower()
    if not new_status:
        raise HTTPException(status_code=400, detail="Holat bo'sh bo'lmasligi kerak.")

    headers = supabase_headers()
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.patch(
            f"{SUPABASE_URL}/rest/v1/leads",
            headers=headers,
            params={"id": f"eq.{lead_id}"},
            json={"status": new_status},
        )
        if resp.status_code == 400:
            raise HTTPException(
                status_code=400,
                detail=f"Holatni yangilashda xato: {resp.text}",
            )
        if resp.status_code not in (200, 204):
            raise HTTPException(
                status_code=502,
                detail=f"Supabase yangilashda xato: {resp.text}",
            )

        updated = resp.json() if resp.status_code == 200 and resp.text else []
        if not updated:
            raise HTTPException(status_code=404, detail="Bunday ariza topilmadi.")

    return {"ok": True, "lead": updated[0]}
