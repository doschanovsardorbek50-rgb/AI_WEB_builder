import asyncio
import os
import re
from typing import Literal, Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, Field

MAX_IMAGE_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB
ALLOWED_MIME_TYPES = {"image/jpeg", "image/png", "image/webp"}

# O'zbekiston avtomobil davlat raqami hudud kodlari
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
2. Ko'rinmayotgan yoki boshqa tarafda qolib ketgan maydonlarni taxmin qilma — `null` qoldir.
3. Yangi plastik texpasportda ayrim ma'lumotlar ikkinchi tarafda bo'lsa, `qoshimcha_taraf_kerak=true` qil.
4. `davlat_raqami` ni bo'sh joysiz va katta harflarda yoz (masalan: "01A123BC" yoki "90A456DE").
5. `transport_turi` ni faqat quyidagilardan biriga ajrat: "yengil", "yuk", "avtobus", "mototsikl", "boshqa".
6. `malika_xabari` maydonida mijozga 1-2 jumlada samimiy, tushunarli o'zbek tilida javob yoz.
"""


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
        text = manzil_hudud.lower()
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


router = APIRouter(prefix="/api/malika", tags=["Malika AI-Maslahatchi"])


@router.post("/osago-quote", response_model=OsagoQuoteResponse)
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
