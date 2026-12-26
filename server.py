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

# SoyabonAI sahifasiga avtomatik ulanadigan Malika va Bobur oynalari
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
    max-width: 580px;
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
    margin-bottom: 16px;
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
  .sm-dropzone, .sb-dropzone {
    display: block;
    border: 2px dashed #cbd5e1;
    border-radius: 14px;
    padding: 18px 14px;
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
    max-height: 190px;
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
  .sm-field select, .sb-field input, .sb-field textarea {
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
  .sm-warn {
    padding: 9px 12px;
    border-radius: 10px;
    background: #fffbeb;
    border: 1px solid #fde68a;
    color: #92400e;
    font-size: 12.5px;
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
    font-size: 25px;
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
    min-height: 115px;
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
  }
</style>

<div id="soyabon-fab-wrap">
  <button id="sb-fab" type="button" aria-label="Bobur AI zarar baholash">
    <span id="sb-fab-badge">B</span>
    <span>Bobur AI — Zarar baholash</span>
  </button>
  <button id="sm-fab" type="button" aria-label="Malika AI texpasport yuklash">
    <span id="sm-fab-badge">M</span>
    <span>Malika AI — Texpasport</span>
  </button>
</div>

<!-- MALIKA MODAL -->
<div id="sm-overlay" role="dialog" aria-modal="true" aria-labelledby="sm-modal-title">
  <div id="sm-modal">
    <div class="sm-header">
      <div class="sm-title-wrap">
        <div class="sm-avatar">M</div>
        <div>
          <h3 class="sm-title" id="sm-modal-title">Malika — AI-Maslahatchi</h3>
          <p class="sm-subtitle">Texpasport rasmini yuklang, 2026-yilgi OSAGO narxini hisoblayman</p>
        </div>
      </div>
      <button id="sm-close-btn" class="sm-close" type="button" aria-label="Yopish">&times;</button>
    </div>

    <label class="sm-dropzone" for="sm-file">
      <input id="sm-file" type="file" accept="image/jpeg,image/png,image/webp">
      <p class="sm-drop-title">Texpasport rasmini tanlang yoki kameradan oling</p>
      <p class="sm-drop-sub">JPG, PNG yoki WEBP (eng ko‘pi 5 MB)</p>
      <img id="sm-preview" alt="Texpasport ko‘rinishi">
      <p id="sm-file-name"></p>
    </label>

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

    <button id="sm-submit" type="button">Malika bilan hisoblash</button>
    <div id="sm-error"></div>
    <div id="sm-result"></div>
  </div>
</div>

<!-- BOBUR MODAL -->
<div id="sb-overlay" role="dialog" aria-modal="true" aria-labelledby="sb-modal-title">
  <div id="sb-modal">
    <div class="sb-header">
      <div class="sb-title-wrap">
        <div class="sb-avatar">B</div>
        <div>
          <h3 class="sb-title" id="sb-modal-title">Bobur — AI-Baholovchi</h3>
          <p class="sb-subtitle">Shikastlangan mashina rasmini yuklang — smeta va tayyor ariza chiqaraman</p>
        </div>
      </div>
      <button id="sb-close-btn" class="sb-close" type="button" aria-label="Yopish">&times;</button>
    </div>

    <label class="sb-dropzone" for="sb-file">
      <input id="sb-file" type="file" accept="image/jpeg,image/png,image/webp">
      <p class="sb-drop-title">Shikastlangan joy rasmini tanlang yoki kameradan oling</p>
      <p class="sb-drop-sub">JPG, PNG yoki WEBP (eng ko‘pi 5 MB, yorug‘ va yaqin rasm)</p>
      <img id="sb-preview" alt="Avtomobil shikasti ko‘rinishi">
      <p id="sb-file-name"></p>
    </label>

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
  var fileInput = document.getElementById("sm-file");
  var previewImg = document.getElementById("sm-preview");
  var fileNameEl = document.getElementById("sm-file-name");
  var muddatEl = document.getElementById("sm-muddat");
  var driversEl = document.getElementById("sm-drivers");
  var hududEl = document.getElementById("sm-hudud");
  var submitBtn = document.getElementById("sm-submit");
  var errorEl = document.getElementById("sm-error");
  var resultEl = document.getElementById("sm-result");
  var toastEl = document.getElementById("sm-toast");
  var lastResponse = null;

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

  function fillLeadForm(offer) {
    var tp = (lastResponse && lastResponse.texpasport) || {};
    var summary =
      "OSAGO 2026 | " + offer.kompaniya +
      " | Narx: " + formatSom(offer.narx_som) +
      (tp.davlat_raqami ? " | Raqam: " + tp.davlat_raqami : "") +
      (tp.marka_model ? " | Avto: " + tp.marka_model : "") +
      (tp.texpasport_seriya_raqam ? " | Texpasport: " + tp.texpasport_seriya_raqam : "");

    var noteField = document.querySelector(
      "textarea:not(#sb-note):not(#sb-claim-text), input[name*='note' i], input[placeholder*='izoh' i], input[placeholder*='texpasport' i]"
    );
    var nameField = document.querySelector(
      "input[name*='name' i], input[placeholder*='ism' i]"
    );

    closeModal();
    if (noteField) {
      noteField.value = summary;
      if (nameField && !nameField.value && tp.egasi_fish) {
        nameField.value = tp.egasi_fish;
      }
      noteField.scrollIntoView({ behavior: "smooth", block: "center" });
      showToast(offer.kompaniya + " tanlandi — ariza formasiga kiritildi!");
    } else {
      showToast(offer.kompaniya + " tanlandi (" + formatSom(offer.narx_som) + ")");
    }
  }

  function renderResult(data) {
    lastResponse = data;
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
          fillLeadForm(osago.takliflar[idx]);
        }
      });
    });
  }

  submitBtn.addEventListener("click", async function () {
    clearError();
    resultEl.style.display = "none";
    resultEl.innerHTML = "";

    var file = fileInput.files && fileInput.files[0];
    if (!file) {
      showError("Avval texpasport rasmini tanlang.");
      return;
    }

    var formData = new FormData();
    formData.append("file", file);
    formData.append("muddat_oy", muddatEl.value);
    formData.append("cheklanmagan_haydovchilar", driversEl.value);
    if (hududEl.value) {
      formData.append("hudud_qolda", hududEl.value);
    }

    submitBtn.disabled = true;
    submitBtn.textContent = "Malika texpasportni o‘qimoqda...";

    try {
      var res = await fetch("/api/malika/osago-quote", {
        method: "POST",
        body: formData
      });
      var contentType = res.headers.get("content-type") || "";
      var data = contentType.indexOf("application/json") !== -1
        ? await res.json()
        : { detail: "Server kutilmagan javob qaytardi (" + res.status + ")." };

      if (!res.ok) {
        var errMsg = typeof data.detail === "string"
          ? data.detail
          : "Xatolik yuz berdi (" + res.status + ").";
        showError(errMsg);
        return;
      }

      renderResult(data);
    } catch (err) {
      showError("Server bilan aloqa uzildi. Internetni tekshirib qayta urinib ko‘ring.");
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
  var fileInput = document.getElementById("sb-file");
  var previewImg = document.getElementById("sb-preview");
  var fileNameEl = document.getElementById("sb-file-name");
  var modelEl = document.getElementById("sb-model");
  var noteEl = document.getElementById("sb-note");
  var submitBtn = document.getElementById("sb-submit");
  var errorEl = document.getElementById("sb-error");
  var resultEl = document.getElementById("sb-result");
  var toastEl = document.getElementById("sb-toast");

  var SEVERITY_LABELS = {
    yengil: "Yengil shikast",
    orta: "O'rta shikast",
    ogir: "Og'ir shikast",
    yoq: "Shikast aniqlanmadi"
  };

  var ACTION_LABELS = {
    polirovka: "Polirovka",
    tamirlash_va_kraska: "Ta'mirlash va bo'yash",
    almashtirish: "Almashtirish",
    tekshirish: "Usta ko'rigi"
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

  function showToast(msg) {
    toastEl.textContent = msg;
    toastEl.style.display = "block";
    clearTimeout(toastEl._timer);
    toastEl._timer = setTimeout(function () {
      toastEl.style.display = "none";
    }, 3500);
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

  function fillLeadFormWithClaim(data) {
    var t = data.tahlil || {};
    var parts = t.shikastlangan_qismlar || [];
    var partNames = [];
    for (var i = 0; i < parts.length; i++) {
      if (parts[i].qism_nomi) partNames.push(parts[i].qism_nomi);
    }
    var summary =
      "ZARAR ARIZASI (Bobur AI)" +
      (t.aniqlangan_avto ? " | Avto: " + t.aniqlangan_avto : "") +
      " | Daraja: " + (SEVERITY_LABELS[t.umumiy_shikast_darajasi] || t.umumiy_shikast_darajasi) +
      (partNames.length ? " | Qismlar: " + partNames.join(", ") : "") +
      (data.jami_max_som > 0 ? " | Taxminiy smeta: " + formatRange(data.jami_min_som, data.jami_max_som) : "");

    var noteField = document.querySelector(
      "textarea:not(#sb-note):not(#sb-claim-text), input[name*='note' i], input[placeholder*='izoh' i], input[placeholder*='texpasport' i]"
    );

    closeModal();
    if (noteField) {
      noteField.value = summary;
      noteField.scrollIntoView({ behavior: "smooth", block: "center" });
      showToast("Bobur xulosasi ariza formasiga kiritildi!");
    } else {
      showToast("Xulosa tayyor — ariza matnini nusxalab oling.");
    }
  }

  function renderResult(data) {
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

      if (parts.length > 0) {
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
        fillLeadFormWithClaim(data);
      });
    }
  }

  submitBtn.addEventListener("click", async function () {
    clearError();
    resultEl.style.display = "none";
    resultEl.innerHTML = "";

    var file = fileInput.files && fileInput.files[0];
    if (!file) {
      showError("Avval shikastlangan mashina rasmini tanlang.");
      return;
    }

    var formData = new FormData();
    formData.append("file", file);
    if (modelEl.value.trim()) {
      formData.append("avto_model", modelEl.value.trim());
    }
    if (noteEl.value.trim()) {
      formData.append("hodisa_izohi", noteEl.value.trim());
    }

    submitBtn.disabled = true;
    submitBtn.textContent = "Bobur zararni tahlil qilmoqda...";

    try {
      var res = await fetch("/api/bobur/damage-estimate", {
        method: "POST",
        body: formData
      });
      var contentType = res.headers.get("content-type") || "";
      var data = contentType.indexOf("application/json") !== -1
        ? await res.json()
        : { detail: "Server kutilmagan javob qaytardi (" + res.status + ")." };

      if (!res.ok) {
        var errMsg = typeof data.detail === "string"
          ? data.detail
          : "Xatolik yuz berdi (" + res.status + ").";
        showError(errMsg);
        return;
      }

      renderResult(data);
    } catch (err) {
      showError("Server bilan aloqa uzildi. Internetni tekshirib qayta urinib ko‘ring.");
    } finally {
      submitBtn.disabled = false;
      submitBtn.textContent = "Bobur bilan baholash";
    }
  });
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
    return os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash"


def get_gemini_client() -> genai.Client:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise HTTPException(
            status_code=500,
            detail="Serverda GEMINI_API_KEY sozlanmagan. Render Environment bo'limiga qo'shing.",
        )
    return genai.Client(api_key=api_key)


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
# BOBUR (AI-BAHOLOVCHI) SXEMALARI VA FUNKSIYALARI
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


async def analyze_damage_with_gemini(
    image_bytes: bytes,
    mime_type: str,
    avto_model: Optional[str],
    hodisa_izohi: Optional[str],
) -> DamageEstimateData:
    client = get_gemini_client()
    model_name = get_gemini_model()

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
                    system_instruction=BOBUR_SYSTEM_INSTRUCTION,
                    response_mime_type="application/json",
                    response_schema=DamageEstimateData,
                    temperature=0.2,
                ),
            )
            if not response.text:
                raise HTTPException(
                    status_code=502,
                    detail="Bobur (AI) rasmdan bo'sh javob qaytardi. Yorug'roq rasm yuklang.",
                )
            return DamageEstimateData.model_validate_json(response.text)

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
                detail=f"Zararni tahlil qilishda kutilmagan xatolik: {str(exc)}",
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

    tahlil = await analyze_damage_with_gemini(image_bytes, mime_type, avto_model, hodisa_izohi)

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
