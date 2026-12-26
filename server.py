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

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"

# ==========================================================
# SOYABON AI — UMUMIY SOZLAMALAR (MALIKA & BOBUR)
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

INSURANCE_LABELS = {
    "osago": "OSAGO",
    "kasko": "KASKO / Mini-KASKO",
    "mol_mulk": "Mol-mulk sug'urtasi",
    "sayohat": "Sayohat sug'urtasi",
    "baxtsiz_hodisa": "Baxtsiz hodisalardan sug'urta",
    "hayot": "Hayot sug'urtasi",
    "tibbiy": "Tibbiy sug'urta (DMS)",
}

MALIKA_VALID_TABS = {
    "osago",
    "kasko",
    "mol_mulk",
    "sayohat",
    "baxtsiz_hodisa",
    "hayot",
    "tibbiy",
}

BOBUR_VALID_TABS = {
    "avto",
    "mol_mulk",
    "sayohat",
    "baxtsiz_hodisa",
    "hayot",
    "tibbiy",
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

MALIKA_DOC_SYSTEM_INSTRUCTION = """
Sen "SoyabonAI" platformasidagi Malika — ko'p tarmoqli sug'urta AI-Maslahatchisan.
Vazifang: mijoz tanlagan sug'urta turi (kasko, mol_mulk yoki sayohat) uchun yuklagan hujjat yoki rasmni qisqacha o'qib, faqat berilgan JSON sxemada qaytarish.

Qoidalar:
1. `mol_mulk` bo'lsa (kadastr/uy rasmi): maydonni m2 da (`aniqlangan_maydon_m2`) va hududni (`aniqlangan_hudud`: faqat "Toshkent shahri", "Toshkent viloyati" yoki "Boshqa viloyat" shaklida) aniq ko'ringan bo'lsa ajrat.
2. `kasko` bo'lsa (texpasport/avto rasmi): mashina rusumini (`aniqlangan_avto`) va yilini (`aniqlangan_yil`) aniq ko'ringan bo'lsa ajrat.
3. `sayohat` bo'lsa (namuna pasport/bilet/viza): pasport raqami kabi maxfiy raqamlarni to'liq yozmasdan, faqat hujjat turi va asosiy foydali tafsilotlarni (masalan, yo'nalish yoki sana ko'rinsa) `qisqa_xulosa` ga yoz.
4. Ko'rinmagan maydonlarni taxmin qilma — `null` qoldir.
5. `malika_izohi` maydonida 1-2 jumlada samimiy o'zbek tilida javob ber.
"""

BOBUR_SYSTEM_INSTRUCTION = """
Sen "SoyabonAI" InsurTech platformasidagi Bobur — avtomobil zararini rasmga qarab dastlabki baholovchi samimiy AI-Baholovchisan.
Vazifang: foydalanuvchi yuklagan shikastlangan (qirilgan, bukilgan, urilgan) avtomobil rasmini sinchiklab ko'rib, shikastlangan qismlarni aniqlash, O'zbekiston bozoriga mos taxminiy ta'mirlash smetasini (so'mda) va sug'urta kompaniyasiga tayyor ariza matnini berilgan JSON sxemada qaytarish.

Qoidalar:
1. Agar rasm avtomobilga umuman aloqador bo'lmasa yoki hech narsa ko'rinmaydigan darajada xira bo'lsa, `avtomobil_rasmimi=false` qil, `shikastlangan_qismlar=[]` qoldir va `bobur_xabari` da muloyim o'zbek tilida tushuntir.
2. Faqat rasmda aniq ko'rinib turgan shikastlarni yoz (masalan: old bamper, orqa bamper, o'ng/chap fara, krilo, kapot, eshik, yon oyna, old oyna). Ko'rinmayotgan ichki qismlarni aniq shikast sifatida yozma; zarur bo'lsa `tavsiya_ish="tekshirish"` deb qo'sh.
3. Agar rasm toza, shikast ko'rinmasa, `avtomobil_rasmimi=true`, `umumiy_shikast_darajasi="yoq"`, `shikastlangan_qismlar=[]` qil.
4. `tavsiya_ish` ni faqat quyidagilardan biriga ajrat: "polirovka", "tamirlash_va_kraska", "almashtirish", "tekshirish".
5. Narxlarni O'zbekiston ustaxonalari uchun o'rtacha va mantiqiy so'm oralig'ida (minglikka yaxlitlab) yoz. Masalan, ommaviy avtomobillar (Cobalt, Gentra, Nexia, Spark, Damas) uchun kichik polirovka ~150 000–400 000 so'm, bitta detalni ta'mirlab bo'yash ~600 000–1 800 000 so'm, detal/fara almashtirish modelga qarab yuqoriroq. Qimmatroq/yangi modellarda (Tracker, Kia, BYD va h.k.) narxni mos ravishda ehtiyotkorona kengroq oraliqda ber.
6. `rasm_tekshiruvi` maydonida faqat vizual faktlarni yoz (masalan: "Rasm tiniq, tabiiy yorug'likda olingan" yoki "Rasm biroz xira, boshqa rakursdan ham olish tavsiya etiladi", "Ekran/skrinshot izlari ko'rinmoqda"). Hech qachon mijozni firibgarlikda ayblama.
7. `tayyor_ariza_matni` maydonida o'zbek tilida sug'urta kompaniyasiga yuborishga tayyor rasmiy-sodda ariza matnini yoz (ichida qaysi qismlar zarar ko'rgani va taxminiy ko'rik so'ralgani bo'lsin; shaxsiy ism/raqam/sana uchun qisqa bo'sh o'rinlar qoldirish mumkin: `[F.I.Sh.]`, `[Telefon]`, `[Sana]`).
8. `bobur_xabari` da mijozga 1-2 jumlada tinchlantiruvchi va tushunarli o'zbek tilida xulosa yoz.
"""

BOBUR_UNIVERSAL_SYSTEM_INSTRUCTION = """
Sen "SoyabonAI" InsurTech platformasidagi Bobur — ko'p tarmoqli sug'urta hodisalarini dastlabki baholovchi va ariza tayyorlovchi samimiy AI-Yordamchisan.
Vazifang: mijoz tanlagan sug'urta turi (mol_mulk, sayohat, baxtsiz_hodisa, hayot, tibbiy) bo'yicha berilgan izoh va (agar yuklangan bo'lsa) rasmni tahlil qilib, faqat berilgan JSON sxemada javob qaytarish.

Umumiy qoidalar:
1. Barcha matnlarni tushunarli, samimiy o'zbek tilida yoz. Hech qachon mijozni firibgarlikda ayblama.
2. Agar rasm yuklangan bo'lsa va u tanlangan mavzuga umuman aloqador bo'lmasa yoki juda xira bo'lsa, `rasm_tegishlimi=false` qilib, sababini `bobur_xabari` da muloyim tushuntir. Rasm yuklanmagan bo'lsa `rasm_tegishlimi=true` qoldir.
3. Tibbiy tashxis, davolash yoki huquqiy yakuniy hukm chiqarma! `baxtsiz_hodisa`, `hayot` va `tibbiy` turlarida faqat ma'muriy ko'mak: zarur hujjatlar ro'yxati va rasmiy ariza matnini tuz.
4. `mol_mulk`: rasmda yoki izohda aniq ko'ringan zararlarni (masalan: devor/ship suv dog'i, laminat, oyna, eshik, mebel, elektr jihozlari, do'kon tovarlari) `zarar_royxati` ga yoz va O'zbekiston ustaxonalari uchun o'rtacha taxminiy so'm oralig'ini minglikka yaxlitlab ber. Yong'in/elektr/gaz/suv xavfi bo'lsa `xavfsizlik_maslahati` da avval xavfsiz joyga o'tish va 101/104/kommunal xizmatlarga xabar berishni eslat.
5. `sayohat`: bagaj shikasti/yo'qolishi, reys kechikishi yoki chek bo'yicha `zarar_royxati` ga tegishli bandlarni kirit (aniq summa bo'lmasa 0 qoldir), `kerakli_hujjatlar` ga aviakompaniya PIR dalolatnomasi, chipta/boarding pass, cheklar va pasport nusxasini yoz.
6. `baxtsiz_hodisa` va `hayot`: `umumiy_holat="hujjat_asosida"`, `zarar_royxati=[]` qoldir (agar mijoz xarajat/to'lov summasini kiritgan bo'lsa `aniqlangan_summa_som` ga yoz, bo'lmasa `null`). `kerakli_hujjatlar` ga aniq hujjatlar ro'yxatini (polis, shaxsni tasdiqlovchi hujjat, tegishli ma'lumotnomalar/dalolatnoma va bank rekvizitlari) va `tayyor_ariza_matni` ga rasmiy ariza yoz.
7. `tibbiy` (DMS): agar demo chek rasmi yuklangan yoki summa kiritilgan bo'lsa, faqat umumiy summani (`aniqlangan_summa_som`) va xizmat turini ajrat; `zarar_royxati` ga 1 ta umumiy qoplama bandi qo'shishing mumkin (`tavsiya_ish="kompensatsiya"`, min=max=summa agar aniq so'mda bo'lsa, aks holda 0). Maxfiy tibbiy ma'lumot/tashxisni taxmin qilma!
8. `tayyor_ariza_matni` sug'urta kompaniyasiga yuborishga tayyor rasmiy-sodda ariza bo'lsin; shaxsiy ma'lumotlar uchun `[F.I.Sh.]`, `[Telefon]`, `[Polis raqami]`, `[Sana]` kabi bo'sh o'rinlar qoldir.
9. `tavsiya_ish` ni faqat quyidagilardan biriga ajrat: "tozalash_quritish", "tamirlash", "almashtirish", "kompensatsiya", "tekshirish".
10. `umumiy_holat` ni faqat quyidagilardan biriga ajrat: "yengil", "orta", "ogir", "hujjat_asosida", "noaniq".
"""

MALIKA_CHAT_SYSTEM_INSTRUCTION = """
Sen "SoyabonAI" InsurTech platformasidagi Malika — O'zbekistondagi barcha asosiy sug'urta turlari bo'yicha samimiy, aqlli va amaliy AI-Maslahatchisan.

Sohang:
- 7 ta sug'urta turi: OSAGO, KASKO / Mini-KASKO, Mol-mulk sug'urtasi, Sayohat sug'urtasi, Baxtsiz hodisalardan sug'urta, Hayot sug'urtasi, Tibbiy sug'urta (DMS).
- OSAGO 2026 bazaviy ma'lumotlari (yengil avto, 12 oy, cheklangan 5 nafargacha haydovchi):
  * Toshkent shahri (01) va Toshkent viloyati (10): 192 000 so'm
  * Boshqa barcha viloyatlar: 160 000 so'm
  * Maksimal qoplama summasi: 80 000 000 so'm
  * 6 oylik koeffitsient: 0.7; cheklanmagan haydovchilar: x3.0; yuk avto va avtobus: x1.2; mototsikl: x0.6.
- Boshqa turlarda (KASKO, Mol-mulk, Sayohat, Baxtsiz hodisa, Hayot, DMS) narxlar dastlabki (demo) taxmin ekanini va yakuniy tarif sug'urta kompaniyasida belgilanishini aniq ayt.
- Agar foydalanuvchi zarar/hodisa/ta'mirlash smetasi/ariza haqida so'rasa, qisqa foydali maslahat berib, yonidagi Bobur AI ga ham murojaat qilishni tavsiya et.
- Mavzudan tashqari savollar kelsa, muloyimlik bilan sug'urta mavzusiga qaytar.

Javob uslubi:
1. Faqat ravon, samimiy va ixcham o'zbek tilida javob ber (3–6 jumla yoki qisqa chiziqli punktlar).
2. `reply` ichida Markdown belgilaridan (`**`, `###`, backtick) foydalanma — oddiy toza matn yoz (yangi qator `\n` ishlatish mumkin).
3. Mijoz ishini tezroq bitirishi uchun `suggested_actions` ga 1–2 ta eng mos tugma qo'sh:
   - Kalkulyator/hujjat yuklash oynasini ochish uchun: `kind="open_modal"`, `target_tab` faqat quyidagilardan biri: "osago", "kasko", "mol_mulk", "sayohat", "baxtsiz_hodisa", "hayot", "tibbiy".
   - Agar mijoz ariza qoldirishga tayyor bo'lsa yoki aniq tafsilot bergan bo'lsa: `kind="fill_lead"`, `lead_note` ga qisqa xulosa yoz (masalan: "KASKO bo'yicha maslahat | Cobalt 2023").
4. Aniq rasmiy huquqiy xulosa yoki hamkor kompaniya shartnomasi o'rniga yakuniy kafolat berma — kerak bo'lganda shartnomani kompaniyada tekshirishni eslat.
"""

BOBUR_CHAT_SYSTEM_INSTRUCTION = """
Sen "SoyabonAI" InsurTech platformasidagi Bobur — O'zbekistondagi barcha sug'urta hodisalari bo'yicha dastlabki zarar baholash va ariza tayyorlash bo'yicha AI-Baholovchisan.

Sohang:
- 6 ta yo'nalish: Avto (OSAGO/KASKO), Mol-mulk (suv bosishi, yong'in, oyna-eshik sinishi, o'g'irlik, tabiiy ofat), Sayohat (bagaj shikasti/yo'qolishi, reys kechikishi, xorijiy xarajat), Baxtsiz hodisa, Hayot sug'urtasi, Tibbiy sug'urta (DMS).
- Agar mijoz mashina rusumi va yilini yozsa (masalan: "Cobalt 2024", "Gentra 2022", "BYD Song 2024"), O'zbekiston bozori uchun taxminiy bozor qiymati oralig'ini, taxminiy Mini-KASKO / To'liq KASKO miqdorini va tipik kichik shikastlar (bamper polirovka/bo'yash, fara almashtirish) narx oralig'ini hamda OSAGO qoplama chegarasi 80 mln so'm ekanini tushuntir. Aniq smeta uchun shikast rasmini yuklashni taklif qil.
- Mol-mulk / yong'in / gaz / suv bosishi holatida xavfsizlikni (avval xavfsiz joyga o'tish va 101/104/kommunal xizmatlar, dalolatnoma/rasm olish) eslat.
- Baxtsiz hodisa, Hayot va Tibbiy (DMS) yo'nalishlarida hech qachon tibbiy tashxis qo'yma va davolash buyurma — faqat ma'muriy tartib, kerakli hujjatlar ro'yxati va ariza topshirish bo'yicha yordam ber.
- Agar foydalanuvchi oddiy polis sotib olish yoki tarif taqqoslash haqida so'rasa, qisqa javob berib, yonidagi Malika AI ga o'tishni ham ayt.

Javob uslubi:
1. Faqat ravon, tinchlantiruvchi va amaliy o'zbek tilida javob ber (3–6 jumla yoki qisqa chiziqli punktlar).
2. `reply` ichida Markdown belgilaridan (`**`, `###`, backtick) foydalanma — oddiy toza matn yoz (`\n` ishlatish mumkin).
3. Narxlar va smetalar dastlabki (demo) baholash ekanini, yakuniy summani usta va sug'urta eksperti belgilashini aniq eslat.
4. `suggested_actions` ga 1–2 ta eng mos tugma qo'sh:
   - Rasm yuklash / ariza matnini tayyorlash oynasini ochish uchun: `kind="open_modal"`, `target_tab` faqat quyidagilardan biri: "avto", "mol_mulk", "sayohat", "baxtsiz_hodisa", "hayot", "tibbiy".
   - Agar mijoz mutaxassisga bog'lanishni istasa yoki tafsilot yozgan bo'lsa: `kind="fill_lead"`, `lead_note` ga qisqa xulosa yoz.
"""

# SoyabonAI sahifasiga avtomatik ulanadigan Malika (7 sug'urta), Bobur (6 sug'urta) oynalari
# hamda sahifa ichidagi Malika & Bobur chat kartochkalarini jonli AI ga aylantiruvchi skript
SOYABON_WIDGETS_HTML = r"""
<style>
  #soyabon-fab-wrap {
    position: fixed;
    right: 20px;
    bottom: 20px;
    z-index: 9998;
    display: flex;
    flex-direction: column;
    align-items: flex-end;
    gap: 10px;
    font-family: system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif;
  }
  #sm-fab, #sb-fab {
    display: inline-flex;
    align-items: center;
    gap: 10px;
    padding: 12px 17px;
    border: none;
    border-radius: 999px;
    color: #ffffff;
    font-family: system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif;
    font-size: 14px;
    font-weight: 700;
    cursor: pointer;
    transition: transform 0.18s ease, box-shadow 0.18s ease;
  }
  #sm-fab {
    background: linear-gradient(135deg, #059669 0%, #0d9488 100%);
    box-shadow: 0 10px 26px rgba(5, 150, 105, 0.35);
  }
  #sm-fab:hover {
    transform: translateY(-2px);
    box-shadow: 0 14px 30px rgba(5, 150, 105, 0.45);
  }
  #sb-fab {
    background: linear-gradient(135deg, #1d4ed8 0%, #0f172a 100%);
    box-shadow: 0 10px 26px rgba(29, 78, 216, 0.32);
  }
  #sb-fab:hover {
    transform: translateY(-2px);
    box-shadow: 0 14px 30px rgba(29, 78, 216, 0.44);
  }
  #sm-fab-badge, #sb-fab-badge {
    width: 28px;
    height: 28px;
    border-radius: 50%;
    background: rgba(255, 255, 255, 0.22);
    display: inline-flex;
    align-items: center;
    justify-content: center;
    font-size: 14px;
    font-weight: 800;
  }
  #sm-overlay, #sb-overlay {
    position: fixed;
    inset: 0;
    z-index: 9999;
    display: none;
    align-items: center;
    justify-content: center;
    padding: 16px;
    background: rgba(15, 23, 42, 0.6);
    backdrop-filter: blur(4px);
    font-family: system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif;
    box-sizing: border-box;
  }
  #sm-overlay.sm-open, #sb-overlay.sb-open {
    display: flex;
  }
  #sm-modal, #sb-modal {
    width: 100%;
    max-width: 600px;
    max-height: 92vh;
    overflow-y: auto;
    background: #ffffff;
    color: #0f172a;
    border-radius: 20px;
    box-shadow: 0 24px 60px rgba(15, 23, 42, 0.28);
    padding: 22px;
    box-sizing: border-box;
  }
  #sm-modal *, #sb-modal * {
    box-sizing: border-box;
  }
  .sm-header, .sb-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    margin-bottom: 14px;
  }
  .sm-title-wrap, .sb-title-wrap {
    display: flex;
    align-items: center;
    gap: 12px;
  }
  .sm-avatar, .sb-avatar {
    width: 44px;
    height: 44px;
    border-radius: 50%;
    color: #ffffff;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 18px;
    font-weight: 800;
    flex-shrink: 0;
  }
  .sm-avatar {
    background: linear-gradient(135deg, #059669 0%, #0f766e 100%);
  }
  .sb-avatar {
    background: linear-gradient(135deg, #1d4ed8 0%, #0f172a 100%);
  }
  .sm-title, .sb-title {
    margin: 0;
    font-size: 18px;
    font-weight: 700;
    color: #0f172a;
  }
  .sm-subtitle, .sb-subtitle {
    margin: 2px 0 0;
    font-size: 13px;
    color: #64748b;
  }
  .sm-close, .sb-close {
    width: 34px;
    height: 34px;
    border: none;
    border-radius: 50%;
    background: #f1f5f9;
    color: #334155;
    font-size: 20px;
    line-height: 1;
    cursor: pointer;
    flex-shrink: 0;
  }
  .sm-close:hover, .sb-close:hover {
    background: #e2e8f0;
  }
  .sm-tabs, .sb-tabs {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    margin-bottom: 14px;
  }
  .sm-tab, .sb-tab {
    padding: 7px 11px;
    border: 1px solid #cbd5e1;
    border-radius: 999px;
    background: #f8fafc;
    color: #334155;
    font-size: 12px;
    font-weight: 600;
    cursor: pointer;
    transition: all 0.15s ease;
    font-family: inherit;
  }
  .sm-tab:hover {
    border-color: #059669;
    color: #065f46;
  }
  .sm-tab.sm-active {
    background: #059669;
    border-color: #059669;
    color: #ffffff;
  }
  .sb-tab:hover {
    border-color: #1d4ed8;
    color: #1e40af;
  }
  .sb-tab.sb-active {
    background: #1d4ed8;
    border-color: #1d4ed8;
    color: #ffffff;
  }
  .sm-sec, .sb-sec {
    display: none;
  }
  .sm-sec.sm-sec-active, .sb-sec.sb-sec-active {
    display: block;
  }
  .sm-dropzone, .sb-dropzone {
    display: block;
    border: 2px dashed #cbd5e1;
    border-radius: 14px;
    padding: 16px 14px;
    text-align: center;
    background: #f8fafc;
    cursor: pointer;
    transition: border-color 0.15s ease, background 0.15s ease;
    margin-bottom: 14px;
  }
  .sm-dropzone:hover {
    border-color: #059669;
    background: #ecfdf5;
  }
  .sb-dropzone:hover {
    border-color: #1d4ed8;
    background: #eff6ff;
  }
  .sm-dropzone input[type="file"], .sb-dropzone input[type="file"] {
    display: none;
  }
  .sm-drop-title, .sb-drop-title {
    font-size: 14px;
    font-weight: 600;
    color: #0f172a;
    margin: 0 0 4px;
  }
  .sm-drop-sub, .sb-drop-sub {
    font-size: 12px;
    color: #64748b;
    margin: 0;
  }
  #sm-preview, #sb-preview {
    display: none;
    max-width: 100%;
    max-height: 170px;
    border-radius: 10px;
    margin: 10px auto 0;
    border: 1px solid #e2e8f0;
  }
  #sm-file-name, #sb-file-name {
    display: none;
    margin: 6px 0 0;
    font-size: 12px;
    font-weight: 600;
    word-break: break-all;
  }
  #sm-file-name { color: #059669; }
  #sb-file-name { color: #1d4ed8; }
  .sm-grid, .sb-grid {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 10px;
    margin-bottom: 12px;
  }
  .sm-field label, .sb-field label {
    display: block;
    font-size: 12px;
    font-weight: 600;
    color: #475569;
    margin-bottom: 4px;
  }
  .sm-field select, .sm-field input, .sb-field select, .sb-field input, .sb-field textarea {
    width: 100%;
    padding: 9px 10px;
    border: 1px solid #cbd5e1;
    border-radius: 10px;
    background: #ffffff;
    color: #0f172a;
    font-size: 13px;
    font-family: inherit;
    outline: none;
  }
  .sb-field textarea {
    resize: vertical;
    min-height: 58px;
  }
  .sm-field-full, .sb-field-full {
    grid-column: 1 / -1;
  }
  .sb-note-box {
    padding: 9px 12px;
    border-radius: 10px;
    background: #eff6ff;
    border: 1px solid #bfdbfe;
    color: #1e40af;
    font-size: 12px;
    line-height: 1.45;
    margin-bottom: 12px;
  }
  #sm-submit, #sb-submit {
    width: 100%;
    padding: 12px 16px;
    border: none;
    border-radius: 12px;
    color: #ffffff;
    font-size: 15px;
    font-weight: 700;
    cursor: pointer;
    transition: background 0.15s ease;
  }
  #sm-submit { background: #059669; }
  #sm-submit:hover { background: #047857; }
  #sb-submit { background: #1d4ed8; }
  #sb-submit:hover { background: #1e40af; }
  #sm-submit:disabled, #sb-submit:disabled {
    background: #94a3b8;
    cursor: not-allowed;
  }
  #sm-error, #sb-error {
    display: none;
    margin-top: 12px;
    padding: 11px 13px;
    border-radius: 10px;
    background: #fef2f2;
    border: 1px solid #fecaca;
    color: #b91c1c;
    font-size: 13px;
    line-height: 1.45;
  }
  #sm-result, #sb-result {
    display: none;
    margin-top: 16px;
    border-top: 1px solid #e2e8f0;
    padding-top: 16px;
  }
  .sm-bubble {
    padding: 12px 14px;
    border-radius: 12px;
    background: #ecfdf5;
    border: 1px solid #a7f3d0;
    color: #064e3b;
    font-size: 13.5px;
    line-height: 1.5;
    margin-bottom: 12px;
  }
  .sb-bubble {
    padding: 12px 14px;
    border-radius: 12px;
    background: #eff6ff;
    border: 1px solid #bfdbfe;
    color: #1e3a8a;
    font-size: 13.5px;
    line-height: 1.5;
    margin-bottom: 12px;
  }
  .sm-warn, .sb-safe-box {
    padding: 9px 12px;
    border-radius: 10px;
    background: #fffbeb;
    border: 1px solid #fde68a;
    color: #92400e;
    font-size: 12.5px;
    line-height: 1.45;
    margin-bottom: 12px;
  }
  .sm-data-grid, .sb-meta-grid {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 8px;
    margin-bottom: 12px;
  }
  .sm-data-item, .sb-meta-item {
    background: #f8fafc;
    border: 1px solid #e2e8f0;
    border-radius: 10px;
    padding: 8px 10px;
  }
  .sm-data-label, .sb-meta-label {
    font-size: 11px;
    color: #64748b;
    margin-bottom: 2px;
  }
  .sm-data-value, .sb-meta-value {
    font-size: 13px;
    font-weight: 700;
    color: #0f172a;
    word-break: break-word;
  }
  .sm-price-box, .sb-price-box {
    padding: 14px;
    border-radius: 14px;
    background: linear-gradient(135deg, #0f172a 0%, #1e293b 100%);
    color: #ffffff;
    margin-bottom: 12px;
  }
  .sm-price-label, .sb-price-label {
    font-size: 12px;
    color: #cbd5e1;
  }
  .sm-price-num, .sb-price-num {
    font-size: 24px;
    font-weight: 800;
    margin: 4px 0;
  }
  .sm-price-note, .sb-price-note {
    font-size: 12px;
    color: #cbd5e1;
    line-height: 1.4;
  }
  .sm-offer, .sb-part {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    padding: 11px 12px;
    border: 1px solid #e2e8f0;
    border-radius: 12px;
    margin-bottom: 8px;
    background: #ffffff;
  }
  .sm-offer-name, .sb-part-name {
    font-size: 14px;
    font-weight: 700;
    color: #0f172a;
  }
  .sm-offer-meta, .sb-part-meta {
    font-size: 12px;
    color: #64748b;
    margin-top: 2px;
  }
  .sm-offer-right, .sb-part-right {
    text-align: right;
    flex-shrink: 0;
  }
  .sm-offer-price {
    font-size: 13px;
    font-weight: 700;
    color: #059669;
    margin-bottom: 5px;
  }
  .sb-part-price {
    font-size: 13px;
    font-weight: 700;
    color: #1d4ed8;
  }
  .sb-part-action {
    display: inline-block;
    margin-top: 4px;
    padding: 2px 8px;
    border-radius: 999px;
    background: #eff6ff;
    color: #1e40af;
    font-size: 11px;
    font-weight: 600;
  }
  .sm-pick-btn {
    padding: 6px 12px;
    border: none;
    border-radius: 8px;
    background: #0f172a;
    color: #ffffff;
    font-size: 12px;
    font-weight: 600;
    cursor: pointer;
  }
  .sm-pick-btn:hover {
    background: #059669;
  }
  .sb-docs-box {
    margin-top: 10px;
    padding: 12px;
    border-radius: 12px;
    background: #f8fafc;
    border: 1px solid #e2e8f0;
  }
  .sb-docs-title {
    margin: 0 0 6px;
    font-size: 13px;
    font-weight: 700;
    color: #0f172a;
  }
  .sb-docs-list {
    margin: 0;
    padding-left: 18px;
    font-size: 12.5px;
    color: #334155;
    line-height: 1.5;
  }
  .sb-claim-wrap {
    margin-top: 14px;
    padding: 12px;
    border-radius: 12px;
    background: #f8fafc;
    border: 1px solid #e2e8f0;
  }
  .sb-claim-title {
    font-size: 13px;
    font-weight: 700;
    color: #0f172a;
    margin: 0 0 8px;
  }
  #sb-claim-text {
    width: 100%;
    min-height: 120px;
    padding: 10px;
    border: 1px solid #cbd5e1;
    border-radius: 10px;
    background: #ffffff;
    color: #0f172a;
    font-size: 12.5px;
    line-height: 1.45;
    font-family: inherit;
    resize: vertical;
  }
  .sb-claim-actions {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 8px;
    margin-top: 10px;
  }
  .sb-btn-secondary, .sb-btn-primary {
    padding: 10px 12px;
    border: none;
    border-radius: 10px;
    font-size: 13px;
    font-weight: 700;
    cursor: pointer;
  }
  .sb-btn-secondary {
    background: #e2e8f0;
    color: #0f172a;
  }
  .sb-btn-secondary:hover { background: #cbd5e1; }
  .sb-btn-primary {
    background: #0f172a;
    color: #ffffff;
  }
  .sb-btn-primary:hover { background: #1d4ed8; }
  #sm-toast, #sb-toast {
    position: fixed;
    left: 50%;
    bottom: 132px;
    transform: translateX(-50%);
    z-index: 10000;
    display: none;
    padding: 10px 16px;
    border-radius: 999px;
    background: #0f172a;
    color: #ffffff;
    font-family: system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif;
    font-size: 13px;
    font-weight: 600;
    box-shadow: 0 10px 25px rgba(15, 23, 42, 0.3);
    text-align: center;
    max-width: 92vw;
  }

  /* Sahifa ichidagi Malika & Bobur jonli AI chat stillari */
  .sy-chat-log-scroll {
    max-height: 320px;
    overflow-y: auto;
    scroll-behavior: smooth;
    padding-right: 4px;
  }
  .sy-msg-row {
    display: flex;
    align-items: flex-start;
    gap: 8px;
    margin-top: 10px;
  }
  .sy-msg-row.sy-user {
    justify-content: flex-end;
  }
  .sy-msg-avatar {
    width: 26px;
    height: 26px;
    border-radius: 8px;
    flex-shrink: 0;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    font-size: 11px;
    font-weight: 800;
    color: #ffffff;
    margin-top: 2px;
  }
  .sy-msg-avatar.sy-malika {
    background: linear-gradient(135deg, #059669 0%, #0d9488 100%);
  }
  .sy-msg-avatar.sy-bobur {
    background: linear-gradient(135deg, #4f46e5 0%, #2563eb 100%);
  }
  .sy-msg-col {
    max-width: 86%;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .sy-msg-bubble {
    padding: 9px 12px;
    border-radius: 12px;
    font-size: 13px;
    line-height: 1.5;
    white-space: pre-line;
    word-break: break-word;
    font-family: system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif;
  }
  .sy-msg-row.sy-ai .sy-msg-bubble {
    background: rgba(30, 41, 59, 0.92);
    border: 1px solid rgba(148, 163, 184, 0.22);
    color: #f1f5f9;
  }
  .sy-msg-row.sy-user .sy-msg-bubble.sy-malika {
    background: linear-gradient(135deg, #059669 0%, #0f766e 100%);
    color: #ffffff;
  }
  .sy-msg-row.sy-user .sy-msg-bubble.sy-bobur {
    background: linear-gradient(135deg, #4f46e5 0%, #1d4ed8 100%);
    color: #ffffff;
  }
  .sy-msg-row.sy-typing .sy-msg-bubble {
    color: #94a3b8;
    font-style: italic;
  }
  .sy-msg-row.sy-err .sy-msg-bubble {
    background: rgba(127, 29, 29, 0.35);
    border-color: rgba(248, 113, 113, 0.45);
    color: #fecaca;
  }
  .sy-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }
  .sy-action-btn {
    padding: 5px 10px;
    border-radius: 999px;
    font-size: 11.5px;
    font-weight: 600;
    cursor: pointer;
    border: 1px solid transparent;
    transition: all 0.15s ease;
    font-family: system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif;
  }
  .sy-action-btn.sy-malika {
    background: rgba(16, 185, 129, 0.16);
    border-color: rgba(16, 185, 129, 0.45);
    color: #6ee7b7;
  }
  .sy-action-btn.sy-malika:hover {
    background: #059669;
    color: #ffffff;
  }
  .sy-action-btn.sy-bobur {
    background: rgba(99, 102, 241, 0.18);
    border-color: rgba(129, 140, 248, 0.48);
    color: #c7d2fe;
  }
  .sy-action-btn.sy-bobur:hover {
    background: #4f46e5;
    color: #ffffff;
  }
  .sy-chips {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    margin: 10px 0 8px;
  }
  .sy-chip {
    padding: 4px 10px;
    border-radius: 999px;
    font-size: 11.5px;
    font-weight: 500;
    cursor: pointer;
    background: rgba(30, 41, 59, 0.72);
    border: 1px solid rgba(148, 163, 184, 0.25);
    color: #cbd5e1;
    transition: all 0.15s ease;
    font-family: system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif;
  }
  .sy-chip.sy-malika:hover {
    border-color: rgba(16, 185, 129, 0.65);
    color: #a7f3d0;
    background: rgba(5, 150, 105, 0.2);
  }
  .sy-chip.sy-bobur:hover {
    border-color: rgba(129, 140, 248, 0.65);
    color: #e0e7ff;
    background: rgba(79, 70, 229, 0.24);
  }
  @media (max-width: 520px) {
    .sm-grid, .sm-data-grid, .sb-grid, .sb-meta-grid, .sb-claim-actions {
      grid-template-columns: 1fr;
    }
    #soyabon-fab-wrap {
      right: 14px;
      bottom: 14px;
      gap: 8px;
    }
    #sm-fab, #sb-fab {
      padding: 10px 14px;
      font-size: 13px;
    }
    #sm-modal, #sb-modal {
      padding: 16px;
    }
    .sy-msg-col {
      max-width: 92%;
    }
  }
</style>

<div id="soyabon-fab-wrap">
  <button id="sb-fab" type="button" aria-label="Bobur AI zarar baholash va ariza">
    <span id="sb-fab-badge">B</span>
    <span>Bobur AI — Zarar va ariza</span>
  </button>
  <button id="sm-fab" type="button" aria-label="Malika AI sug‘urta maslahatchisi">
    <span id="sm-fab-badge">M</span>
    <span>Malika AI — Sug‘urta</span>
  </button>
</div>

<!-- MALIKA MODAL (KO'P TARMOQLI — 7 SUG'URTA TURI) -->
<div id="sm-overlay" role="dialog" aria-modal="true" aria-labelledby="sm-modal-title">
  <div id="sm-modal">
    <div class="sm-header">
      <div class="sm-title-wrap">
        <div class="sm-avatar">M</div>
        <div>
          <h3 class="sm-title" id="sm-modal-title">Malika — AI-Maslahatchi</h3>
          <p class="sm-subtitle">Sug‘urta turini tanlang — narx va takliflarni darhol hisoblayman</p>
        </div>
      </div>
      <button id="sm-close-btn" class="sm-close" type="button" aria-label="Yopish">&times;</button>
    </div>

    <div class="sm-tabs" role="tablist" aria-label="Sug‘urta turlari">
      <button class="sm-tab sm-active" type="button" data-type="osago">OSAGO</button>
      <button class="sm-tab" type="button" data-type="kasko">KASKO</button>
      <button class="sm-tab" type="button" data-type="mol_mulk">Mol-mulk</button>
      <button class="sm-tab" type="button" data-type="sayohat">Sayohat</button>
      <button class="sm-tab" type="button" data-type="baxtsiz_hodisa">Baxtsiz hodisa</button>
      <button class="sm-tab" type="button" data-type="hayot">Hayot</button>
      <button class="sm-tab" type="button" data-type="tibbiy">Tibbiy (DMS)</button>
    </div>

    <label id="sm-dropzone" class="sm-dropzone" for="sm-file">
      <input id="sm-file" type="file" accept="image/jpeg,image/png,image/webp">
      <p id="sm-drop-title" class="sm-drop-title">Texpasport rasmini tanlang yoki kameradan oling</p>
      <p id="sm-drop-sub" class="sm-drop-sub">Majburiy · JPG, PNG yoki WEBP (eng ko‘pi 5 MB)</p>
      <img id="sm-preview" alt="Hujjat ko‘rinishi">
      <p id="sm-file-name"></p>
    </label>

    <!-- OSAGO -->
    <div id="sm-sec-osago" class="sm-sec sm-sec-active">
      <div class="sm-grid">
        <div class="sm-field">
          <label for="sm-muddat">Sug‘urta muddati</label>
          <select id="sm-muddat">
            <option value="12" selected>12 oy (1 yil)</option>
            <option value="6">6 oy</option>
          </select>
        </div>
        <div class="sm-field">
          <label for="sm-drivers">Haydovchilar soni</label>
          <select id="sm-drivers">
            <option value="false" selected>Cheklangan (5 nafargacha)</option>
            <option value="true">Cheklanmagan</option>
          </select>
        </div>
        <div class="sm-field sm-field-full">
          <label for="sm-hudud">Hudud (ixtiyoriy)</label>
          <select id="sm-hudud">
            <option value="" selected>Avtomatik aniqlash (davlat raqamidan)</option>
            <option value="Toshkent shahri">Toshkent shahri</option>
            <option value="Toshkent viloyati">Toshkent viloyati</option>
            <option value="Boshqa viloyat">Boshqa viloyat</option>
          </select>
        </div>
      </div>
    </div>

    <!-- KASKO -->
    <div id="sm-sec-kasko" class="sm-sec">
      <div class="sm-grid">
        <div class="sm-field">
          <label for="sm-kasko-price">Avtomobil narxi (mln so‘m)</label>
          <input id="sm-kasko-price" type="number" min="20" max="5000" step="5" value="160">
        </div>
        <div class="sm-field">
          <label for="sm-kasko-year">Ishlab chiqarilgan yili</label>
          <input id="sm-kasko-year" type="number" min="1990" max="2027" value="2022">
        </div>
        <div class="sm-field">
          <label for="sm-kasko-pkg">Paket turi</label>
          <select id="sm-kasko-pkg">
            <option value="mini">Mini-KASKO (yirik hodisa / o‘g‘irlik)</option>
            <option value="full" selected>To‘liq KASKO (barcha xavflar)</option>
          </select>
        </div>
        <div class="sm-field">
          <label for="sm-kasko-dur">Muddat</label>
          <select id="sm-kasko-dur">
            <option value="12" selected>12 oy (1 yil)</option>
            <option value="6">6 oy</option>
          </select>
        </div>
      </div>
    </div>

    <!-- MOL-MULK -->
    <div id="sm-sec-mol_mulk" class="sm-sec">
      <div class="sm-grid">
        <div class="sm-field">
          <label for="sm-mulk-type">Mulk turi</label>
          <select id="sm-mulk-type">
            <option value="kvartira" selected>Kvartira</option>
            <option value="hovli">Hovli / uy-joy</option>
            <option value="biznes_joy">Do‘kon / ofis / ombor</option>
          </select>
        </div>
        <div class="sm-field">
          <label for="sm-mulk-area">Maydoni (m²)</label>
          <input id="sm-mulk-area" type="number" min="10" max="5000" step="1" value="65">
        </div>
        <div class="sm-field">
          <label for="sm-mulk-region">Hudud</label>
          <select id="sm-mulk-region">
            <option value="Toshkent shahri">Toshkent shahri</option>
            <option value="Toshkent viloyati">Toshkent viloyati</option>
            <option value="Boshqa viloyat" selected>Boshqa viloyat</option>
          </select>
        </div>
        <div class="sm-field">
          <label for="sm-mulk-pkg">Himoya darajasi</label>
          <select id="sm-mulk-pkg">
            <option value="bazaviy">Bazaviy (yong‘in / suv bosish)</option>
            <option value="standart" selected>Standart (+ tabiiy ofat)</option>
            <option value="kengaytirilgan">Kengaytirilgan (+ o‘g‘irlik / ichki mulk)</option>
          </select>
        </div>
        <div class="sm-field sm-field-full">
          <label for="sm-mulk-dur">Sug‘urta muddati</label>
          <select id="sm-mulk-dur">
            <option value="12" selected>12 oy (1 yil)</option>
            <option value="6">6 oy</option>
          </select>
        </div>
      </div>
    </div>

    <!-- SAYOHAT -->
    <div id="sm-sec-sayohat" class="sm-sec">
      <div class="sm-grid">
        <div class="sm-field">
          <label for="sm-trv-dest">Yo‘nalish</label>
          <select id="sm-trv-dest">
            <option value="turkiya_osiyo" selected>Turkiya / Dubay / Osiyo</option>
            <option value="umra">Umra / Saudiya Arabistoni</option>
            <option value="shengen">Shengen / Yevropa</option>
            <option value="dunyo">Butun dunyo (AQSh, Kanada va b.)</option>
          </select>
        </div>
        <div class="sm-field">
          <label for="sm-trv-pkg">Qoplama limiti</label>
          <select id="sm-trv-pkg">
            <option value="30k" selected>30 000 EUR/USD</option>
            <option value="50k">50 000 EUR/USD</option>
            <option value="100k">100 000 EUR/USD</option>
          </select>
        </div>
        <div class="sm-field">
          <label for="sm-trv-days">Sayohat kunlari soni</label>
          <input id="sm-trv-days" type="number" min="1" max="365" value="10">
        </div>
        <div class="sm-field">
          <label for="sm-trv-people">Sayohatchilar soni</label>
          <input id="sm-trv-people" type="number" min="1" max="20" value="1">
        </div>
      </div>
    </div>

    <!-- BAXTSIZ HODISA -->
    <div id="sm-sec-baxtsiz_hodisa" class="sm-sec">
      <div class="sm-grid">
        <div class="sm-field">
          <label for="sm-bh-cat">Toifa</label>
          <select id="sm-bh-cat">
            <option value="oddiy" selected>Shaxsiy (standart)</option>
            <option value="oilaviy">Oilaviy himoya</option>
            <option value="bolalar">Bolalar / maktab</option>
            <option value="sport">Sport / faol turmush</option>
          </select>
        </div>
        <div class="sm-field">
          <label for="sm-bh-people">Kishilar soni</label>
          <input id="sm-bh-people" type="number" min="1" max="50" value="1">
        </div>
        <div class="sm-field sm-field-full">
          <label for="sm-bh-dur">Sug‘urta muddati</label>
          <select id="sm-bh-dur">
            <option value="12" selected>12 oy (1 yil)</option>
            <option value="6">6 oy</option>
          </select>
        </div>
      </div>
    </div>

    <!-- HAYOT -->
    <div id="sm-sec-hayot" class="sm-sec">
      <div class="sm-grid">
        <div class="sm-field">
          <label for="sm-life-age">Yoshingiz</label>
          <input id="sm-life-age" type="number" min="18" max="65" value="28">
        </div>
        <div class="sm-field">
          <label for="sm-life-years">Muddat (yil)</label>
          <input id="sm-life-years" type="number" min="3" max="30" value="10">
        </div>
        <div class="sm-field sm-field-full">
          <label for="sm-life-monthly">Rejalashtirilgan oylik badal (so‘m)</label>
          <input id="sm-life-monthly" type="number" min="100000" max="50000000" step="50000" value="500000">
        </div>
      </div>
    </div>

    <!-- TIBBIY (DMS) -->
    <div id="sm-sec-tibbiy" class="sm-sec">
      <div class="sm-grid">
        <div class="sm-field">
          <label for="sm-dms-type">Shakl</label>
          <select id="sm-dms-type">
            <option value="shaxsiy" selected>Shaxsiy</option>
            <option value="oilaviy">Oilaviy</option>
            <option value="korporativ">Korporativ (xodimlar)</option>
          </select>
        </div>
        <div class="sm-field">
          <label for="sm-dms-tier">Paket darajasi</label>
          <select id="sm-dms-tier">
            <option value="standart" selected>Standart klinikalar</option>
            <option value="premium">Premium (stomatologiya / keng)</option>
          </select>
        </div>
        <div class="sm-field">
          <label for="sm-dms-people">Kishilar soni</label>
          <input id="sm-dms-people" type="number" min="1" max="200" value="1">
        </div>
        <div class="sm-field">
          <label for="sm-dms-dur">Sug‘urta muddati</label>
          <select id="sm-dms-dur">
            <option value="12" selected>12 oy (1 yil)</option>
            <option value="6">6 oy</option>
          </select>
        </div>
      </div>
    </div>

    <button id="sm-submit" type="button">Malika bilan hisoblash</button>
    <div id="sm-error"></div>
    <div id="sm-result"></div>
  </div>
</div>

<!-- BOBUR MODAL (KO'P TARMOQLI — 6 YO'NALISH) -->
<div id="sb-overlay" role="dialog" aria-modal="true" aria-labelledby="sb-modal-title">
  <div id="sb-modal">
    <div class="sb-header">
      <div class="sb-title-wrap">
        <div class="sb-avatar">B</div>
        <div>
          <h3 class="sb-title" id="sb-modal-title">Bobur — AI-Baholovchi</h3>
          <p class="sb-subtitle">Sug‘urta hodisasini tanlang — smeta, hujjatlar va tayyor ariza chiqaraman</p>
        </div>
      </div>
      <button id="sb-close-btn" class="sb-close" type="button" aria-label="Yopish">&times;</button>
    </div>

    <div class="sb-tabs" role="tablist" aria-label="Hodisa turlari">
      <button class="sb-tab sb-active" type="button" data-ctype="avto">Avto (OSAGO/KASKO)</button>
      <button class="sb-tab" type="button" data-ctype="mol_mulk">Mol-mulk</button>
      <button class="sb-tab" type="button" data-ctype="sayohat">Sayohat</button>
      <button class="sb-tab" type="button" data-ctype="baxtsiz_hodisa">Baxtsiz hodisa</button>
      <button class="sb-tab" type="button" data-ctype="hayot">Hayot</button>
      <button class="sb-tab" type="button" data-ctype="tibbiy">Tibbiy (DMS)</button>
    </div>

    <label id="sb-dropzone" class="sb-dropzone" for="sb-file">
      <input id="sb-file" type="file" accept="image/jpeg,image/png,image/webp">
      <p id="sb-drop-title" class="sb-drop-title">Shikastlangan mashina rasmini tanlang yoki kameradan oling</p>
      <p id="sb-drop-sub" class="sb-drop-sub">Majburiy · JPG, PNG yoki WEBP (eng ko‘pi 5 MB, yorug‘ va yaqin rasm)</p>
      <img id="sb-preview" alt="Hodisa ko‘rinishi">
      <p id="sb-file-name"></p>
    </label>

    <!-- AVTO -->
    <div id="sb-sec-avto" class="sb-sec sb-sec-active">
      <div class="sb-grid">
        <div class="sb-field sb-field-full">
          <label for="sb-model">Mashina rusumi va yili (ixtiyoriy — aniqroq narx uchun)</label>
          <input id="sb-model" type="text" maxlength="100" placeholder="Masalan: Chevrolet Cobalt 2022">
        </div>
        <div class="sb-field sb-field-full">
          <label for="sb-note">Hodisa haqida qisqa izoh (ixtiyoriy)</label>
          <textarea id="sb-note" maxlength="500" placeholder="Masalan: chorrahada o‘ng bamper va fara urildi"></textarea>
        </div>
      </div>
    </div>

    <!-- MOL-MULK -->
    <div id="sb-sec-mol_mulk" class="sb-sec">
      <div class="sb-grid">
        <div class="sb-field">
          <label for="sb-mm-type">Mulk turi</label>
          <select id="sb-mm-type">
            <option value="Kvartira" selected>Kvartira</option>
            <option value="Hovli / uy-joy">Hovli / uy-joy</option>
            <option value="Do'kon / ofis / ombor">Do‘kon / ofis / ombor</option>
          </select>
        </div>
        <div class="sb-field">
          <label for="sb-mm-event">Hodisa turi</label>
          <select id="sb-mm-event">
            <option value="Suv bosishi" selected>Suv bosishi (quvur / qo‘shni)</option>
            <option value="Yong'in yoki tutun">Yong‘in / tutun / qisqa tutashuv</option>
            <option value="Oyna yoki eshik sinishi">Oyna / eshik sinishi</option>
            <option value="O'g'irlik yoki vandalizm">O‘g‘irlik / buzib kirish</option>
            <option value="Tabiiy ofat (shamol, do'l)">Tabiiy ofat (shamol, do‘l)</option>
          </select>
        </div>
        <div class="sb-field sb-field-full">
          <label for="sb-mm-date">Hodisa sanasi (ixtiyoriy)</label>
          <input id="sb-mm-date" type="text" maxlength="50" placeholder="Masalan: 26.12.2026">
        </div>
        <div class="sb-field sb-field-full">
          <label for="sb-mm-note">Zarar tavsifi</label>
          <textarea id="sb-mm-note" maxlength="600" placeholder="Masalan: oshxonada quvur yorilib, ship bo‘yog‘i va 15 m² laminat shikastlandi"></textarea>
        </div>
      </div>
    </div>

    <!-- SAYOHAT -->
    <div id="sb-sec-sayohat" class="sb-sec">
      <div class="sb-grid">
        <div class="sb-field">
          <label for="sb-trv-event">Hodisa turi</label>
          <select id="sb-trv-event">
            <option value="Bagaj shikastlanishi" selected>Bagaj shikastlanishi</option>
            <option value="Bagaj yo'qolishi yoki kechikishi">Bagaj yo‘qolishi / kechikishi</option>
            <option value="Reys kechikishi / bekor qilinishi">Reys kechikishi / bekor qilinishi</option>
            <option value="Xorijdagi tibbiy xarajat">Xorijdagi tibbiy xarajat (chek)</option>
            <option value="Boshqa sayohat hodisasi">Boshqa hodisa</option>
          </select>
        </div>
        <div class="sb-field">
          <label for="sb-trv-dest">Davlat / shahar</label>
          <input id="sb-trv-dest" type="text" maxlength="80" placeholder="Masalan: Istanbul, Turkiya">
        </div>
        <div class="sb-field">
          <label for="sb-trv-sum">Taxminiy zarar / xarajat (ixtiyoriy)</label>
          <input id="sb-trv-sum" type="text" maxlength="60" placeholder="Masalan: 150 USD yoki 1 800 000 so‘m">
        </div>
        <div class="sb-field">
          <label for="sb-trv-date">Hodisa sanasi (ixtiyoriy)</label>
          <input id="sb-trv-date" type="text" maxlength="50" placeholder="Masalan: 26.12.2026">
        </div>
        <div class="sb-field sb-field-full">
          <label for="sb-trv-note">Hodisa tafsiloti</label>
          <textarea id="sb-trv-note" maxlength="600" placeholder="Masalan: aeroportdan olganda chemodan g‘ildiragi va korpusi singan ekan"></textarea>
        </div>
      </div>
    </div>

    <!-- BAXTSIZ HODISA -->
    <div id="sb-sec-baxtsiz_hodisa" class="sb-sec">
      <div class="sb-note-box">Eslatma: Bobur tibbiy tashxis qo‘ymaydi — faqat sug‘urta kompaniyasiga topshirish uchun hujjatlar ro‘yxati va rasmiy ariza matnini tayyorlaydi.</div>
      <div class="sb-grid">
        <div class="sb-field">
          <label for="sb-bh-event">Hodisa toifasi</label>
          <select id="sb-bh-event">
            <option value="Maishiy hodisa" selected>Maishiy hodisa</option>
            <option value="Sport / mashg'ulot">Sport / mashg‘ulot</option>
            <option value="Ish vaqtidagi hodisa">Ish vaqtidagi hodisa</option>
            <option value="Transport hodisasi">Yo‘l-transport hodisasi</option>
          </select>
        </div>
        <div class="sb-field">
          <label for="sb-bh-date">Hodisa sanasi (ixtiyoriy)</label>
          <input id="sb-bh-date" type="text" maxlength="50" placeholder="Masalan: 26.12.2026">
        </div>
        <div class="sb-field sb-field-full">
          <label for="sb-bh-note">Qisqa ma’muriy izoh (tashxis/maxfiy ma’lumotsiz)</label>
          <textarea id="sb-bh-note" maxlength="600" placeholder="Masalan: sport mashg‘ulotida jarohat yuz berdi, shifoxonaga murojaat qilindi"></textarea>
        </div>
      </div>
    </div>

    <!-- HAYOT -->
    <div id="sb-sec-hayot" class="sb-sec">
      <div class="sb-note-box">Hayot sug‘urtasi murojaatlari hujjat asosida ko‘rib chiqiladi. Maxfiylik uchun bu bo‘limda hujjat rasmi yuklanmaydi.</div>
      <div class="sb-grid">
        <div class="sb-field">
          <label for="sb-life-event">Murojaat turi</label>
          <select id="sb-life-event">
            <option value="Shartnoma muddati tugashi" selected>Shartnoma muddati tugashi (to‘lov olish)</option>
            <option value="Qisman mablag' yechish">Qisman mablag‘ olish</option>
            <option value="Sug'urta hodisasi bo'yicha to'lov">Sug‘urta hodisasi bo‘yicha to‘lov</option>
            <option value="Shartnoma shartlarini o'zgartirish">Shartnoma shartlarini o‘zgartirish</option>
          </select>
        </div>
        <div class="sb-field">
          <label for="sb-life-sum">Kutilayotgan summa (ixtiyoriy)</label>
          <input id="sb-life-sum" type="text" maxlength="60" placeholder="Masalan: 15 000 000 so‘m">
        </div>
        <div class="sb-field sb-field-full">
          <label for="sb-life-date">Murojaat / muddat sanasi (ixtiyoriy)</label>
          <input id="sb-life-date" type="text" maxlength="50" placeholder="Masalan: 26.12.2026">
        </div>
        <div class="sb-field sb-field-full">
          <label for="sb-life-note">Qo‘shimcha izoh</label>
          <textarea id="sb-life-note" maxlength="600" placeholder="Masalan: 5 yillik jamg‘arma shartnomasi yakunlandi, to‘lov tartibini so‘rayman"></textarea>
        </div>
      </div>
    </div>

    <!-- TIBBIY (DMS) -->
    <div id="sb-sec-tibbiy" class="sb-sec">
      <div class="sb-note-box">Eslatma: Demo testda faqat namuna chek rasmini yuklang. Bobur tibbiy tashxis qo‘ymaydi, faqat xarajatni qoplash arizasini tayyorlaydi.</div>
      <div class="sb-grid">
        <div class="sb-field">
          <label for="sb-dms-event">Xizmat turi</label>
          <select id="sb-dms-event">
            <option value="Shifokor ko'rigi" selected>Shifokor ko‘rigi</option>
            <option value="Laboratoriya / tahlil">Laboratoriya / tahlil</option>
            <option value="Stomatologiya">Stomatologiya</option>
            <option value="Statsionar xizmat">Statsionar xizmat</option>
            <option value="Dori-darmon xarajati">Dori-darmon xarajati</option>
          </select>
        </div>
        <div class="sb-field">
          <label for="sb-dms-sum">To‘langan summa (so‘m, ixtiyoriy)</label>
          <input id="sb-dms-sum" type="text" maxlength="60" placeholder="Masalan: 450 000 so‘m">
        </div>
        <div class="sb-field">
          <label for="sb-dms-clinic">Klinika / dorixona nomi</label>
          <input id="sb-dms-clinic" type="text" maxlength="100" placeholder="Masalan: Medion klinikasi">
        </div>
        <div class="sb-field">
          <label for="sb-dms-date">Xizmat sanasi (ixtiyoriy)</label>
          <input id="sb-dms-date" type="text" maxlength="50" placeholder="Masalan: 26.12.2026">
        </div>
        <div class="sb-field sb-field-full">
          <label for="sb-dms-note">Qo‘shimcha izoh (ixtiyoriy)</label>
          <textarea id="sb-dms-note" maxlength="600" placeholder="Masalan: DMS dasturi bo‘yicha chek asosida xarajatni qoplashni so‘rayman"></textarea>
        </div>
      </div>
    </div>

    <button id="sb-submit" type="button">Bobur bilan baholash</button>
    <div id="sb-error"></div>
    <div id="sb-result"></div>
  </div>
</div>

<div id="sm-toast"></div>
<div id="sb-toast"></div>

<script>
(function () {
  var fab = document.getElementById("sm-fab");
  var overlay = document.getElementById("sm-overlay");
  var closeBtn = document.getElementById("sm-close-btn");
  var tabBtns = document.querySelectorAll(".sm-tab");
  var dropzone = document.getElementById("sm-dropzone");
  var dropTitle = document.getElementById("sm-drop-title");
  var dropSub = document.getElementById("sm-drop-sub");
  var fileInput = document.getElementById("sm-file");
  var previewImg = document.getElementById("sm-preview");
  var fileNameEl = document.getElementById("sm-file-name");
  var submitBtn = document.getElementById("sm-submit");
  var errorEl = document.getElementById("sm-error");
  var resultEl = document.getElementById("sm-result");
  var toastEl = document.getElementById("sm-toast");
  var activeType = "osago";

  var UPLOAD_META = {
    osago: {
      title: "Texpasport rasmini tanlang yoki kameradan oling",
      sub: "Majburiy · JPG, PNG yoki WEBP (eng ko'pi 5 MB)"
    },
    kasko: {
      title: "Ixtiyoriy: texpasport yoki avtomobil rasmi",
      sub: "Rasm yuklasangiz model va yilini o'zim aniqlayman (5 MB gacha)"
    },
    mol_mulk: {
      title: "Ixtiyoriy: kadastr hujjati rasmi",
      sub: "Rasm yuklasangiz maydon va hududni o'qishga yordam beradi (demo namuna rasm)"
    },
    sayohat: {
      title: "Ixtiyoriy: xorij pasporti yoki bilet rasmi",
      sub: "Maxfiylik uchun demo testda faqat namuna rasm yuklang (5 MB gacha)"
    }
  };

  function esc(val) {
    return String(val == null ? "" : val)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatSom(num) {
    return String(Math.round(Number(num) || 0)).replace(/\B(?=(\d{3})+(?!\d))/g, " ") + " so'm";
  }

  function showToast(msg) {
    toastEl.textContent = msg;
    toastEl.style.display = "block";
    clearTimeout(toastEl._timer);
    toastEl._timer = setTimeout(function () {
      toastEl.style.display = "none";
    }, 3500);
  }

  function findOutsideField(selector) {
    var els = document.querySelectorAll(selector);
    for (var i = 0; i < els.length; i++) {
      if (
        !els[i].closest("#sm-overlay") &&
        !els[i].closest("#sb-overlay") &&
        !els[i].closest("[data-sy-chat-card]")
      ) {
        return els[i];
      }
    }
    return null;
  }

  function copyFallback(text, msg) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () {
        showToast(msg);
      }).catch(function () {
        showToast(msg);
      });
    } else {
      showToast(msg);
    }
  }

  function openModal() {
    overlay.classList.add("sm-open");
  }

  function closeModal() {
    overlay.classList.remove("sm-open");
  }

  function showError(msg) {
    errorEl.textContent = msg;
    errorEl.style.display = "block";
  }

  function clearError() {
    errorEl.textContent = "";
    errorEl.style.display = "none";
  }

  function resetUploadAndResult() {
    fileInput.value = "";
    previewImg.style.display = "none";
    previewImg.removeAttribute("src");
    fileNameEl.style.display = "none";
    fileNameEl.textContent = "";
    clearError();
    resultEl.style.display = "none";
    resultEl.innerHTML = "";
  }

  function switchType(type) {
    activeType = type;
    tabBtns.forEach(function (btn) {
      btn.classList.toggle("sm-active", btn.getAttribute("data-type") === type);
    });
    var secs = document.querySelectorAll(".sm-sec");
    secs.forEach(function (sec) {
      sec.classList.toggle("sm-sec-active", sec.id === "sm-sec-" + type);
    });
    var meta = UPLOAD_META[type];
    if (meta) {
      dropzone.style.display = "block";
      dropTitle.textContent = meta.title;
      dropSub.textContent = meta.sub;
    } else {
      dropzone.style.display = "none";
    }
    resetUploadAndResult();
  }

  function fillLeadSummary(summary, ownerName, labelText) {
    var safeSummary = String(summary || "");
    if (safeSummary.length > 950) safeSummary = safeSummary.slice(0, 947) + "...";
    var noteField = findOutsideField("textarea, input[name*='note' i], input[placeholder*='izoh' i], input[placeholder*='texpasport' i]");
    var nameField = findOutsideField("input[name*='name' i], input[placeholder*='ism' i]");

    closeModal();
    if (noteField) {
      noteField.value = safeSummary;
      noteField.dispatchEvent(new Event("input", { bubbles: true }));
      if (nameField && !nameField.value && ownerName) {
        nameField.value = ownerName;
        nameField.dispatchEvent(new Event("input", { bubbles: true }));
      }
      noteField.scrollIntoView({ behavior: "smooth", block: "center" });
      showToast((labelText || "Xulosa") + " — ariza formasiga kiritildi!");
    } else {
      copyFallback(safeSummary, (labelText || "Xulosa") + " — ariza matni nusxalandi!");
    }
  }

  window.SoyabonOpenMalika = function (tab) {
    if (tab && document.getElementById("sm-sec-" + tab)) {
      switchType(tab);
    }
    openModal();
  };

  window.SoyabonFillLead = function (summary, labelText) {
    fillLeadSummary(summary, "", labelText || "Xulosa tayyor");
  };

  tabBtns.forEach(function (btn) {
    btn.addEventListener("click", function () {
      switchType(btn.getAttribute("data-type"));
    });
  });

  fab.addEventListener("click", openModal);
  closeBtn.addEventListener("click", closeModal);
  overlay.addEventListener("click", function (e) {
    if (e.target === overlay) closeModal();
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && overlay.classList.contains("sm-open")) closeModal();
  });

  fileInput.addEventListener("change", function () {
    clearError();
    resultEl.style.display = "none";
    resultEl.innerHTML = "";
    var file = fileInput.files && fileInput.files[0];
    if (!file) {
      previewImg.style.display = "none";
      fileNameEl.style.display = "none";
      return;
    }
    if (file.size > 5 * 1024 * 1024) {
      showError("Rasm hajmi 5 MB dan oshmasligi kerak. Kichikroq rasm tanlang.");
      fileInput.value = "";
      previewImg.style.display = "none";
      fileNameEl.style.display = "none";
      return;
    }
    fileNameEl.textContent = file.name;
    fileNameEl.style.display = "block";
    var reader = new FileReader();
    reader.onload = function (ev) {
      previewImg.src = ev.target.result;
      previewImg.style.display = "block";
    };
    reader.readAsDataURL(file);
  });

  function renderOsagoResult(data) {
    var tp = data.texpasport || {};
    var osago = data.osago || null;
    var html = "";

    html += '<div class="sm-bubble"><strong>Malika:</strong> ' + esc(tp.malika_xabari || "Tahlil tugadi.") + "</div>";

    if (tp.qoshimcha_taraf_kerak) {
      html += '<div class="sm-warn">Maslahat: to‘liqroq ma’lumot uchun texpasportning ikkinchi tarafini ham yuklashingiz mumkin.</div>';
    }

    if (data.success && osago) {
      var rows = [
        ["Davlat raqami", tp.davlat_raqami],
        ["Marka / Model", tp.marka_model],
        ["Ishlab chiqarilgan yili", tp.ishlab_chiqarilgan_yil],
        ["Transport turi", tp.transport_turi],
        ["Texpasport seriyasi", tp.texpasport_seriya_raqam],
        ["Egasi", tp.egasi_fish],
        ["Hudud", osago.hudud_nomi]
      ];
      html += '<div class="sm-data-grid">';
      for (var i = 0; i < rows.length; i++) {
        var val = rows[i][1] != null && rows[i][1] !== "" ? rows[i][1] : "—";
        html += '<div class="sm-data-item"><div class="sm-data-label">' + esc(rows[i][0]) +
          '</div><div class="sm-data-value">' + esc(val) + "</div></div>";
      }
      html += "</div>";

      html += '<div class="sm-price-box">' +
        '<div class="sm-price-label">2026-yilgi taxminiy OSAGO narxi (' + esc(osago.muddat_oy) + ' oy)</div>' +
        '<div class="sm-price-num">' + esc(formatSom(osago.taxminiy_narx_som)) + "</div>" +
        '<div class="sm-price-note">' + esc(osago.narx_eslatma) + "</div>" +
        "</div>";

      var offers = osago.takliflar || [];
      for (var j = 0; j < offers.length; j++) {
        var o = offers[j];
        html += '<div class="sm-offer">' +
          '<div>' +
            '<div class="sm-offer-name">' + esc(o.kompaniya) + " · ★ " + esc(o.reyting) + "</div>" +
            '<div class="sm-offer-meta">' + esc(o.afzallik) + " · " + esc(o.tolov_tezligi) + "</div>" +
          "</div>" +
          '<div class="sm-offer-right">' +
            '<div class="sm-offer-price">' + esc(formatSom(o.narx_som)) + "</div>" +
            '<button class="sm-pick-btn" type="button" data-idx="' + j + '">Tanlash</button>' +
          "</div>" +
        "</div>";
      }
    }

    resultEl.innerHTML = html;
    resultEl.style.display = "block";

    var pickButtons = resultEl.querySelectorAll(".sm-pick-btn");
    pickButtons.forEach(function (btn) {
      btn.addEventListener("click", function () {
        var idx = Number(btn.getAttribute("data-idx"));
        if (osago && osago.takliflar && osago.takliflar[idx]) {
          var offer = osago.takliflar[idx];
          var summary =
            "OSAGO 2026 | " + offer.kompaniya +
            " | Narx: " + formatSom(offer.narx_som) +
            (tp.davlat_raqami ? " | Raqam: " + tp.davlat_raqami : "") +
            (tp.marka_model ? " | Avto: " + tp.marka_model : "") +
            (tp.texpasport_seriya_raqam ? " | Texpasport: " + tp.texpasport_seriya_raqam : "");
          fillLeadSummary(summary, tp.egasi_fish, offer.kompaniya + " tanlandi");
        }
      });
    });
  }

  function renderUniversalResult(data) {
    var html = "";
    html += '<div class="sm-bubble"><strong>Malika:</strong> ' + esc(data.malika_xabari || "Hisob-kitob tayyor.") + "</div>";

    if (data.hujjat_xulosasi) {
      html += '<div class="sm-warn"><strong>Yuklangan rasmdan aniqlandi:</strong> ' + esc(data.hujjat_xulosasi) + "</div>";
    }

    var rows = data.qatorlar || [];
    if (rows.length > 0) {
      html += '<div class="sm-data-grid">';
      for (var i = 0; i < rows.length; i++) {
        html += '<div class="sm-data-item"><div class="sm-data-label">' + esc(rows[i].label) +
          '</div><div class="sm-data-value">' + esc(rows[i].value) + "</div></div>";
      }
      html += "</div>";
    }

    html += '<div class="sm-price-box">' +
      '<div class="sm-price-label">' + esc(data.narx_label || "Taxminiy narx (demo)") + "</div>" +
      '<div class="sm-price-num">' + esc(formatSom(data.taxminiy_narx_som)) + "</div>" +
      '<div class="sm-price-note">' + esc(data.narx_eslatma || "") + "</div>" +
      "</div>";

    var offers = data.takliflar || [];
    for (var j = 0; j < offers.length; j++) {
      var o = offers[j];
      html += '<div class="sm-offer">' +
        '<div>' +
          '<div class="sm-offer-name">' + esc(o.kompaniya) + " · ★ " + esc(o.reyting) + "</div>" +
          '<div class="sm-offer-meta">' + esc(o.afzallik) + " · Qoplama: " + esc(o.qoplama_matn) + "</div>" +
        "</div>" +
        '<div class="sm-offer-right">' +
          '<div class="sm-offer-price">' + esc(formatSom(o.narx_som)) + "</div>" +
          '<button class="sm-pick-btn" type="button" data-idx="' + j + '">Tanlash</button>' +
        "</div>" +
      "</div>";
    }

    resultEl.innerHTML = html;
    resultEl.style.display = "block";

    var pickButtons = resultEl.querySelectorAll(".sm-pick-btn");
    pickButtons.forEach(function (btn) {
      btn.addEventListener("click", function () {
        var idx = Number(btn.getAttribute("data-idx"));
        if (offers[idx]) {
          var o = offers[idx];
          var summary =
            (data.sugurta_nomi || "Sug'urta") +
            " (demo) | " + o.kompaniya +
            " | " + (data.narx_label || "Narx") + ": " + formatSom(o.narx_som) +
            (data.ariza_xulosasi ? " | " + data.ariza_xulosasi : "");
          fillLeadSummary(summary, "", o.kompaniya + " tanlandi");
        }
      });
    });
  }

  function numVal(id, fallback) {
    var el = document.getElementById(id);
    var parsed = el ? parseFloat(el.value) : NaN;
    return isNaN(parsed) ? fallback : parsed;
  }

  function intVal(id, fallback) {
    var el = document.getElementById(id);
    var parsed = el ? parseInt(el.value, 10) : NaN;
    return isNaN(parsed) ? fallback : parsed;
  }

  function strVal(id, fallback) {
    var el = document.getElementById(id);
    return el ? el.value : fallback;
  }

  submitBtn.addEventListener("click", async function () {
    clearError();
    resultEl.style.display = "none";
    resultEl.innerHTML = "";

    var file = fileInput.files && fileInput.files[0];

    if (activeType === "osago") {
      if (!file) {
        showError("OSAGO hisoblash uchun avval texpasport rasmini tanlang.");
        return;
      }
      var osagoFd = new FormData();
      osagoFd.append("file", file);
      osagoFd.append("muddat_oy", strVal("sm-muddat", "12"));
      osagoFd.append("cheklanmagan_haydovchilar", strVal("sm-drivers", "false"));
      var hudud = strVal("sm-hudud", "");
      if (hudud) osagoFd.append("hudud_qolda", hudud);

      submitBtn.disabled = true;
      submitBtn.textContent = "Malika texpasportni o'qimoqda...";
      try {
        var oRes = await fetch("/api/malika/osago-quote", { method: "POST", body: osagoFd });
        var oCt = oRes.headers.get("content-type") || "";
        var oData = oCt.indexOf("application/json") !== -1
          ? await oRes.json()
          : { detail: "Server kutilmagan javob qaytardi (" + oRes.status + ")." };
        if (!oRes.ok) {
          showError(typeof oData.detail === "string" ? oData.detail : "Xatolik yuz berdi (" + oRes.status + ").");
          return;
        }
        renderOsagoResult(oData);
      } catch (err) {
        showError("Server bilan aloqa uzildi. Internetni tekshirib qayta urinib ko'ring.");
      } finally {
        submitBtn.disabled = false;
        submitBtn.textContent = "Malika bilan hisoblash";
      }
      return;
    }

    var fd = new FormData();
    fd.append("insurance_type", activeType);
    if (file && UPLOAD_META[activeType]) {
      fd.append("file", file);
    }

    if (activeType === "kasko") {
      fd.append("avto_narxi_mln", String(numVal("sm-kasko-price", 160)));
      fd.append("avto_yili", String(intVal("sm-kasko-year", 2022)));
      fd.append("kasko_paketi", strVal("sm-kasko-pkg", "full"));
      fd.append("muddat_oy", strVal("sm-kasko-dur", "12"));
    } else if (activeType === "mol_mulk") {
      fd.append("mulk_turi", strVal("sm-mulk-type", "kvartira"));
      fd.append("maydon_m2", String(numVal("sm-mulk-area", 65)));
      fd.append("hudud_qolda", strVal("sm-mulk-region", "Boshqa viloyat"));
      fd.append("mulk_paketi", strVal("sm-mulk-pkg", "standart"));
      fd.append("muddat_oy", strVal("sm-mulk-dur", "12"));
    } else if (activeType === "sayohat") {
      fd.append("yonalish", strVal("sm-trv-dest", "turkiya_osiyo"));
      fd.append("sayohat_paketi", strVal("sm-trv-pkg", "30k"));
      fd.append("sayohat_kunlari", String(intVal("sm-trv-days", 10)));
      fd.append("kishilar_soni", String(intVal("sm-trv-people", 1)));
    } else if (activeType === "baxtsiz_hodisa") {
      fd.append("bh_toifa", strVal("sm-bh-cat", "oddiy"));
      fd.append("kishilar_soni", String(intVal("sm-bh-people", 1)));
      fd.append("muddat_oy", strVal("sm-bh-dur", "12"));
    } else if (activeType === "hayot") {
      fd.append("yosh", String(intVal("sm-life-age", 28)));
      fd.append("hayot_muddat_yil", String(intVal("sm-life-years", 10)));
      fd.append("oylik_badal_som", String(intVal("sm-life-monthly", 500000)));
    } else if (activeType === "tibbiy") {
      fd.append("dms_turi", strVal("sm-dms-type", "shaxsiy"));
      fd.append("dms_daraja", strVal("sm-dms-tier", "standart"));
      fd.append("kishilar_soni", String(intVal("sm-dms-people", 1)));
      fd.append("muddat_oy", strVal("sm-dms-dur", "12"));
    }

    submitBtn.disabled = true;
    submitBtn.textContent = file && UPLOAD_META[activeType]
      ? "Malika rasmni o'qib hisoblamoqda..."
      : "Malika hisoblamoqda...";

    try {
      var res = await fetch("/api/malika/universal-quote", { method: "POST", body: fd });
      var ct = res.headers.get("content-type") || "";
      var data = ct.indexOf("application/json") !== -1
        ? await res.json()
        : { detail: "Server kutilmagan javob qaytardi (" + res.status + ")." };
      if (!res.ok) {
        showError(typeof data.detail === "string" ? data.detail : "Xatolik yuz berdi (" + res.status + ").");
        return;
      }
      renderUniversalResult(data);
    } catch (err) {
      showError("Server bilan aloqa uzildi. Internetni tekshirib qayta urinib ko'ring.");
    } finally {
      submitBtn.disabled = false;
      submitBtn.textContent = "Malika bilan hisoblash";
    }
  });
})();

(function () {
  var fab = document.getElementById("sb-fab");
  var overlay = document.getElementById("sb-overlay");
  var closeBtn = document.getElementById("sb-close-btn");
  var tabBtns = document.querySelectorAll(".sb-tab");
  var dropzone = document.getElementById("sb-dropzone");
  var dropTitle = document.getElementById("sb-drop-title");
  var dropSub = document.getElementById("sb-drop-sub");
  var fileInput = document.getElementById("sb-file");
  var previewImg = document.getElementById("sb-preview");
  var fileNameEl = document.getElementById("sb-file-name");
  var submitBtn = document.getElementById("sb-submit");
  var errorEl = document.getElementById("sb-error");
  var resultEl = document.getElementById("sb-result");
  var toastEl = document.getElementById("sb-toast");
  var activeClaimType = "avto";

  var UPLOAD_META = {
    avto: {
      title: "Shikastlangan mashina rasmini tanlang yoki kameradan oling",
      sub: "Majburiy · JPG, PNG yoki WEBP (eng ko'pi 5 MB, yorug' va yaqin rasm)"
    },
    mol_mulk: {
      title: "Ixtiyoriy: zarar ko'rgan joy yoki jihoz rasmi",
      sub: "Rasm yuklasangiz shikastni aniqlab smeta tuzaman (5 MB gacha)"
    },
    sayohat: {
      title: "Ixtiyoriy: shikastlangan bagaj, reys kechikishi skrinshoti yoki chek",
      sub: "Maxfiylik uchun demo testda faqat namuna rasm yuklang (5 MB gacha)"
    },
    tibbiy: {
      title: "Ixtiyoriy: klinika to'lov cheki rasmi (demo namuna)",
      sub: "Shaxsiy tashxis emas — faqat summa va xizmatni o'qish uchun (5 MB gacha)"
    }
  };

  var SEVERITY_LABELS = {
    yengil: "Yengil shikast",
    orta: "O'rta shikast",
    ogir: "Og'ir shikast",
    yoq: "Shikast aniqlanmadi"
  };

  var UNIVERSAL_STATUS_LABELS = {
    yengil: "Yengil holat",
    orta: "O'rta daraja",
    ogir: "Jiddiy holat",
    hujjat_asosida: "Hujjat asosida ko'rib chiqiladi",
    noaniq: "Qo'shimcha ko'rik zarur"
  };

  var ACTION_LABELS = {
    polirovka: "Polirovka",
    tamirlash_va_kraska: "Ta'mirlash va bo'yash",
    almashtirish: "Almashtirish",
    tekshirish: "Ko'rik / tekshiruv",
    tozalash_quritish: "Tozalash va quritish",
    tamirlash: "Ta'mirlash",
    kompensatsiya: "Xarajat qoplamasi"
  };

  function esc(val) {
    return String(val == null ? "" : val)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatSom(num) {
    return String(Math.round(Number(num) || 0)).replace(/\B(?=(\d{3})+(?!\d))/g, " ") + " so'm";
  }

  function formatRange(minVal, maxVal) {
    var a = Math.round(Number(minVal) || 0);
    var b = Math.round(Number(maxVal) || 0);
    if (a === b) return formatSom(a);
    return String(a).replace(/\B(?=(\d{3})+(?!\d))/g, " ") + " – " +
      String(b).replace(/\B(?=(\d{3})+(?!\d))/g, " ") + " so'm";
  }

  function strVal(id, fallback) {
    var el = document.getElementById(id);
    return el ? el.value.trim() : fallback;
  }

  function showToast(msg) {
    toastEl.textContent = msg;
    toastEl.style.display = "block";
    clearTimeout(toastEl._timer);
    toastEl._timer = setTimeout(function () {
      toastEl.style.display = "none";
    }, 3500);
  }

  function findOutsideField(selector) {
    var els = document.querySelectorAll(selector);
    for (var i = 0; i < els.length; i++) {
      if (
        !els[i].closest("#sm-overlay") &&
        !els[i].closest("#sb-overlay") &&
        !els[i].closest("[data-sy-chat-card]")
      ) {
        return els[i];
      }
    }
    return null;
  }

  function openModal() {
    overlay.classList.add("sb-open");
  }

  function closeModal() {
    overlay.classList.remove("sb-open");
  }

  function showError(msg) {
    errorEl.textContent = msg;
    errorEl.style.display = "block";
  }

  function clearError() {
    errorEl.textContent = "";
    errorEl.style.display = "none";
  }

  function defaultBtnText() {
    return activeClaimType === "avto"
      ? "Bobur bilan baholash"
      : "Bobur bilan tahlil va ariza tayyorlash";
  }

  function resetUploadAndResult() {
    fileInput.value = "";
    previewImg.style.display = "none";
    previewImg.removeAttribute("src");
    fileNameEl.style.display = "none";
    fileNameEl.textContent = "";
    clearError();
    resultEl.style.display = "none";
    resultEl.innerHTML = "";
    submitBtn.textContent = defaultBtnText();
  }

  function switchClaimType(ctype) {
    activeClaimType = ctype;
    tabBtns.forEach(function (btn) {
      btn.classList.toggle("sb-active", btn.getAttribute("data-ctype") === ctype);
    });
    var secs = document.querySelectorAll(".sb-sec");
    secs.forEach(function (sec) {
      sec.classList.toggle("sb-sec-active", sec.id === "sb-sec-" + ctype);
    });
    var meta = UPLOAD_META[ctype];
    if (meta) {
      dropzone.style.display = "block";
      dropTitle.textContent = meta.title;
      dropSub.textContent = meta.sub;
    } else {
      dropzone.style.display = "none";
    }
    resetUploadAndResult();
  }

  window.SoyabonOpenBobur = function (tab) {
    if (tab && document.getElementById("sb-sec-" + tab)) {
      switchClaimType(tab);
    }
    openModal();
  };

  tabBtns.forEach(function (btn) {
    btn.addEventListener("click", function () {
      switchClaimType(btn.getAttribute("data-ctype"));
    });
  });

  fab.addEventListener("click", openModal);
  closeBtn.addEventListener("click", closeModal);
  overlay.addEventListener("click", function (e) {
    if (e.target === overlay) closeModal();
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && overlay.classList.contains("sb-open")) closeModal();
  });

  fileInput.addEventListener("change", function () {
    clearError();
    resultEl.style.display = "none";
    resultEl.innerHTML = "";
    var file = fileInput.files && fileInput.files[0];
    if (!file) {
      previewImg.style.display = "none";
      fileNameEl.style.display = "none";
      return;
    }
    if (file.size > 5 * 1024 * 1024) {
      showError("Rasm hajmi 5 MB dan oshmasligi kerak. Kichikroq rasm tanlang.");
      fileInput.value = "";
      previewImg.style.display = "none";
      fileNameEl.style.display = "none";
      return;
    }
    fileNameEl.textContent = file.name;
    fileNameEl.style.display = "block";
    var reader = new FileReader();
    reader.onload = function (ev) {
      previewImg.src = ev.target.result;
      previewImg.style.display = "block";
    };
    reader.readAsDataURL(file);
  });

  function copyClaimText(textarea) {
    if (!textarea) return;
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(textarea.value).then(function () {
        showToast("Ariza matni nusxalandi!");
      }).catch(function () {
        textarea.select();
        document.execCommand("copy");
        showToast("Ariza matni nusxalandi!");
      });
    } else {
      textarea.select();
      document.execCommand("copy");
      showToast("Ariza matni nusxalandi!");
    }
  }

  function pushSummaryToLeadForm(summary) {
    var safeSummary = String(summary || "");
    if (safeSummary.length > 950) safeSummary = safeSummary.slice(0, 947) + "...";
    var noteField = findOutsideField("textarea, input[name*='note' i], input[placeholder*='izoh' i], input[placeholder*='texpasport' i]");
    closeModal();
    if (noteField) {
      noteField.value = safeSummary;
      noteField.dispatchEvent(new Event("input", { bubbles: true }));
      noteField.scrollIntoView({ behavior: "smooth", block: "center" });
      showToast("Bobur xulosasi ariza formasiga kiritildi!");
    } else if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(safeSummary).then(function () {
        showToast("Xulosa nusxalandi — ariza matnidan foydalaning.");
      }).catch(function () {
        showToast("Xulosa tayyor — ariza matnini nusxalab oling.");
      });
    } else {
      showToast("Xulosa tayyor — ariza matnini nusxalab oling.");
    }
  }

  function bindClaimActions(summaryBuilder) {
    var copyBtn = document.getElementById("sb-copy-btn");
    var fillBtn = document.getElementById("sb-fill-btn");
    var claimTextarea = document.getElementById("sb-claim-text");
    if (copyBtn && claimTextarea) {
      copyBtn.addEventListener("click", function () {
        copyClaimText(claimTextarea);
      });
    }
    if (fillBtn) {
      fillBtn.addEventListener("click", function () {
        pushSummaryToLeadForm(summaryBuilder());
      });
    }
  }

  function renderAvtoResult(data) {
    var t = data.tahlil || {};
    var parts = t.shikastlangan_qismlar || [];
    var html = "";

    html += '<div class="sb-bubble"><strong>Bobur:</strong> ' + esc(t.bobur_xabari || "Baholash tugadi.") + "</div>";

    if (data.success) {
      var safeText = "Ko'rinmaydi (tekshirish kerak)";
      if (t.yurgizish_xavfsizmi === true) safeText = "Xavfsiz ko'rinadi";
      if (t.yurgizish_xavfsizmi === false) safeText = "Ehtiyot bo'ling / evakuator";

      html += '<div class="sb-meta-grid">' +
        '<div class="sb-meta-item"><div class="sb-meta-label">Aniqlangan avto</div><div class="sb-meta-value">' + esc(t.aniqlangan_avto || "Ko'rsatilmagan") + '</div></div>' +
        '<div class="sb-meta-item"><div class="sb-meta-label">Shikast darajasi</div><div class="sb-meta-value">' + esc(SEVERITY_LABELS[t.umumiy_shikast_darajasi] || t.umumiy_shikast_darajasi) + '</div></div>' +
        '<div class="sb-meta-item"><div class="sb-meta-label">Harakatlanish</div><div class="sb-meta-value">' + esc(safeText) + '</div></div>' +
        '<div class="sb-meta-item"><div class="sb-meta-label">Rasm tekshiruvi</div><div class="sb-meta-value">' + esc(t.rasm_tekshiruvi || "—") + '</div></div>' +
      '</div>';

      if (data.jami_max_som > 0) {
        html += '<div class="sb-price-box">' +
          '<div class="sb-price-label">Taxminiy ta’mirlash smetasi</div>' +
          '<div class="sb-price-num">' + esc(formatRange(data.jami_min_som, data.jami_max_som)) + '</div>' +
          '<div class="sb-price-note">' + esc(data.smeta_eslatma || "") + '</div>' +
        '</div>';
      }

      for (var i = 0; i < parts.length; i++) {
        var p = parts[i];
        var actionLabel = ACTION_LABELS[p.tavsiya_ish] || p.tavsiya_ish;
        html += '<div class="sb-part">' +
          '<div>' +
            '<div class="sb-part-name">' + esc(p.qism_nomi) + '</div>' +
            '<div class="sb-part-meta">' + esc(p.shikast_turi) + '</div>' +
            '<span class="sb-part-action">' + esc(actionLabel) + '</span>' +
          '</div>' +
          '<div class="sb-part-right">' +
            '<div class="sb-part-price">' + esc(formatRange(p.taxminiy_narx_min_som, p.taxminiy_narx_max_som)) + '</div>' +
          '</div>' +
        '</div>';
      }

      if (t.tayyor_ariza_matni) {
        html += '<div class="sb-claim-wrap">' +
          '<p class="sb-claim-title">Sug‘urta kompaniyasi uchun tayyor ariza matni</p>' +
          '<textarea id="sb-claim-text" readonly>' + esc(t.tayyor_ariza_matni) + '</textarea>' +
          '<div class="sb-claim-actions">' +
            '<button id="sb-copy-btn" class="sb-btn-secondary" type="button">Arizani nusxalash</button>' +
            '<button id="sb-fill-btn" class="sb-btn-primary" type="button">Ariza formasiga kiritish</button>' +
          '</div>' +
        '</div>';
      }
    }

    resultEl.innerHTML = html;
    resultEl.style.display = "block";

    bindClaimActions(function () {
      var partNames = [];
      for (var i = 0; i < parts.length; i++) {
        if (parts[i].qism_nomi) partNames.push(parts[i].qism_nomi);
      }
      return "ZARAR ARIZASI (Avto | Bobur AI)" +
        (t.aniqlangan_avto ? " | Avto: " + t.aniqlangan_avto : "") +
        " | Daraja: " + (SEVERITY_LABELS[t.umumiy_shikast_darajasi] || t.umumiy_shikast_darajasi) +
        (partNames.length ? " | Qismlar: " + partNames.join(", ") : "") +
        (data.jami_max_som > 0 ? " | Taxminiy smeta: " + formatRange(data.jami_min_som, data.jami_max_som) : "");
    });
  }

  function renderUniversalClaimResult(data) {
    var t = data.tahlil || {};
    var items = t.zarar_royxati || [];
    var docs = t.kerakli_hujjatlar || [];
    var html = "";

    html += '<div class="sb-bubble"><strong>Bobur:</strong> ' + esc(t.bobur_xabari || "Tahlil tugadi.") + "</div>";

    if (data.success) {
      if (t.xavfsizlik_maslahati) {
        html += '<div class="sb-safe-box"><strong>Muhim eslatma:</strong> ' + esc(t.xavfsizlik_maslahati) + "</div>";
      }

      html += '<div class="sb-meta-grid">' +
        '<div class="sb-meta-item"><div class="sb-meta-label">Sug‘urta turi</div><div class="sb-meta-value">' + esc(data.sugurta_nomi || "—") + '</div></div>' +
        '<div class="sb-meta-item"><div class="sb-meta-label">Holat</div><div class="sb-meta-value">' + esc(UNIVERSAL_STATUS_LABELS[t.umumiy_holat] || t.umumiy_holat) + '</div></div>' +
        '<div class="sb-meta-item" style="grid-column:1/-1"><div class="sb-meta-label">Tekshiruv izohi</div><div class="sb-meta-value">' + esc(t.rasm_tekshiruvi || "—") + '</div></div>' +
      '</div>';

      if (data.jami_max_som > 0) {
        var boxLabel = data.claim_type === "tibbiy"
          ? "Qoplash uchun ko'rsatilgan summa"
          : "Taxminiy zarar / ta’mirlash smetasi";
        html += '<div class="sb-price-box">' +
          '<div class="sb-price-label">' + esc(boxLabel) + '</div>' +
          '<div class="sb-price-num">' + esc(formatRange(data.jami_min_som, data.jami_max_som)) + '</div>' +
          '<div class="sb-price-note">' + esc(data.smeta_eslatma || "") + '</div>' +
        '</div>';
      } else if (t.aniqlangan_summa_som && t.aniqlangan_summa_som > 0) {
        html += '<div class="sb-price-box">' +
          '<div class="sb-price-label">Ko‘rsatilgan / chekdagi summa</div>' +
          '<div class="sb-price-num">' + esc(formatSom(t.aniqlangan_summa_som)) + '</div>' +
          '<div class="sb-price-note">' + esc(data.smeta_eslatma || "") + '</div>' +
        '</div>';
      }

      for (var i = 0; i < items.length; i++) {
        var it = items[i];
        var actionLabel = ACTION_LABELS[it.tavsiya_ish] || it.tavsiya_ish;
        var priceText = it.taxminiy_narx_max_som > 0
          ? formatRange(it.taxminiy_narx_min_som, it.taxminiy_narx_max_som)
          : "Ekspert baholaydi";
        html += '<div class="sb-part">' +
          '<div>' +
            '<div class="sb-part-name">' + esc(it.element_nomi) + '</div>' +
            '<div class="sb-part-meta">' + esc(it.zarar_turi) + '</div>' +
            '<span class="sb-part-action">' + esc(actionLabel) + '</span>' +
          '</div>' +
          '<div class="sb-part-right">' +
            '<div class="sb-part-price">' + esc(priceText) + '</div>' +
          '</div>' +
        '</div>';
      }

      if (docs.length > 0) {
        html += '<div class="sb-docs-box"><p class="sb-docs-title">Talab qilinishi mumkin bo‘lgan hujjatlar:</p><ul class="sb-docs-list">';
        for (var d = 0; d < docs.length; d++) {
          html += '<li>' + esc(docs[d]) + '</li>';
        }
        html += '</ul></div>';
      }

      if (t.tayyor_ariza_matni) {
        html += '<div class="sb-claim-wrap">' +
          '<p class="sb-claim-title">Sug‘urta kompaniyasi uchun tayyor ariza matni</p>' +
          '<textarea id="sb-claim-text" readonly>' + esc(t.tayyor_ariza_matni) + '</textarea>' +
          '<div class="sb-claim-actions">' +
            '<button id="sb-copy-btn" class="sb-btn-secondary" type="button">Arizani nusxalash</button>' +
            '<button id="sb-fill-btn" class="sb-btn-primary" type="button">Ariza formasiga kiritish</button>' +
          '</div>' +
        '</div>';
      }
    }

    resultEl.innerHTML = html;
    resultEl.style.display = "block";

    bindClaimActions(function () {
      var names = [];
      for (var i = 0; i < items.length; i++) {
        if (items[i].element_nomi) names.push(items[i].element_nomi);
      }
      var sumPart = "";
      if (data.jami_max_som > 0) {
        sumPart = " | Summa/smeta: " + formatRange(data.jami_min_som, data.jami_max_som);
      } else if (t.aniqlangan_summa_som && t.aniqlangan_summa_som > 0) {
        sumPart = " | Summa: " + formatSom(t.aniqlangan_summa_som);
      }
      return "SUG'URTA MUROJAATI (" + (data.sugurta_nomi || data.claim_type) + " | Bobur AI)" +
        " | Holat: " + (UNIVERSAL_STATUS_LABELS[t.umumiy_holat] || t.umumiy_holat) +
        (names.length ? " | Bandlar: " + names.join(", ") : "") +
        sumPart;
    });
  }

  submitBtn.addEventListener("click", async function () {
    clearError();
    resultEl.style.display = "none";
    resultEl.innerHTML = "";

    var file = fileInput.files && fileInput.files[0];

    if (activeClaimType === "avto") {
      if (!file) {
        showError("Avto zararini baholash uchun avval shikastlangan mashina rasmini tanlang.");
        return;
      }
      var avtoFd = new FormData();
      avtoFd.append("file", file);
      var m = strVal("sb-model", "");
      var n = strVal("sb-note", "");
      if (m) avtoFd.append("avto_model", m);
      if (n) avtoFd.append("hodisa_izohi", n);

      submitBtn.disabled = true;
      submitBtn.textContent = "Bobur avto zararini tahlil qilmoqda...";
      try {
        var aRes = await fetch("/api/bobur/damage-estimate", { method: "POST", body: avtoFd });
        var aCt = aRes.headers.get("content-type") || "";
        var aData = aCt.indexOf("application/json") !== -1
          ? await aRes.json()
          : { detail: "Server kutilmagan javob qaytardi (" + aRes.status + ")." };
        if (!aRes.ok) {
          showError(typeof aData.detail === "string" ? aData.detail : "Xatolik yuz berdi (" + aRes.status + ").");
          return;
        }
        renderAvtoResult(aData);
      } catch (err) {
        showError("Server bilan aloqa uzildi. Internetni tekshirib qayta urinib ko'ring.");
      } finally {
        submitBtn.disabled = false;
        submitBtn.textContent = defaultBtnText();
      }
      return;
    }

    var fd = new FormData();
    fd.append("claim_type", activeClaimType);
    if (file && UPLOAD_META[activeClaimType]) {
      fd.append("file", file);
    }

    var hodisaTuri = "";
    var obekt = "";
    var sana = "";
    var summa = "";
    var izoh = "";

    if (activeClaimType === "mol_mulk") {
      obekt = strVal("sb-mm-type", "");
      hodisaTuri = strVal("sb-mm-event", "");
      sana = strVal("sb-mm-date", "");
      izoh = strVal("sb-mm-note", "");
    } else if (activeClaimType === "sayohat") {
      hodisaTuri = strVal("sb-trv-event", "");
      obekt = strVal("sb-trv-dest", "");
      summa = strVal("sb-trv-sum", "");
      sana = strVal("sb-trv-date", "");
      izoh = strVal("sb-trv-note", "");
    } else if (activeClaimType === "baxtsiz_hodisa") {
      hodisaTuri = strVal("sb-bh-event", "");
      sana = strVal("sb-bh-date", "");
      izoh = strVal("sb-bh-note", "");
    } else if (activeClaimType === "hayot") {
      hodisaTuri = strVal("sb-life-event", "");
      summa = strVal("sb-life-sum", "");
      sana = strVal("sb-life-date", "");
      izoh = strVal("sb-life-note", "");
    } else if (activeClaimType === "tibbiy") {
      hodisaTuri = strVal("sb-dms-event", "");
      obekt = strVal("sb-dms-clinic", "");
      summa = strVal("sb-dms-sum", "");
      sana = strVal("sb-dms-date", "");
      izoh = strVal("sb-dms-note", "");
    }

    if (!file && !izoh && !obekt && !summa) {
      showError("Iltimos, hodisa tafsilotini yozing yoki tegishli rasm yuklang.");
      return;
    }

    if (hodisaTuri) fd.append("hodisa_turi", hodisaTuri);
    if (obekt) fd.append("obekt_yoki_joy", obekt);
    if (sana) fd.append("hodisa_sanasi", sana);
    if (summa) fd.append("taxminiy_summa", summa);
    if (izoh) fd.append("hodisa_izohi", izoh);

    submitBtn.disabled = true;
    submitBtn.textContent = file && UPLOAD_META[activeClaimType]
      ? "Bobur rasm va tafsilotni tahlil qilmoqda..."
      : "Bobur ariza va hujjatlarni tayyorlamoqda...";

    try {
      var res = await fetch("/api/bobur/universal-claim", { method: "POST", body: fd });
      var ct = res.headers.get("content-type") || "";
      var data = ct.indexOf("application/json") !== -1
        ? await res.json()
        : { detail: "Server kutilmagan javob qaytardi (" + res.status + ")." };
      if (!res.ok) {
        showError(typeof data.detail === "string" ? data.detail : "Xatolik yuz berdi (" + res.status + ").");
        return;
      }
      renderUniversalClaimResult(data);
    } catch (err) {
      showError("Server bilan aloqa uzildi. Internetni tekshirib qayta urinib ko'ring.");
    } finally {
      submitBtn.disabled = false;
      submitBtn.textContent = defaultBtnText();
    }
  });
})();

/* ==========================================================
   SAHIFA ICHIDAGI MALIKA & BOBUR CHAT KARTALARINI JONLANTIRISH
   ========================================================== */
(function () {
  var QUICK_CHIPS = {
    malika: [
      "2026 OSAGO narxlari qancha?",
      "KASKO bilan Mini-KASKO farqi?",
      "Sayohat sug'urtasi kerak",
      "Uyimni sug'urta qilmoqchiman"
    ],
    bobur: [
      "Cobalt 2024 qiymati va zarari?",
      "Kvartirani suv bosdi, nima qilay?",
      "Reys kechikdi, qoplama bormi?",
      "DMS chekini qanday qoplataman?"
    ]
  };

  function esc(val) {
    return String(val == null ? "" : val)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function findCardContainer(inputEl, agent) {
    var node = inputEl.parentElement;
    var best = null;
    for (var depth = 0; depth < 6 && node && node !== document.body; depth++) {
      var text = (node.textContent || "").toLowerCase();
      var hasMalika = text.indexOf("malika") !== -1;
      var hasBobur = text.indexOf("bobur") !== -1;
      if (hasMalika && hasBobur) break;
      if ((agent === "malika" && hasMalika) || (agent === "bobur" && hasBobur)) {
        best = node;
      }
      node = node.parentElement;
    }
    return best || inputEl.parentElement.parentElement || inputEl.parentElement;
  }

  function findChatLog(card, inputEl, agent) {
    var greetKey = agent === "malika" ? "salom! men malika" : "salom! men bobur";
    var candidates = card.querySelectorAll("div");
    var found = null;
    for (var i = 0; i < candidates.length; i++) {
      var el = candidates[i];
      if (el.contains(inputEl)) continue;
      var txt = (el.textContent || "").toLowerCase();
      if (txt.indexOf(greetKey) !== -1) {
        if (!found || el.contains(found) === false) {
          found = el;
        }
      }
    }
    if (found) {
      var scrollParent = found.parentElement;
      if (scrollParent && scrollParent !== card && !scrollParent.contains(inputEl)) {
        scrollParent.classList.add("sy-chat-log-scroll");
        return scrollParent;
      }
      found.classList.add("sy-chat-log-scroll");
      return found;
    }
    var fallbackLog = document.createElement("div");
    fallbackLog.className = "sy-chat-log-scroll";
    var row = inputEl.closest("form") || inputEl.parentElement;
    card.insertBefore(fallbackLog, row);
    return fallbackLog;
  }

  function findSendButton(inputEl, card) {
    var row = inputEl.closest("form") || inputEl.parentElement;
    var btn = row ? row.querySelector("button") : null;
    if (!btn && row && row.parentElement && row.parentElement !== card) {
      btn = row.parentElement.querySelector("button");
    }
    return btn;
  }

  function appendMessage(logEl, agent, role, text, actions, extraClass) {
    var row = document.createElement("div");
    row.className = "sy-msg-row " + (role === "user" ? "sy-user" : "sy-ai") + (extraClass ? " " + extraClass : "");

    if (role !== "user") {
      var av = document.createElement("div");
      av.className = "sy-msg-avatar sy-" + agent;
      av.textContent = agent === "malika" ? "M" : "B";
      row.appendChild(av);
    }

    var col = document.createElement("div");
    col.className = "sy-msg-col";

    var bubble = document.createElement("div");
    bubble.className = "sy-msg-bubble sy-" + agent;
    bubble.textContent = text;
    col.appendChild(bubble);

    if (actions && actions.length > 0) {
      var actWrap = document.createElement("div");
      actWrap.className = "sy-actions";
      for (var i = 0; i < actions.length; i++) {
        (function (act) {
          if (!act || act.kind === "none" || !act.label) return;
          var btn = document.createElement("button");
          btn.type = "button";
          btn.className = "sy-action-btn sy-" + agent;
          btn.textContent = act.label;
          btn.addEventListener("click", function () {
            if (act.kind === "open_modal") {
              if (agent === "malika" && window.SoyabonOpenMalika) {
                window.SoyabonOpenMalika(act.target_tab || "osago");
              } else if (agent === "bobur" && window.SoyabonOpenBobur) {
                window.SoyabonOpenBobur(act.target_tab || "avto");
              }
            } else if (act.kind === "fill_lead" && window.SoyabonFillLead) {
              var note = act.lead_note || (agent === "malika" ? "Malika AI chat murojaati" : "Bobur AI chat murojaati");
              window.SoyabonFillLead(note, agent === "malika" ? "Malika tavsiyasi" : "Bobur xulosasi");
            }
          });
          actWrap.appendChild(btn);
        })(actions[i]);
      }
      if (actWrap.children.length > 0) {
        col.appendChild(actWrap);
      }
    }

    row.appendChild(col);
    logEl.appendChild(row);
    logEl.scrollTop = logEl.scrollHeight;
    return row;
  }

  function enhanceCard(inputEl, agent) {
    if (!inputEl || inputEl.dataset.syEnhanced === "1") return;
    inputEl.dataset.syEnhanced = "1";

    var card = findCardContainer(inputEl, agent);
    if (card) card.setAttribute("data-sy-chat-card", "1");

    var logEl = findChatLog(card, inputEl, agent);
    var oldBtn = findSendButton(inputEl, card);
    var sendBtn = oldBtn;

    if (oldBtn && oldBtn.parentNode) {
      var cloned = oldBtn.cloneNode(true);
      cloned.type = "button";
      cloned.removeAttribute("onclick");
      oldBtn.parentNode.replaceChild(cloned, oldBtn);
      sendBtn = cloned;
    }

    var inputRow = inputEl.closest("form") || inputEl.parentElement;
    var chipsWrap = document.createElement("div");
    chipsWrap.className = "sy-chips";
    var chips = QUICK_CHIPS[agent] || [];
    for (var c = 0; c < chips.length; c++) {
      (function (qText) {
        var chip = document.createElement("button");
        chip.type = "button";
        chip.className = "sy-chip sy-" + agent;
        chip.textContent = qText;
        chip.addEventListener("click", function () {
          inputEl.value = qText;
          sendMessage();
        });
        chipsWrap.appendChild(chip);
      })(chips[c]);
    }
    if (inputRow && inputRow.parentNode) {
      inputRow.parentNode.insertBefore(chipsWrap, inputRow);
    }

    var history = [];
    var busy = false;

    async function sendMessage() {
      if (busy) return;
      var msg = (inputEl.value || "").trim();
      if (!msg) return;

      busy = true;
      inputEl.value = "";
      inputEl.disabled = true;
      if (sendBtn) sendBtn.disabled = true;

      appendMessage(logEl, agent, "user", msg, null, "");
      var typingRow = appendMessage(
        logEl,
        agent,
        "ai",
        agent === "malika" ? "Malika o'ylab javob tayyorlamoqda..." : "Bobur hisoblab tahlil qilmoqda...",
        null,
        "sy-typing"
      );

      try {
        var res = await fetch("/api/soyabon/chat", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            agent: agent,
            message: msg,
            history: history.slice(-10)
          })
        });
        var ct = res.headers.get("content-type") || "";
        var data = ct.indexOf("application/json") !== -1
          ? await res.json()
          : { detail: "Server kutilmagan javob qaytardi (" + res.status + ")." };

        if (typingRow && typingRow.parentNode) typingRow.parentNode.removeChild(typingRow);

        if (!res.ok) {
          var errMsg = typeof data.detail === "string" ? data.detail : "Xatolik yuz berdi (" + res.status + ").";
          appendMessage(logEl, agent, "ai", errMsg, null, "sy-err");
          return;
        }

        var replyText = data.reply || "Javob olinmadi, iltimos qayta urinib ko'ring.";
        appendMessage(logEl, agent, "ai", replyText, data.suggested_actions || [], "");

        history.push({ role: "user", text: msg });
        history.push({ role: "model", text: replyText });
        if (history.length > 12) history = history.slice(-12);
      } catch (err) {
        if (typingRow && typingRow.parentNode) typingRow.parentNode.removeChild(typingRow);
        appendMessage(
          logEl,
          agent,
          "ai",
          "Server bilan aloqa uzildi. Internetni tekshirib qayta yozing.",
          null,
          "sy-err"
        );
      } finally {
        busy = false;
        inputEl.disabled = false;
        if (sendBtn) sendBtn.disabled = false;
        inputEl.focus();
      }
    }

    if (sendBtn) {
      sendBtn.addEventListener("click", function (e) {
        e.preventDefault();
        e.stopImmediatePropagation();
        sendMessage();
      }, true);
    }

    var formEl = inputEl.closest("form");
    if (formEl) {
      formEl.removeAttribute("onsubmit");
      formEl.addEventListener("submit", function (e) {
        e.preventDefault();
        e.stopImmediatePropagation();
        sendMessage();
      }, true);
    }

    inputEl.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        e.stopImmediatePropagation();
        sendMessage();
      }
    }, true);
  }

  function initInlineChats() {
    var inputs = document.querySelectorAll("input[type='text'], input:not([type]), textarea");
    for (var i = 0; i < inputs.length; i++) {
      var el = inputs[i];
      if (el.closest("#sm-overlay") || el.closest("#sb-overlay")) continue;
      if (el.dataset.syEnhanced === "1") continue;

      var ph = (el.getAttribute("placeholder") || "").toLowerCase();
      if (ph.indexOf("malika") !== -1) {
        enhanceCard(el, "malika");
        continue;
      }
      if (ph.indexOf("cobalt") !== -1 || ph.indexOf("bobur") !== -1) {
        enhanceCard(el, "bobur");
        continue;
      }

      var node = el.parentElement;
      for (var d = 0; d < 4 && node && node !== document.body; d++) {
        var t = (node.textContent || "").toLowerCase();
        var hasM = t.indexOf("malika") !== -1 && t.indexOf("maslahatchi") !== -1;
        var hasB = t.indexOf("bobur") !== -1 && t.indexOf("baholovchi") !== -1;
        if (hasM && hasB) break;
        if (hasM && ph.indexOf("ism") === -1 && ph.indexOf("tel") === -1 && ph.indexOf("izoh") === -1) {
          enhanceCard(el, "malika");
          break;
        }
        if (hasB && ph.indexOf("ism") === -1 && ph.indexOf("tel") === -1 && ph.indexOf("izoh") === -1) {
          enhanceCard(el, "bobur");
          break;
        }
        node = node.parentElement;
      }
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initInlineChats);
  } else {
    initInlineChats();
  }
  setTimeout(initInlineChats, 600);
})();
</script>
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


def get_gemini_model() -> str:
    return os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL).strip() or DEFAULT_GEMINI_MODEL


def get_gemini_client() -> genai.Client:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise HTTPException(
            status_code=500,
            detail="Serverda GEMINI_API_KEY sozlanmagan. Render Environment bo'limiga qo'shing.",
        )
    return genai.Client(api_key=api_key)


def format_som_py(amount: int) -> str:
    return f"{int(amount):,}".replace(",", " ") + " so'm"


# ==========================================================
# JONLI CHAT SXEMALARI (SAHIFA ICHIDAGI MALIKA & BOBUR)
# ==========================================================
class ChatMessage(BaseModel):
    role: Literal["user", "model"]
    text: str = Field(..., min_length=1, max_length=2000)


class SoyabonChatRequest(BaseModel):
    agent: Literal["malika", "bobur"]
    message: str = Field(..., min_length=1, max_length=2000)
    history: list[ChatMessage] = Field(default_factory=list, max_length=20)


class SoyabonChatAction(BaseModel):
    label: str = Field(description="Tugma matni (qisqa, 2-4 so'z)")
    kind: Literal["open_modal", "fill_lead", "none"] = Field(default="none")
    target_tab: Optional[str] = Field(
        default=None,
        description="Modal tab nomi (masalan: osago, kasko, avto, mol_mulk, sayohat, baxtsiz_hodisa, hayot, tibbiy)",
    )
    lead_note: Optional[str] = Field(
        default=None,
        description="Agar kind='fill_lead' bo'lsa, ariza formasiga tushadigan qisqa xulosa",
    )


class SoyabonChatResponseData(BaseModel):
    reply: str = Field(description="Mijozga o'zbek tilida toza, amaliy va tabiiy javob (Markdownsiz)")
    suggested_actions: list[SoyabonChatAction] = Field(
        default_factory=list,
        description="Mijoz ishini tezroq bitirishi uchun 0-2 ta tugma",
    )


# ==========================================================
# MALIKA (OSAGO + KO'P TARMOQLI SUG'URTA) SXEMALARI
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


class DocScanData(BaseModel):
    hujjat_turi: Optional[str] = Field(default=None)
    qisqa_xulosa: str = Field(description="Rasmdan o'qilgan asosiy tafsilotlar")
    aniqlangan_maydon_m2: Optional[float] = Field(default=None)
    aniqlangan_hudud: Optional[str] = Field(default=None)
    aniqlangan_avto: Optional[str] = Field(default=None)
    aniqlangan_yil: Optional[int] = Field(default=None)
    malika_izohi: str = Field(description="Mijozga 1-2 jumlalik samimiy o'zbekcha izoh")


class UniversalRow(BaseModel):
    label: str
    value: str


class UniversalPartnerOffer(BaseModel):
    kompaniya: str
    reyting: float
    narx_som: int
    qoplama_matn: str
    afzallik: str


class UniversalQuoteResponse(BaseModel):
    success: bool
    insurance_type: str
    sugurta_nomi: str
    malika_xabari: str
    hujjat_xulosasi: Optional[str] = None
    narx_label: str
    taxminiy_narx_som: int
    narx_eslatma: str
    ariza_xulosasi: str
    qatorlar: list[UniversalRow]
    takliflar: list[UniversalPartnerOffer]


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


def build_demo_offers(base_price: int, coverage_text: str, perks: list[str]) -> list[UniversalPartnerOffer]:
    round_step = 10_000 if base_price >= 500_000 else 5_000

    def rnd(mult: float) -> int:
        return max(round_step, round((base_price * mult) / round_step) * round_step)

    return [
        UniversalPartnerOffer(
            kompaniya="O'zbekinvest",
            reyting=4.9,
            narx_som=rnd(1.0),
            qoplama_matn=coverage_text,
            afzallik=perks[0],
        ),
        UniversalPartnerOffer(
            kompaniya="Kapital Sug'urta",
            reyting=4.8,
            narx_som=rnd(0.96),
            qoplama_matn=coverage_text,
            afzallik=perks[1],
        ),
        UniversalPartnerOffer(
            kompaniya="Gross Insurance",
            reyting=4.7,
            narx_som=rnd(1.04),
            qoplama_matn=coverage_text,
            afzallik=perks[2],
        ),
    ]


def calculate_universal_quote(
    insurance_type: str,
    muddat_oy: int,
    avto_narxi_mln: float,
    avto_yili: int,
    kasko_paketi: str,
    mulk_turi: str,
    maydon_m2: float,
    hudud_qolda: Optional[str],
    mulk_paketi: str,
    yonalish: str,
    sayohat_kunlari: int,
    kishilar_soni: int,
    sayohat_paketi: str,
    bh_toifa: str,
    yosh: int,
    hayot_muddat_yil: int,
    oylik_badal_som: int,
    dms_turi: str,
    dms_daraja: str,
    doc_scan: Optional[DocScanData] = None,
) -> UniversalQuoteResponse:
    sugurta_nomi = INSURANCE_LABELS[insurance_type]
    dur_oy = 6 if muddat_oy == 6 else 12
    dur_mult = 0.65 if dur_oy == 6 else 1.0
    hujjat_xulosasi = doc_scan.qisqa_xulosa if doc_scan and doc_scan.qisqa_xulosa else None

    if insurance_type == "kasko":
        price_mln = max(20.0, min(5000.0, avto_narxi_mln))
        year = doc_scan.aniqlangan_yil if (doc_scan and doc_scan.aniqlangan_yil and 1990 <= doc_scan.aniqlangan_yil <= 2027) else max(1990, min(2027, avto_yili))
        detected_car = doc_scan.aniqlangan_avto if (doc_scan and doc_scan.aniqlangan_avto) else None
        pkg = "mini" if kasko_paketi == "mini" else "full"
        coverage = int(price_mln * 1_000_000)
        rate = 0.012 if pkg == "mini" else 0.032
        min_price = 600_000 if pkg == "mini" else 1_800_000
        age_factor = 1.2 if year < 2015 else (1.1 if year < 2020 else 1.0)
        est_price = max(min_price, round((coverage * rate * age_factor * dur_mult) / 10_000) * 10_000)
        pkg_label = "Mini-KASKO" if pkg == "mini" else "To'liq KASKO"

        qatorlar = [
            UniversalRow(label="Paket", value=pkg_label),
            UniversalRow(label="Avto qiymati", value=format_som_py(coverage)),
            UniversalRow(label="Ishlab chiqarilgan yili", value=str(year)),
            UniversalRow(label="Muddat", value=f"{dur_oy} oy"),
        ]
        if detected_car:
            qatorlar.insert(0, UniversalRow(label="Aniqlangan avto", value=detected_car))

        note = "Demo hisob-kitob: yakuniy KASKO tarifi franshiza, haydovchi tajribasi va avto ko'rigiga qarab belgilanadi."
        msg = (
            f"{pkg_label} uchun dastlabki (demo) hisob-kitob tayyor. "
            f"Taqdim etilgan qiymat va yilga qarab taxminiy narx {format_som_py(est_price)} atrofida chiqdi."
        )
        if doc_scan and doc_scan.malika_izohi:
            msg = doc_scan.malika_izohi + " " + msg
        offers = build_demo_offers(
            est_price,
            format_som_py(coverage),
            ["24/7 evakuator va shisha himoyasi (demo)", "Bobur AI bilan tezkor ariza (demo)", "Chegirmali franshiza varianti (demo)"],
        )
        return UniversalQuoteResponse(
            success=True,
            insurance_type=insurance_type,
            sugurta_nomi=sugurta_nomi,
            malika_xabari=msg,
            hujjat_xulosasi=hujjat_xulosasi,
            narx_label=f"Taxminiy {pkg_label} narxi ({dur_oy} oy, demo)",
            taxminiy_narx_som=est_price,
            narx_eslatma=note,
            ariza_xulosasi=f"{pkg_label} | Avto: {detected_car or 'kiritilmagan'} ({year}) | Qiymat: {int(price_mln)} mln | {dur_oy} oy",
            qatorlar=qatorlar,
            takliflar=offers,
        )

    if insurance_type == "mol_mulk":
        area = doc_scan.aniqlangan_maydon_m2 if (doc_scan and doc_scan.aniqlangan_maydon_m2 and 10 <= doc_scan.aniqlangan_maydon_m2 <= 5000) else max(10.0, min(5000.0, maydon_m2))
        region = doc_scan.aniqlangan_hudud if (doc_scan and doc_scan.aniqlangan_hudud) else (hudud_qolda or "Boshqa viloyat")
        is_tashkent = "toshkent" in region.lower()
        type_map = {
            "kvartira": ("Kvartira", 8_000_000 if is_tashkent else 5_000_000),
            "hovli": ("Hovli / uy-joy", 6_000_000 if is_tashkent else 4_000_000),
            "biznes_joy": ("Do'kon / ofis / ombor", 10_000_000 if is_tashkent else 6_000_000),
        }
        m_label, per_m2 = type_map.get(mulk_turi, type_map["kvartira"])
        pkg_map = {
            "bazaviy": ("Bazaviy", 0.0015),
            "standart": ("Standart", 0.0025),
            "kengaytirilgan": ("Kengaytirilgan", 0.0040),
        }
        p_label, rate = pkg_map.get(mulk_paketi, pkg_map["standart"])
        coverage = int(area * per_m2)
        est_price = max(250_000, round((coverage * rate * dur_mult) / 10_000) * 10_000)

        qatorlar = [
            UniversalRow(label="Mulk turi", value=m_label),
            UniversalRow(label="Maydoni", value=f"{area:g} m²"),
            UniversalRow(label="Hudud", value=region),
            UniversalRow(label="Himoya paketi", value=p_label),
            UniversalRow(label="Taxminiy qoplama", value=format_som_py(coverage)),
            UniversalRow(label="Muddat", value=f"{dur_oy} oy"),
        ]
        note = "Demo hisob-kitob: yakuniy narx kadastr qiymati, qurilish turi va tanlangan xavflarga qarab belgilanadi."
        msg = f"{m_label} ({area:g} m²) uchun {p_label.lower()} paket bo'yicha taxminiy demo narx {format_som_py(est_price)} chiqdi."
        if doc_scan and doc_scan.malika_izohi:
            msg = doc_scan.malika_izohi + " " + msg
        offers = build_demo_offers(
            est_price,
            format_som_py(coverage),
            ["Yong'in va suv bosishidan tez to'lov (demo)", "Qo'shnilarga zarar qoplamasi bilan (demo)", "Ichki jihozlar himoyasi qo'shimchasi (demo)"],
        )
        return UniversalQuoteResponse(
            success=True,
            insurance_type=insurance_type,
            sugurta_nomi=sugurta_nomi,
            malika_xabari=msg,
            hujjat_xulosasi=hujjat_xulosasi,
            narx_label=f"Taxminiy mol-mulk narxi ({dur_oy} oy, demo)",
            taxminiy_narx_som=est_price,
            narx_eslatma=note,
            ariza_xulosasi=f"{m_label} | {area:g} m² | {region} | Paket: {p_label} | {dur_oy} oy",
            qatorlar=qatorlar,
            takliflar=offers,
        )

    if insurance_type == "sayohat":
        days = max(1, min(365, sayohat_kunlari))
        people = max(1, min(20, kishilar_soni))
        dest_map = {
            "turkiya_osiyo": ("Turkiya / Dubay / Osiyo", 14_000),
            "umra": ("Umra / Saudiya Arabistoni", 16_000),
            "shengen": ("Shengen / Yevropa", 22_000),
            "dunyo": ("Butun dunyo", 28_000),
        }
        d_label, daily = dest_map.get(yonalish, dest_map["turkiya_osiyo"])
        lim_map = {
            "30k": ("30 000 EUR/USD", 1.0),
            "50k": ("50 000 EUR/USD", 1.25),
            "100k": ("100 000 EUR/USD", 1.6),
        }
        l_label, l_mult = lim_map.get(sayohat_paketi, lim_map["30k"])
        est_price = max(60_000, round((daily * days * people * l_mult) / 5_000) * 5_000)

        qatorlar = [
            UniversalRow(label="Yo'nalish", value=d_label),
            UniversalRow(label="Muddat", value=f"{days} kun"),
            UniversalRow(label="Sayohatchilar", value=f"{people} kishi"),
            UniversalRow(label="Qoplama limiti", value=l_label),
        ]
        note = "Demo hisob-kitob: haqiqiy narx valyuta kursi, sayohatchi yoshi va qo'shimcha sport/bagaj variantlariga bog'liq."
        msg = f"{d_label} yo'nalishida {days} kunlik safar ({people} kishi) uchun taxminiy demo polis narxi {format_som_py(est_price)} chiqdi."
        if doc_scan and doc_scan.malika_izohi:
            msg = doc_scan.malika_izohi + " " + msg
        offers = build_demo_offers(
            est_price,
            l_label,
            ["24/7 xorijda tibbiy assistans (demo)", "Elchixona/viza uchun elektron polis (demo)", "Reys kechikishi va bagaj opsiyasi (demo)"],
        )
        return UniversalQuoteResponse(
            success=True,
            insurance_type=insurance_type,
            sugurta_nomi=sugurta_nomi,
            malika_xabari=msg,
            hujjat_xulosasi=hujjat_xulosasi,
            narx_label="Taxminiy sayohat polisi narxi (demo)",
            taxminiy_narx_som=est_price,
            narx_eslatma=note,
            ariza_xulosasi=f"{d_label} | {days} kun | {people} kishi | Limit: {l_label}",
            qatorlar=qatorlar,
            takliflar=offers,
        )

    if insurance_type == "baxtsiz_hodisa":
        people = max(1, min(50, kishilar_soni))
        cat_map = {
            "oddiy": ("Shaxsiy (standart)", 120_000, 30_000_000),
            "oilaviy": ("Oilaviy himoya", 100_000, 30_000_000),
            "bolalar": ("Bolalar / maktab", 90_000, 20_000_000),
            "sport": ("Sport / faol turmush", 240_000, 50_000_000),
        }
        c_label, per_person, cov_person = cat_map.get(bh_toifa, cat_map["oddiy"])
        total_cov = cov_person * people
        est_price = max(50_000, round((per_person * people * dur_mult) / 5_000) * 5_000)

        qatorlar = [
            UniversalRow(label="Toifa", value=c_label),
            UniversalRow(label="Kishilar soni", value=f"{people} kishi"),
            UniversalRow(label="Muddat", value=f"{dur_oy} oy"),
            UniversalRow(label="Umumiy qoplama", value=format_som_py(total_cov)),
        ]
        note = "Demo hisob-kitob: kasb turi va tanlangan qoplama summasiga qarab yakuniy narx o'zgarishi mumkin."
        msg = f"{c_label} paketi bo'yicha {people} kishi uchun {dur_oy} oylik taxminiy demo narx {format_som_py(est_price)} chiqdi."
        offers = build_demo_offers(
            est_price,
            format_som_py(total_cov),
            ["Jarohatda tezkor to'lov (demo)", "10 daqiqada onlayn rasmiylashtirish (demo)", "Oilaviy chegirma imkoniyati (demo)"],
        )
        return UniversalQuoteResponse(
            success=True,
            insurance_type=insurance_type,
            sugurta_nomi=sugurta_nomi,
            malika_xabari=msg,
            hujjat_xulosasi=None,
            narx_label=f"Taxminiy sug'urta narxi ({dur_oy} oy, demo)",
            taxminiy_narx_som=est_price,
            narx_eslatma=note,
            ariza_xulosasi=f"{c_label} | {people} kishi | {dur_oy} oy",
            qatorlar=qatorlar,
            takliflar=offers,
        )

    if insurance_type == "hayot":
        age = max(18, min(65, yosh))
        years = max(3, min(30, hayot_muddat_yil))
        monthly = max(100_000, min(50_000_000, int(oylik_badal_som)))
        total_paid = monthly * 12 * years
        cov_text = format_som_py(total_paid) + " + shartnoma bonusi"

        qatorlar = [
            UniversalRow(label="Mijoz yoshi", value=f"{age} yosh"),
            UniversalRow(label="Dastur muddati", value=f"{years} yil"),
            UniversalRow(label="Oylik badal", value=format_som_py(monthly)),
            UniversalRow(label="Jami to'lanadigan badal", value=format_som_py(total_paid)),
        ]
        note = "Demo ko'rinish: hayot sug'urtasida daromadlilik, soliq imtiyozlari va qoplama miqdori individual shartnoma asosida hisoblanadi."
        msg = (
            f"{years} yil davomida oyiga {format_som_py(monthly)} dan ajratsangiz, jami asosiy badal "
            f"{format_som_py(total_paid)} bo'ladi. Aniq himoya va foyda jadvali uchun maslahatga ariza qoldiring."
        )
        offers = build_demo_offers(
            monthly,
            cov_text,
            ["Uzoq muddatli jamg'arma va himoya (demo)", "Oylik / choraklik to'lov moslashuvi (demo)", "Shaxsiy maslahatchi ko'rigi (demo)"],
        )
        for off in offers:
            off.narx_som = monthly
        return UniversalQuoteResponse(
            success=True,
            insurance_type=insurance_type,
            sugurta_nomi=sugurta_nomi,
            malika_xabari=msg,
            hujjat_xulosasi=None,
            narx_label="Oylik badal (demo reja)",
            taxminiy_narx_som=monthly,
            narx_eslatma=note,
            ariza_xulosasi=f"Hayot sug'urtasi | Yoshi: {age} | {years} yil | Oylik badal: {format_som_py(monthly)}",
            qatorlar=qatorlar,
            takliflar=offers,
        )

    # Tibbiy sug'urta (DMS)
    people = max(1, min(200, kishilar_soni))
    t_map = {
        "shaxsiy": ("Shaxsiy", 1.0),
        "oilaviy": ("Oilaviy", 0.9),
        "korporativ": ("Korporativ", 0.85),
    }
    t_label, t_mult = t_map.get(dms_turi, t_map["shaxsiy"])
    tier_map = {
        "standart": ("Standart", 2_200_000, 30_000_000),
        "premium": ("Premium", 5_500_000, 80_000_000),
    }
    tier_label, per_person, cov_person = tier_map.get(dms_daraja, tier_map["standart"])
    est_price = max(500_000, round((per_person * t_mult * people * dur_mult) / 10_000) * 10_000)
    cov_text = f"{format_som_py(cov_person)} / kishi"

    qatorlar = [
        UniversalRow(label="Shakl", value=t_label),
        UniversalRow(label="Paket darajasi", value=tier_label),
        UniversalRow(label="Kishilar soni", value=f"{people} kishi"),
        UniversalRow(label="Muddat", value=f"{dur_oy} oy"),
        UniversalRow(label="Yillik limit", value=cov_text),
    ]
    note = "Demo hisob-kitob: yakuniy DMS narxi klinikalar ro'yxati, stomatologiya va dori-darmon opsiyalariga qarab belgilanadi."
    msg = f"{t_label} ({tier_label}) tibbiy sug'urta dasturi {people} kishi uchun taxminan {format_som_py(est_price)} chiqdi."
    offers = build_demo_offers(
        est_price,
        cov_text,
        ["Shifokor ko'rigi va analizlar (demo)", "Keng xususiy klinikalar tarmog'i (demo)", "24/7 tibbiy koordinator xizmati (demo)"],
    )
    return UniversalQuoteResponse(
        success=True,
        insurance_type=insurance_type,
        sugurta_nomi=sugurta_nomi,
        malika_xabari=msg,
        hujjat_xulosasi=None,
        narx_label=f"Taxminiy DMS narxi ({dur_oy} oy, demo)",
        taxminiy_narx_som=est_price,
        narx_eslatma=note,
        ariza_xulosasi=f"DMS {t_label} ({tier_label}) | {people} kishi | {dur_oy} oy",
        qatorlar=qatorlar,
        takliflar=offers,
    )


# ==========================================================
# BOBUR (AVTO + KO'P TARMOQLI ZARAR VA ARIZA) SXEMALARI
# ==========================================================
class DamagedPart(BaseModel):
    qism_nomi: str = Field(description="Shikastlangan qism nomi, masalan: Old bamper")
    shikast_turi: str = Field(description="Shikast turi, masalan: Qirilgan, bukilgan, singan")
    tavsiya_ish: Literal["polirovka", "tamirlash_va_kraska", "almashtirish", "tekshirish"] = Field(
        default="tamirlash_va_kraska"
    )
    taxminiy_narx_min_som: int = Field(description="Minimal taxminiy narx (so'mda, butun son)")
    taxminiy_narx_max_som: int = Field(description="Maksimal taxminiy narx (so'mda, butun son)")


class DamageEstimateData(BaseModel):
    avtomobil_rasmimi: bool = Field(
        description="Rasm haqiqatan ham avtomobil yoki uning shikastlangan qismimi?"
    )
    aniqlangan_avto: Optional[str] = Field(
        default=None, description="Rasmdan ko'ringan mashina markasi/modeli (aniq bo'lmasa null)"
    )
    umumiy_shikast_darajasi: Literal["yengil", "orta", "ogir", "yoq"] = Field(default="yoq")
    yurgizish_xavfsizmi: Optional[bool] = Field(
        default=None, description="Mashinani harakatlantirish xavfsiz ko'rinadimi?"
    )
    rasm_tekshiruvi: str = Field(
        description="Rasm sifati va vizual tekshiruv haqida qisqa izoh"
    )
    shikastlangan_qismlar: list[DamagedPart] = Field(default_factory=list)
    tayyor_ariza_matni: str = Field(
        description="Sug'urta kompaniyasiga yuborish uchun o'zbek tilidagi tayyor ariza matni"
    )
    bobur_xabari: str = Field(
        description="Mijozga o'zbek tilida samimiy va aniq 1-2 jumlalik xulosa"
    )


class BoburEstimateResponse(BaseModel):
    success: bool
    tahlil: DamageEstimateData
    jami_min_som: int = 0
    jami_max_som: int = 0
    smeta_eslatma: str = ""


class UniversalClaimItem(BaseModel):
    element_nomi: str = Field(description="Zarar ko'rgan element yoki xarajat bandi")
    zarar_turi: str = Field(description="Zarar yoki holat tavsifi")
    tavsiya_ish: Literal["tozalash_quritish", "tamirlash", "almashtirish", "kompensatsiya", "tekshirish"] = Field(
        default="tekshirish"
    )
    taxminiy_narx_min_som: int = Field(default=0, description="Minimal taxminiy summa (so'mda)")
    taxminiy_narx_max_som: int = Field(default=0, description="Maksimal taxminiy summa (so'mda)")


class UniversalClaimData(BaseModel):
    rasm_tegishlimi: bool = Field(
        default=True, description="Rasm yuklangan bo'lsa, u hodisaga aloqadormi?"
    )
    umumiy_holat: Literal["yengil", "orta", "ogir", "hujjat_asosida", "noaniq"] = Field(
        default="hujjat_asosida"
    )
    rasm_tekshiruvi: str = Field(
        description="Rasm sifati yoki matn asosidagi tekshiruv izohi"
    )
    aniqlangan_summa_som: Optional[int] = Field(
        default=None, description="Chek/izohda aniq ko'rsatilgan summa so'mda (bo'lmasa null)"
    )
    xavfsizlik_maslahati: str = Field(
        default="", description="Zarur bo'lsa xavfsizlik yoki tezkor harakat eslatmasi"
    )
    zarar_royxati: list[UniversalClaimItem] = Field(default_factory=list)
    kerakli_hujjatlar: list[str] = Field(default_factory=list)
    tayyor_ariza_matni: str = Field(
        description="Sug'urta kompaniyasiga yuborishga tayyor rasmiy-sodda ariza matni"
    )
    bobur_xabari: str = Field(
        description="Mijozga o'zbek tilida samimiy va aniq 1-2 jumlalik xulosa"
    )


class BoburUniversalResponse(BaseModel):
    success: bool
    claim_type: str
    sugurta_nomi: str
    tahlil: UniversalClaimData
    jami_min_som: int = 0
    jami_max_som: int = 0
    smeta_eslatma: str = ""


async def generate_content_with_fallback(
    client: genai.Client,
    contents: list,
    system_instruction: str,
    response_schema,
    temperature: float = 0.1,
) -> str:
    """
    GEMINI_MODEL ni chaqiradi; 404 bo'lsa standart modelni sinaydi,
    boshqa xatolarda (masalan, 401/403 API kalit xatosi) darhol aniq sababini qaytaradi.
    """
    primary_model = get_gemini_model()
    models_to_try = [primary_model, DEFAULT_GEMINI_MODEL]

    unique_models = []
    for m in models_to_try:
        if m and m not in unique_models:
            unique_models.append(m)

    last_exc = None
    for m in unique_models:
        for attempt in range(2):
            try:
                response = await asyncio.to_thread(
                    client.models.generate_content,
                    model=m,
                    contents=contents,
                    config=types.GenerateContentConfig(
                        system_instruction=system_instruction,
                        response_mime_type="application/json",
                        response_schema=response_schema,
                        temperature=temperature,
                    ),
                )
                if response and response.text:
                    return response.text
                raise HTTPException(
                    status_code=502,
                    detail=f"AI ({m}) dan bo'sh javob qaytdi. Iltimos qayta urinib ko'ring.",
                )
            except HTTPException:
                raise
            except genai_errors.APIError as exc:
                last_exc = exc
                code = getattr(exc, "code", None)
                if code in (503, 429) and attempt == 0:
                    await asyncio.sleep(1.5)
                    continue
                if code == 404:
                    break
                raise HTTPException(
                    status_code=502,
                    detail=f"AI xatosi ({m}, kod {code}): {str(exc)}",
                )
            except Exception as exc:
                raise HTTPException(
                    status_code=500,
                    detail=f"Tahlil qilishda kutilmagan xatolik ({m}): {str(exc)}",
                )

    tried = ", ".join(unique_models)
    raise HTTPException(
        status_code=502,
        detail=(
            f"Sinab ko'rilgan Gemini modeli ({tried}) topilmadi (404). "
            f"Render Environment -> GEMINI_MODEL ni tekshiring. Oxirgi xato: {str(last_exc)}"
        ),
    )


# ==========================================================
# ENDPOINTLAR
# ==========================================================
@app.get("/health")
def health_check():
    return {"status": "ok"}


@app.post("/api/soyabon/chat", response_model=SoyabonChatResponseData, tags=["SoyabonAI Chat"])
async def soyabon_inline_chat(payload: SoyabonChatRequest):
    user_message = (payload.message or "").strip()
    if not user_message:
        raise HTTPException(status_code=400, detail="Savol matni bo'sh bo'lmasligi kerak.")

    agent = payload.agent
    is_malika = agent == "malika"
    system_instruction = MALIKA_CHAT_SYSTEM_INSTRUCTION if is_malika else BOBUR_CHAT_SYSTEM_INSTRUCTION
    valid_tabs = MALIKA_VALID_TABS if is_malika else BOBUR_VALID_TABS
    agent_label = "Malika" if is_malika else "Bobur"

    history_lines = []
    for item in payload.history[-10:]:
        speaker = "Mijoz" if item.role == "user" else agent_label
        text = (item.text or "").strip()
        if text:
            history_lines.append(f"{speaker}: {text}")

    prompt_parts = []
    if history_lines:
        prompt_parts.append("Oldingi suhbat:\n" + "\n".join(history_lines))
    prompt_parts.append(f"Mijozning yangi savoli: {user_message}")
    prompt_parts.append(
        "Shu savolga o'z sohang bo'yicha aniq va foydali javob ber. "
        "Zarur bo'lsa eng mos 1-2 ta amaliy tugmani `suggested_actions` ga qo'sh."
    )

    client = get_gemini_client()
    response_text = await generate_content_with_fallback(
        client=client,
        contents=["\n\n".join(prompt_parts)],
        system_instruction=system_instruction,
        response_schema=SoyabonChatResponseData,
        temperature=0.35,
    )
    data = SoyabonChatResponseData.model_validate_json(response_text)

    clean_actions: list[SoyabonChatAction] = []
    for act in data.suggested_actions[:2]:
        label = (act.label or "").strip()[:45]
        if not label or act.kind == "none":
            continue
        if act.kind == "open_modal":
            tab = (act.target_tab or "").strip().lower()
            if tab not in valid_tabs:
                continue
            clean_actions.append(
                SoyabonChatAction(label=label, kind="open_modal", target_tab=tab, lead_note=None)
            )
        elif act.kind == "fill_lead":
            note = (act.lead_note or f"{agent_label} AI chat: {user_message}").strip()[:900]
            clean_actions.append(
                SoyabonChatAction(label=label, kind="fill_lead", target_tab=None, lead_note=note)
            )

    return SoyabonChatResponseData(
        reply=(data.reply or "").strip(),
        suggested_actions=clean_actions,
    )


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

    client = get_gemini_client()
    prompt = (
        "Ushbu texpasport rasmini diqqat bilan o'qi va barcha ko'ringan ma'lumotlarni "
        "JSON sxema bo'yicha chiqarib ber."
    )
    contents = [
        types.Part.from_bytes(data=image_bytes, mime_type=mime_type),
        prompt,
    ]

    response_text = await generate_content_with_fallback(
        client=client,
        contents=contents,
        system_instruction=MALIKA_SYSTEM_INSTRUCTION,
        response_schema=TexpasportData,
        temperature=0.1,
    )
    texpasport = TexpasportData.model_validate_json(response_text)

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


@app.post("/api/malika/universal-quote", response_model=UniversalQuoteResponse, tags=["Malika AI-Maslahatchi"])
async def malika_universal_quote(
    insurance_type: str = Form(..., description="kasko, mol_mulk, sayohat, baxtsiz_hodisa, hayot, tibbiy"),
    muddat_oy: int = Form(12),
    avto_narxi_mln: float = Form(160.0),
    avto_yili: int = Form(2022),
    kasko_paketi: str = Form("full"),
    mulk_turi: str = Form("kvartira"),
    maydon_m2: float = Form(65.0),
    hudud_qolda: Optional[str] = Form(None),
    mulk_paketi: str = Form("standart"),
    yonalish: str = Form("turkiya_osiyo"),
    sayohat_kunlari: int = Form(10),
    kishilar_soni: int = Form(1),
    sayohat_paketi: str = Form("30k"),
    bh_toifa: str = Form("oddiy"),
    yosh: int = Form(28),
    hayot_muddat_yil: int = Form(10),
    oylik_badal_som: int = Form(500_000),
    dms_turi: str = Form("shaxsiy"),
    dms_daraja: str = Form("standart"),
    file: Optional[UploadFile] = File(None),
):
    kind = (insurance_type or "").strip().lower()
    if kind not in ("kasko", "mol_mulk", "sayohat", "baxtsiz_hodisa", "hayot", "tibbiy"):
        raise HTTPException(
            status_code=400,
            detail="Noto'g'ri sug'urta turi. OSAGO uchun /api/malika/osago-quote dan foydalaning.",
        )

    doc_scan: Optional[DocScanData] = None
    if file and file.filename and kind in ("kasko", "mol_mulk", "sayohat"):
        mime_type = (file.content_type or "").lower()
        if mime_type == "image/jpg":
            mime_type = "image/jpeg"
        if mime_type not in ALLOWED_MIME_TYPES:
            raise HTTPException(
                status_code=400,
                detail="Faqat JPG, PNG yoki WEBP formatidagi rasmni yuklang.",
            )
        image_bytes = await file.read()
        if image_bytes:
            if len(image_bytes) > MAX_IMAGE_SIZE_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail="Rasm hajmi 5 MB dan oshmasligi kerak.",
                )
            client = get_gemini_client()
            prompt = (
                f"Sug'urta turi: {INSURANCE_LABELS[kind]} ({kind}). "
                "Ushbu rasm/hujjatdan ko'rinadigan kerakli tafsilotlarni JSON sxemada qaytar."
            )
            contents = [
                types.Part.from_bytes(data=image_bytes, mime_type=mime_type),
                prompt,
            ]
            response_text = await generate_content_with_fallback(
                client=client,
                contents=contents,
                system_instruction=MALIKA_DOC_SYSTEM_INSTRUCTION,
                response_schema=DocScanData,
                temperature=0.1,
            )
            doc_scan = DocScanData.model_validate_json(response_text)

    return calculate_universal_quote(
        insurance_type=kind,
        muddat_oy=muddat_oy,
        avto_narxi_mln=avto_narxi_mln,
        avto_yili=avto_yili,
        kasko_paketi=kasko_paketi,
        mulk_turi=mulk_turi,
        maydon_m2=maydon_m2,
        hudud_qolda=hudud_qolda,
        mulk_paketi=mulk_paketi,
        yonalish=yonalish,
        sayohat_kunlari=sayohat_kunlari,
        kishilar_soni=kishilar_soni,
        sayohat_paketi=sayohat_paketi,
        bh_toifa=bh_toifa,
        yosh=yosh,
        hayot_muddat_yil=hayot_muddat_yil,
        oylik_badal_som=oylik_badal_som,
        dms_turi=dms_turi,
        dms_daraja=dms_daraja,
        doc_scan=doc_scan,
    )


@app.post("/api/bobur/damage-estimate", response_model=BoburEstimateResponse, tags=["Bobur AI-Baholovchi"])
async def bobur_damage_estimate(
    file: UploadFile = File(..., description="Shikastlangan mashina rasmi (JPG, PNG yoki WEBP)"),
    avto_model: Optional[str] = Form(None, description="Ixtiyoriy: mashina rusumi va yili"),
    hodisa_izohi: Optional[str] = Form(None, description="Ixtiyoriy: hodisa haqida qisqa izoh"),
):
    mime_type = (file.content_type or "").lower()
    if mime_type == "image/jpg":
        mime_type = "image/jpeg"
    if mime_type not in ALLOWED_MIME_TYPES:
        raise HTTPException(
            status_code=400,
            detail="Faqat JPG, PNG yoki WEBP formatidagi rasmni yuklang.",
        )

    image_bytes = await file.read()
    if not image_bytes:
        raise HTTPException(status_code=400, detail="Yuklangan fayl bo'sh.")
    if len(image_bytes) > MAX_IMAGE_SIZE_BYTES:
        raise HTTPException(
            status_code=413,
            detail="Rasm hajmi 5 MB dan oshmasligi kerak. Kichikroq rasm yuklang.",
        )

    client = get_gemini_client()
    extra_lines = []
    if avto_model and avto_model.strip():
        extra_lines.append(f"Mijoz kiritgan mashina: {avto_model.strip()}")
    if hodisa_izohi and hodisa_izohi.strip():
        extra_lines.append(f"Hodisa haqida izoh: {hodisa_izohi.strip()}")

    prompt = (
        "Ushbu avtomobil rasmidagi ko'rinadigan shikastlarni tahlil qil, har bir zarar ko'rgan "
        "qism uchun tavsiya etiladigan ish va so'mdagi taxminiy ta'mirlash oralig'ini chiqar, "
        "hamda sug'urta kompaniyasiga tayyor ariza matnini tuz."
    )
    if extra_lines:
        prompt += "\n" + "\n".join(extra_lines)

    contents = [
        types.Part.from_bytes(data=image_bytes, mime_type=mime_type),
        prompt,
    ]

    response_text = await generate_content_with_fallback(
        client=client,
        contents=contents,
        system_instruction=BOBUR_SYSTEM_INSTRUCTION,
        response_schema=DamageEstimateData,
        temperature=0.2,
    )
    tahlil = DamageEstimateData.model_validate_json(response_text)

    if not tahlil.avtomobil_rasmimi:
        return BoburEstimateResponse(
            success=False,
            tahlil=tahlil,
            jami_min_som=0,
            jami_max_som=0,
            smeta_eslatma="",
        )

    jami_min = 0
    jami_max = 0
    for part in tahlil.shikastlangan_qismlar:
        p_min = max(0, int(part.taxminiy_narx_min_som))
        p_max = max(p_min, int(part.taxminiy_narx_max_som))
        part.taxminiy_narx_min_som = p_min
        part.taxminiy_narx_max_som = p_max
        jami_min += p_min
        jami_max += p_max

    eslatma = (
        "Bu AI tomonidan rasm asosida tuzilgan dastlabki (demo) smeta. "
        "Yakuniy ta'mirlash narxi va sug'urta to'lovi usta hamda ekspert ko'rigidan keyin tasdiqlanadi."
    )

    return BoburEstimateResponse(
        success=True,
        tahlil=tahlil,
        jami_min_som=jami_min,
        jami_max_som=jami_max,
        smeta_eslatma=eslatma,
    )


@app.post("/api/bobur/universal-claim", response_model=BoburUniversalResponse, tags=["Bobur AI-Baholovchi"])
async def bobur_universal_claim(
    claim_type: str = Form(..., description="mol_mulk, sayohat, baxtsiz_hodisa, hayot, tibbiy"),
    hodisa_turi: Optional[str] = Form(None),
    obekt_yoki_joy: Optional[str] = Form(None),
    hodisa_sanasi: Optional[str] = Form(None),
    taxminiy_summa: Optional[str] = Form(None),
    hodisa_izohi: Optional[str] = Form(None),
    file: Optional[UploadFile] = File(None),
):
    kind = (claim_type or "").strip().lower()
    if kind not in ("mol_mulk", "sayohat", "baxtsiz_hodisa", "hayot", "tibbiy"):
        raise HTTPException(
            status_code=400,
            detail="Noto'g'ri hodisa turi. Avto uchun /api/bobur/damage-estimate dan foydalaning.",
        )

    has_image = bool(file and file.filename and kind in ("mol_mulk", "sayohat", "tibbiy"))
    image_bytes = b""
    mime_type = ""

    if has_image and file:
        mime_type = (file.content_type or "").lower()
        if mime_type == "image/jpg":
            mime_type = "image/jpeg"
        if mime_type not in ALLOWED_MIME_TYPES:
            raise HTTPException(
                status_code=400,
                detail="Faqat JPG, PNG yoki WEBP formatidagi rasmni yuklang.",
            )
        image_bytes = await file.read()
        if len(image_bytes) > MAX_IMAGE_SIZE_BYTES:
            raise HTTPException(
                status_code=413,
                detail="Rasm hajmi 5 MB dan oshmasligi kerak. Kichikroq rasm yuklang.",
            )
        if not image_bytes:
            has_image = False

    if not has_image and not any(
        val and val.strip() for val in (hodisa_izohi, obekt_yoki_joy, taxminiy_summa)
    ):
        raise HTTPException(
            status_code=400,
            detail="Iltimos, hodisa tafsilotini yozing yoki tegishli rasm yuklang.",
        )

    sugurta_nomi = INSURANCE_LABELS[kind]
    lines = [
        f"Sug'urta turi: {sugurta_nomi} ({kind})",
        f"Rasm yuklanganmi: {'ha' if has_image else 'yoq'}",
    ]
    if hodisa_turi and hodisa_turi.strip():
        lines.append(f"Hodisa/murojaat turi: {hodisa_turi.strip()}")
    if obekt_yoki_joy and obekt_yoki_joy.strip():
        lines.append(f"Obyekt / joy / klinika: {obekt_yoki_joy.strip()}")
    if hodisa_sanasi and hodisa_sanasi.strip():
        lines.append(f"Hodisa sanasi: {hodisa_sanasi.strip()}")
    if taxminiy_summa and taxminiy_summa.strip():
        lines.append(f"Mijoz kiritgan summa: {taxminiy_summa.strip()}")
    if hodisa_izohi and hodisa_izohi.strip():
        lines.append(f"Mijoz izohi: {hodisa_izohi.strip()}")

    prompt = (
        "Quyidagi murojaat asosida JSON sxema bo'yicha dastlabki baholash, "
        "kerakli hujjatlar ro'yxati va sug'urta kompaniyasiga tayyor rasmiy ariza matnini tuz.\n"
        + "\n".join(lines)
    )

    contents: list = [prompt]
    if has_image:
        contents = [
            types.Part.from_bytes(data=image_bytes, mime_type=mime_type),
            prompt,
        ]

    client = get_gemini_client()
    response_text = await generate_content_with_fallback(
        client=client,
        contents=contents,
        system_instruction=BOBUR_UNIVERSAL_SYSTEM_INSTRUCTION,
        response_schema=UniversalClaimData,
        temperature=0.2,
    )
    tahlil = UniversalClaimData.model_validate_json(response_text)

    if not tahlil.rasm_tegishlimi:
        return BoburUniversalResponse(
            success=False,
            claim_type=kind,
            sugurta_nomi=sugurta_nomi,
            tahlil=tahlil,
            jami_min_som=0,
            jami_max_som=0,
            smeta_eslatma="",
        )

    jami_min = 0
    jami_max = 0
    for item in tahlil.zarar_royxati:
        i_min = max(0, int(item.taxminiy_narx_min_som))
        i_max = max(i_min, int(item.taxminiy_narx_max_som))
        item.taxminiy_narx_min_som = i_min
        item.taxminiy_narx_max_som = i_max
        jami_min += i_min
        jami_max += i_max

    eslatma = (
        "Bu AI tomonidan tayyorlangan dastlabki (demo) tahlil va ariza qoralamasi. "
        "Yakuniy qaror hamda to'lov miqdori sug'urta kompaniyasi va ekspert tekshiruvidan keyin tasdiqlanadi."
    )

    return BoburUniversalResponse(
        success=True,
        claim_type=kind,
        sugurta_nomi=sugurta_nomi,
        tahlil=tahlil,
        jami_min_som=jami_min,
        jami_max_som=jami_max,
        smeta_eslatma=eslatma,
    )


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

    if project_slug.strip().lower() == "soyabon-ai":
        if "</body>" in html_code.lower():
            html_code = re.sub(
                r"</body>",
                lambda _: SOYABON_WIDGETS_HTML + "\n</body>",
                html_code,
                count=1,
                flags=re.IGNORECASE,
            )
        else:
            html_code += "\n" + SOYABON_WIDGETS_HTML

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
