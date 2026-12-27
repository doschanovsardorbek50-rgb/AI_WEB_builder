"""
soyabon_mvp.py — Soyabon AI (MVP / Demo)
3-5 daqiqalik to'liq raqamli sug'urta sikli:
  Malika AI: 13 turdagi sug'urta -> aniq tarif -> sandbox checkout -> ACTIVE + QR PDF polis
  Bobur AI:  polis tekshirish -> rasm/hujjat AI tahlili -> antifraud -> tezkor payout + QR PDF chek

Mavjud server.py ga ulash (3 qator):
  from soyabon_mvp import register_soyabon_mvp, SOYABON_WIDGETS_HTML
  register_soyabon_mvp(app, gemini_client=client, model_name=MODEL_NAME)

Alohida ishga tushirish:
  uvicorn soyabon_mvp:app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import hashlib
import html
import io
import os
import re
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, Field
from reportlab.graphics import renderPDF
from reportlab.graphics.barcode import qr
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

try:
    from google import genai
    from google.genai import types
except ImportError:  # pragma: no cover
    genai = None
    types = None

UZ_TZ = timezone(timedelta(hours=5))
DB_PATH = Path(os.getenv("SOYABON_DB_PATH", "soyabon_mvp.db"))
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "").rstrip("/")
DEFAULT_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
FALLBACK_MODEL = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-2.0-flash")
MAX_UPLOAD_BYTES = 8 * 1024 * 1024
ALLOWED_MIME = {"image/jpeg", "image/png", "image/webp", "application/pdf"}

# ---------------------------------------------------------------------------
# 1. BARCHA 13 SUG'URTA TURLARI KATALOGI (MVP / DEMO TARIF MODELLARI)
#    Izoh: rasmiy qonuniy tariflar emas; ishlab chiqarishda hamkor API/jadval
#    bilan almashtiriladi.
# ---------------------------------------------------------------------------

INSURANCE_CATALOG: dict[str, dict[str, Any]] = {
    "osago": {
        "name": "OSAGO (Majburiy avtojavobgarlik)",
        "short": "YTH da uchinchi shaxslarga yetkazilgan zarar qoplamasi",
        "base_rate": 0.0042,
        "min_premium": 56_000,
        "min_coverage": 40_000_000,
        "max_coverage": 160_000_000,
        "default_coverage": 40_000_000,
        "auto_payout_limit": 5_000_000,
        "risks": "Uchinchi shaxs avtomobili, mulki va sog'lig'iga YTH zarari",
        "evidence": "YTH joyidan surat, texpassport va haydovchilik guvohnomasi / bayonnoma",
    },
    "kasko": {
        "name": "KASKO (Ixtiyoriy avto sug'urta)",
        "short": "O'z avtomobilingizni to'liq himoya qilish",
        "base_rate": 0.028,
        "min_premium": 450_000,
        "min_coverage": 50_000_000,
        "max_coverage": 1_500_000_000,
        "default_coverage": 200_000_000,
        "auto_payout_limit": 8_000_000,
        "risks": "YTH, o'g'irlik, yong'in, tabiiy ofat, shisha va kuzov shikastlanishi",
        "evidence": "Avtomobil shikastlanish rasmlari, davlat raqami ko'rinadigan foto va bayonnoma",
    },
    "travel": {
        "name": "Sayohat sug'urtasi",
        "short": "Xorij va ichki safarlarda tibbiy va bagaj himoyasi",
        "base_rate": 0.000045,  # kunlik stavka (duration_days bo'yicha)
        "min_premium": 35_000,
        "min_coverage": 100_000_000,
        "max_coverage": 1_300_000_000,
        "default_coverage": 390_000_000,
        "auto_payout_limit": 4_000_000,
        "risks": "Shoshilinch tibbiy yordam, dori-darmon, bagaj yo'qolishi, reys kechikishi",
        "evidence": "Klinika cheki/retsepti, bagaj akti (PIR) yoki reys kechikish ma'lumotnomasi",
        "supports_days": True,
    },
    "accident": {
        "name": "Baxtsiz hodisadan sug'urta",
        "short": "Jarohat, sinish va kutilmagan hodisalardan himoya",
        "base_rate": 0.012,
        "min_premium": 40_000,
        "min_coverage": 5_000_000,
        "max_coverage": 300_000_000,
        "default_coverage": 30_000_000,
        "auto_payout_limit": 3_000_000,
        "risks": "Jarohat, suyak sinishi, kuyish, nogironlik, shoshilinch davolanish",
        "evidence": "Shifokor ma'lumotnomasi, rentgen/epikriz va davolanish cheki",
    },
    "health": {
        "name": "Ixtiyoriy tibbiy sug'urta (DMS)",
        "short": "Klinika, diagnostika va davolanish xarajatlari",
        "base_rate": 0.045,
        "min_premium": 350_000,
        "min_coverage": 10_000_000,
        "max_coverage": 250_000_000,
        "default_coverage": 40_000_000,
        "auto_payout_limit": 3_500_000,
        "risks": "Ambulator qabul, laboratoriya tahlillari, statsionar va dori xarajatlari",
        "evidence": "Klinika hisob-fakturasi/cheki, shifokor tashxisi va retsept",
    },
    "gadget": {
        "name": "Gadjet va texnika sug'urtasi",
        "short": "Smartfon, noutbuk, planshet ekrani va suv zarari",
        "base_rate": 0.055,
        "min_premium": 60_000,
        "min_coverage": 1_500_000,
        "max_coverage": 80_000_000,
        "default_coverage": 12_000_000,
        "auto_payout_limit": 3_000_000,
        "risks": "Ekran sinishi, suyuqlik kirishi, tushib ketish, o'g'irlik",
        "evidence": "Qurilmaning shikastlangan rasmi, IMEI/seriya raqami va ta'mirlash smetasi",
    },
    "property": {
        "name": "Uy-joy va mulk sug'urtasi",
        "short": "Kvartira, hovli-uy, do'kon va jihozlar himoyasi",
        "base_rate": 0.0045,
        "min_premium": 90_000,
        "min_coverage": 20_000_000,
        "max_coverage": 5_000_000_000,
        "default_coverage": 250_000_000,
        "auto_payout_limit": 6_000_000,
        "risks": "Yong'in, suv bosishi, tabiiy ofat, zilzila, o'g'irlik",
        "evidence": "Shikastlangan xona/mulk rasmlari, kommunal xizmat yoki FVV dalolatnomasi",
    },
    "life": {
        "name": "Hayot sug'urtasi",
        "short": "Oila uchun uzoq muddatli moliyaviy himoya",
        "base_rate": 0.015,
        "min_premium": 120_000,
        "min_coverage": 20_000_000,
        "max_coverage": 2_000_000_000,
        "default_coverage": 100_000_000,
        "auto_payout_limit": 2_000_000,
        "risks": "Hayot va mehnat qobiliyatini yo'qotish qaltisliklari",
        "evidence": "Rasmiy tibbiy xulosa va shaxsni tasdiqlovchi hujjatlar",
    },
    "cargo": {
        "name": "Yuk va logistika sug'urtasi",
        "short": "Ichki va xalqaro yuk tashish xavflarini qoplash",
        "base_rate": 0.0075,
        "min_premium": 100_000,
        "min_coverage": 10_000_000,
        "max_coverage": 3_000_000_000,
        "default_coverage": 150_000_000,
        "auto_payout_limit": 6_000_000,
        "risks": "Yuk shikastlanishi, namlanish, yo'qolish, YTH va o'g'irlik",
        "evidence": "Shikastlangan yuk rasmi, TTN/CMR nakladnoy va qabul akti",
    },
    "liability": {
        "name": "Fuqarolik va biznes javobgarlik",
        "short": "MChJ, YaTT va qo'shnilar oldidagi javobgarlik",
        "base_rate": 0.009,
        "min_premium": 120_000,
        "min_coverage": 15_000_000,
        "max_coverage": 2_000_000_000,
        "default_coverage": 100_000_000,
        "auto_payout_limit": 5_000_000,
        "risks": "Uchinchi shaxslar mulki, qo'shnilarga suv/yong'in va xizmat zarari",
        "evidence": "Da'vo hujjati, zarar rasmlari va mutaxassis baholash dalolatnomasi",
    },
    "agro": {
        "name": "Qishloq xo'jaligi (Hosil va Chorva)",
        "short": "Fermer xo'jaliklari uchun ob-havo va kasallik himoyasi",
        "base_rate": 0.032,
        "min_premium": 180_000,
        "min_coverage": 10_000_000,
        "max_coverage": 3_000_000_000,
        "default_coverage": 100_000_000,
        "auto_payout_limit": 5_000_000,
        "risks": "Do'l, qurg'oqchilik, sovuq urishi, chigirtka va chorva kasalliklari",
        "evidence": "Dala/chorva rasmlari, veterinar yoki agronom dalolatnomasi",
    },
    "cyber": {
        "name": "Kiber-sug'urta",
        "short": "Bank kartasi, akkaunt va raqamli firibgarlik himoyasi",
        "base_rate": 0.022,
        "min_premium": 45_000,
        "min_coverage": 3_000_000,
        "max_coverage": 150_000_000,
        "default_coverage": 20_000_000,
        "auto_payout_limit": 2_500_000,
        "risks": "Phishing, ruxsatsiz kartadan yechish, akkaunt buzilishi, ma'lumot tiklash",
        "evidence": "Bank ko'chirmasi skrinshoti, SMS-ogohlantirish va murojaat ma'lumotnomasi",
    },
    "financial": {
        "name": "Kredit va moliyaviy qaltislik",
        "short": "Kredit to'lovlari va daromad uzilishidan himoya",
        "base_rate": 0.019,
        "min_premium": 95_000,
        "min_coverage": 10_000_000,
        "max_coverage": 1_000_000_000,
        "default_coverage": 80_000_000,
        "auto_payout_limit": 3_000_000,
        "risks": "Mehnat qobiliyatini yo'qotish yoki majburiy uzilishda kredit to'lovlari",
        "evidence": "Kredit shartnomasi, bank grafigi va tasdiqlovchi hujjat",
    },
}

TIER_MULT = {"standard": 1.0, "plus": 1.25, "vip": 1.55}
REGION_MULT = {"toshkent": 1.20, "viloyat": 1.0}


def now_uz() -> datetime:
    return datetime.now(UZ_TZ)


def fmt_uzs(amount: int | float) -> str:
    return f"{int(round(amount)):,}".replace(",", " ") + " so'm"


def normalize_phone(raw: str) -> str:
    digits = re.sub(r"\D+", "", raw or "")
    if len(digits) == 9:
        digits = "998" + digits
    return digits


def pdf_safe(text: Any) -> str:
    s = str(text or "")
    repl = {
        "‘": "'", "’": "'", "ʻ": "'", "ʼ": "'", "`": "'", "´": "'",
        "—": "-", "–": "-", "−": "-", "…": "...", "“": '"', "”": '"',
        "«": '"', "»": '"', "\u00a0": " ", "•": "*", "→": "->",
    }
    for k, v in repl.items():
        s = s.replace(k, v)
    return s.encode("latin-1", "ignore").decode("latin-1")


def get_base_url(request: Request) -> str:
    if PUBLIC_BASE_URL:
        return PUBLIC_BASE_URL
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    return f"{proto}://{host}".rstrip("/")


# ---------------------------------------------------------------------------
# 2. SQLITE MA'LUMOTLAR BAZASI (ATOMAR, NOL KONFIG, ANTIFRAUD XESH BILAN)
# ---------------------------------------------------------------------------

def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    if DB_PATH.parent and str(DB_PATH.parent) != ".":
        os.makedirs(DB_PATH.parent, exist_ok=True)
    with get_db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS policies (
                policy_number TEXT PRIMARY KEY,
                payment_id TEXT UNIQUE NOT NULL,
                product_code TEXT NOT NULL,
                product_name TEXT NOT NULL,
                holder_name TEXT NOT NULL,
                holder_phone TEXT NOT NULL,
                holder_phone_norm TEXT NOT NULL,
                object_details TEXT NOT NULL,
                tier TEXT NOT NULL,
                region TEXT NOT NULL,
                duration_months INTEGER NOT NULL,
                duration_days INTEGER NOT NULL,
                duration_label TEXT NOT NULL,
                coverage_uzs INTEGER NOT NULL,
                premium_uzs INTEGER NOT NULL,
                franchise_uzs INTEGER NOT NULL,
                auto_payout_limit_uzs INTEGER NOT NULL,
                status TEXT NOT NULL,
                valid_from TEXT,
                valid_to TEXT,
                payment_method TEXT,
                payment_ref TEXT,
                created_at TEXT NOT NULL,
                paid_at TEXT
            );

            CREATE TABLE IF NOT EXISTS claims (
                claim_number TEXT PRIMARY KEY,
                policy_number TEXT NOT NULL,
                holder_phone_norm TEXT NOT NULL,
                incident_date TEXT NOT NULL,
                description TEXT NOT NULL,
                requested_amount_uzs INTEGER NOT NULL,
                approved_amount_uzs INTEGER NOT NULL,
                evidence_filename TEXT NOT NULL,
                evidence_sha256 TEXT NOT NULL,
                ai_damage_visible INTEGER NOT NULL,
                ai_matches_policy INTEGER NOT NULL,
                ai_risk_score INTEGER NOT NULL,
                ai_reason TEXT NOT NULL,
                ai_recommended_uzs INTEGER NOT NULL,
                payout_status TEXT NOT NULL,
                payout_ref TEXT,
                masked_card TEXT,
                created_at TEXT NOT NULL,
                paid_at TEXT
            );

            CREATE TABLE IF NOT EXISTS evidence_hashes (
                sha256 TEXT PRIMARY KEY,
                claim_number TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )


init_db()


# ---------------------------------------------------------------------------
# 3. TARIF KALKULYATORI
# ---------------------------------------------------------------------------

def compute_quote(
    product_code: str,
    coverage_uzs: float = 0,
    duration_months: int = 12,
    tier: str = "standard",
    region: str = "viloyat",
    duration_days: int = 0,
    franchise_pct: float = 0,
) -> dict[str, Any]:
    code = (product_code or "").strip().lower()
    if code not in INSURANCE_CATALOG:
        raise ValueError(f"Noma'lum sug'urta turi: {product_code}. Mavjud: {', '.join(INSURANCE_CATALOG)}")
    prod = INSURANCE_CATALOG[code]

    cov = int(round(coverage_uzs)) if coverage_uzs and coverage_uzs > 0 else prod["default_coverage"]
    cov = max(prod["min_coverage"], min(prod["max_coverage"], cov))

    t = (tier or "standard").strip().lower()
    if t not in TIER_MULT:
        t = "standard"

    reg = "toshkent" if "tosh" in (region or "").lower() else "viloyat"
    f_pct = max(0.0, min(15.0, float(franchise_pct or 0)))

    if prod.get("supports_days") and duration_days and duration_days > 0:
        d_days = max(1, min(365, int(duration_days)))
        d_months = 0
        raw_premium = cov * prod["base_rate"] * d_days
        duration_label = f"{d_days} kun"
    elif prod.get("supports_days") and duration_months and duration_months > 0:
        d_days = max(1, min(365, int(duration_months) * 30))
        d_months = int(duration_months)
        raw_premium = cov * prod["base_rate"] * d_days
        duration_label = f"{d_days} kun"
    else:
        d_months = max(1, min(36, int(duration_months or 12)))
        d_days = d_months * 30
        raw_premium = cov * prod["base_rate"] * (d_months / 12.0)
        duration_label = f"{d_months} oy"

    region_factor = REGION_MULT[reg] if code in ("osago", "kasko", "property", "liability") else 1.0
    franchise_discount = 1.0 - (f_pct * 0.015)
    premium = int(round(max(prod["min_premium"], raw_premium * TIER_MULT[t] * region_factor * franchise_discount), -3))
    franchise_uzs = int(round(cov * (f_pct / 100.0)))

    return {
        "product_code": code,
        "product_name": prod["name"],
        "tier": t,
        "region": reg,
        "duration_months": d_months,
        "duration_days": d_days,
        "duration_label": duration_label,
        "coverage_uzs": cov,
        "coverage_formatted": fmt_uzs(cov),
        "premium_uzs": premium,
        "premium_formatted": fmt_uzs(premium),
        "franchise_pct": f_pct,
        "franchise_uzs": franchise_uzs,
        "franchise_formatted": fmt_uzs(franchise_uzs),
        "auto_payout_limit_uzs": prod["auto_payout_limit"],
        "auto_payout_limit_formatted": fmt_uzs(prod["auto_payout_limit"]),
        "covered_risks": prod["risks"],
        "required_evidence": prod["evidence"],
        "pricing_note": "MVP/Demo tarif hisobi (konfiguratsiyada o'zgartiriladi)",
    }


# ---------------------------------------------------------------------------
# 4. VECTOR QR-KODLI PDF POLIS VA PAYOUT CHEKI
# ---------------------------------------------------------------------------

def _draw_qr(c: canvas.Canvas, url: str, x: float, y: float, size: float = 105) -> None:
    qrw = qr.QrCodeWidget(url)
    b = qrw.getBounds()
    qw, qh = b[2] - b[0], b[3] - b[1]
    d = Drawing(size, size, transform=[size / qw, 0, 0, size / qh, 0, 0])
    d.add(qrw)
    renderPDF.draw(d, c, x, y)


def _wrap_text(text: str, max_chars: int = 72) -> list[str]:
    words = pdf_safe(text).split()
    lines, cur = [], []
    for word in words:
        if sum(len(x) for x in cur) + len(cur) + len(word) <= max_chars:
            cur.append(word)
        else:
            lines.append(" ".join(cur))
            cur = [word]
    if cur:
        lines.append(" ".join(cur))
    return lines or ["-"]


def build_policy_pdf(row: dict[str, Any], verify_url: str) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    w, h = A4

    c.setFillColor(colors.HexColor("#0F172A"))
    c.rect(0, h - 105, w, 105, fill=1, stroke=0)
    c.setFillColor(colors.HexColor("#10B981"))
    c.rect(0, h - 110, w, 5, fill=1, stroke=0)

    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 21)
    c.drawString(42, h - 50, "SOYABON AI - ELEKTRON POLIS")
    c.setFont("Helvetica", 11)
    c.setFillColor(colors.HexColor("#CBD5E1"))
    c.drawString(42, h - 72, pdf_safe(f"Raqamli sug'urta polisi  |  {row['product_name']}"))
    c.setFillColor(colors.HexColor("#34D399"))
    c.setFont("Helvetica-Bold", 11)
    c.drawString(42, h - 92, f"STATUS: {row['status'].upper()}  |  POLIS: {row['policy_number']}")

    _draw_qr(c, verify_url, w - 148, h - 238, size=106)
    c.setFillColor(colors.HexColor("#334155"))
    c.setFont("Helvetica", 8)
    c.drawCentredString(w - 95, h - 250, "QR orqali tekshiring")

    y = h - 148
    fields = [
        ("Polis raqami", row["policy_number"]),
        ("Sug'urta turi", row["product_name"]),
        ("Tarif / Hudud", f"{row['tier'].upper()} / {row['region'].title()}"),
        ("Sug'urtalanuvchi", row["holder_name"]),
        ("Telefon raqam", row["holder_phone"]),
        ("Obyekt / Tafsilot", row["object_details"]),
        ("Sug'urta qoplamasi", fmt_uzs(row["coverage_uzs"])),
        ("To'langan mukofot", fmt_uzs(row["premium_uzs"])),
        ("Franshiza", fmt_uzs(row["franchise_uzs"])),
        ("Avto-payout limiti", fmt_uzs(row["auto_payout_limit_uzs"])),
        ("Amal qilish muddati", f"{row['valid_from'] or '-'}  ->  {row['valid_to'] or '-'} ({row['duration_label']})"),
        ("To'lov usuli / Ref", f"{(row['payment_method'] or '-').upper()}  |  {row['payment_ref'] or '-'}"),
    ]

    for label, value in fields:
        c.setFillColor(colors.HexColor("#64748B"))
        c.setFont("Helvetica-Bold", 9)
        c.drawString(42, y, pdf_safe(label))
        c.setFillColor(colors.HexColor("#0F172A"))
        c.setFont("Helvetica", 10)
        for line in _wrap_text(str(value), 48 if y > h - 260 else 66):
            c.drawString(168, y, line)
            y -= 15
        c.setStrokeColor(colors.HexColor("#E2E8F0"))
        c.line(42, y + 6, w - 165 if y > h - 260 else w - 42, y + 6)
        y -= 10

    prod = INSURANCE_CATALOG.get(row["product_code"], {})
    y -= 8
    c.setFillColor(colors.HexColor("#0F172A"))
    c.setFont("Helvetica-Bold", 11)
    c.drawString(42, y, "Qoplangan xavflar:")
    y -= 16
    c.setFont("Helvetica", 10)
    for line in _wrap_text(prod.get("risks", "-"), 86):
        c.drawString(42, y, line)
        y -= 14

    y -= 8
    c.setFont("Helvetica-Bold", 11)
    c.drawString(42, y, "Hodisa yuz berganda (Bobur AI ga yuklanadigan dalillar):")
    y -= 16
    c.setFont("Helvetica", 10)
    for line in _wrap_text(prod.get("evidence", "-"), 86):
        c.drawString(42, y, line)
        y -= 14

    y -= 12
    c.setFillColor(colors.HexColor("#F1F5F9"))
    c.roundRect(42, y - 34, w - 84, 44, 6, fill=1, stroke=0)
    c.setFillColor(colors.HexColor("#0F172A"))
    c.setFont("Helvetica-Bold", 9)
    c.drawString(54, y - 6, "Onlayn haqiqiylikni tekshirish havolasi:")
    c.setFont("Helvetica", 8.5)
    c.setFillColor(colors.HexColor("#0369A1"))
    c.drawString(54, y - 22, pdf_safe(verify_url))

    c.setFillColor(colors.HexColor("#DC2626"))
    c.setFont("Helvetica-Bold", 8.5)
    c.drawCentredString(w / 2, 42, "DEMO / MVP HUJJAT: Sandbox muhitida yaratilgan, yuridik kuchga ega emas.")
    c.setFillColor(colors.HexColor("#64748B"))
    c.setFont("Helvetica", 8)
    c.drawCentredString(w / 2, 28, pdf_safe(f"Soyabon AI  |  Yaratilgan vaqt (UTC+5): {now_uz().strftime('%Y-%m-%d %H:%M:%S')}"))

    c.showPage()
    c.save()
    return buf.getvalue()


def build_receipt_pdf(claim: dict[str, Any], policy: dict[str, Any], verify_url: str) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    w, h = A4

    accent = "#059669" if claim["payout_status"] == "paid" else ("#DC2626" if claim["payout_status"] == "rejected" else "#D97706")
    c.setFillColor(colors.HexColor("#0F172A"))
    c.rect(0, h - 102, w, 102, fill=1, stroke=0)
    c.setFillColor(colors.HexColor(accent))
    c.rect(0, h - 107, w, 5, fill=1, stroke=0)

    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 20)
    c.drawString(42, h - 48, "SOYABON AI - PAYOUT CHEKI")
    c.setFont("Helvetica", 11)
    c.setFillColor(colors.HexColor("#CBD5E1"))
    c.drawString(42, h - 70, pdf_safe(f"Da'vo raqami: {claim['claim_number']}  |  Polis: {claim['policy_number']}"))
    c.setFillColor(colors.HexColor("#34D399" if claim["payout_status"] == "paid" else "#FBBF24"))
    c.setFont("Helvetica-Bold", 11)
    c.drawString(42, h - 90, f"HOLAT: {claim['payout_status'].upper()}")

    _draw_qr(c, verify_url, w - 148, h - 235, size=106)
    c.setFillColor(colors.HexColor("#334155"))
    c.setFont("Helvetica", 8)
    c.drawCentredString(w - 95, h - 247, "Chekni tekshiring")

    y = h - 148
    rows = [
        ("Da'vo raqami", claim["claim_number"]),
        ("Polis egasi", policy["holder_name"]),
        ("Sug'urta turi", policy["product_name"]),
        ("Hodisa sanasi", claim["incident_date"]),
        ("So'ralgan summa", fmt_uzs(claim["requested_amount_uzs"])),
        ("Tasdiqlangan payout", fmt_uzs(claim["approved_amount_uzs"])),
        ("Qabul qiluvchi karta", claim["masked_card"] or "-"),
        ("Tranzaksiya Ref", claim["payout_ref"] or "-"),
        ("AI Risk balli", f"{claim['ai_risk_score']} / 100"),
        ("To'langan vaqt", claim["paid_at"] or "-"),
    ]
    for label, value in rows:
        c.setFillColor(colors.HexColor("#64748B"))
        c.setFont("Helvetica-Bold", 9)
        c.drawString(42, y, pdf_safe(label))
        c.setFillColor(colors.HexColor("#0F172A"))
        c.setFont("Helvetica", 10)
        c.drawString(175, y, pdf_safe(str(value)))
        c.setStrokeColor(colors.HexColor("#E2E8F0"))
        c.line(42, y - 6, w - 165 if y > h - 255 else w - 42, y - 6)
        y -= 24

    y -= 10
    c.setFont("Helvetica-Bold", 11)
    c.drawString(42, y, "AI tahlil xulosasi:")
    y -= 16
    c.setFont("Helvetica", 10)
    for line in _wrap_text(claim["ai_reason"], 86):
        c.drawString(42, y, line)
        y -= 14

    c.setFillColor(colors.HexColor("#DC2626"))
    c.setFont("Helvetica-Bold", 8.5)
    c.drawCentredString(w / 2, 42, "DEMO / MVP CHEK: Simulyatsiya qilingan payout tranzaksiyasi, real pul o'tkazilmagan.")
    c.setFillColor(colors.HexColor("#64748B"))
    c.setFont("Helvetica", 8)
    c.drawCentredString(w / 2, 28, pdf_safe(f"Tekshirish: {verify_url}"))

    c.showPage()
    c.save()
    return buf.getvalue()


# ---------------------------------------------------------------------------
# 5. GEMINI VISION SCHEMASI VA PERSONA PROMPTLARI
# ---------------------------------------------------------------------------

class ClaimVisionAssessment(BaseModel):
    damage_visible: bool = Field(description="Rasm/hujjatda real zarar yoki sug'urta hodisasi tasdig'i ko'rinadimi?")
    matches_policy: bool = Field(description="Yuklangan dalil polis turiga mos keladimi?")
    risk_score: int = Field(ge=0, le=100, description="Firibgarlik/shubha balli: 0=ishonchli, 100=juda shubhali")
    recommended_amount_uzs: int = Field(ge=0, description="Tavsiya etiladigan qoplama summasi (UZS)")
    reason_uz: str = Field(description="Qisqa, aniq xulosa o'zbek tilida")


MALIKA_SYSTEM_PROMPT = """
Sen Malika AI san - Soyabon AI platformasining raqamli sug'urta SOTISH va POLIS CHIQARISH mutaxassisisisan.
QAT'IY QOIDALAR:
1. O'zingni FAQAT Malika AI deb tanishtir. Hech qachon Bobur AI bo'lma.
2. Ariza shaklini to'ldirish yoki "operator qo'ng'iroq qiladi" degan gap YO'Q. Mijoz 3-5 daqiqada polis sotib oladi va QR PDF oladi.
3. Agar mijoz baxtsiz hodisa bo'lganini yoki pul qaytarishni so'rasa, uni alohida Bobur AI bo'limiga yo'naltir.
4. Narxni o'zing taxmin qilma! Doim `calculate_policy_quote` funksiyasini chaqir.
5. Barcha 13 sug'urta turi mavjud; so'ralsa `list_insurance_products` ni chaqir.
6. Mijoz ismi, telefon raqami va obyekt tafsilotini bergach, `create_policy_checkout` ni chaqir.
7. Backend `status='active'` deb qaytarmaguncha HECH QACHON "polisingiz chiqdi" dema! `pending_payment` bo'lsa, chatdagi demo to'lov tugmasini bosishini ayt.
8. Javoblar o'zbek tilida (lotin), qisqa, do'stona va aniq bo'lsin.
""".strip()

BOBUR_SYSTEM_PROMPT = """
Sen Bobur AI san - Soyabon AI platformasining baxtsiz hodisa (da'vo) va TEZKOR PUL QAYTARISH (PAYOUT) mutaxassisisisan.
QAT'IY QOIDALAR:
1. O'zingni FAQAT Bobur AI deb tanishtir. Hech qachon Malika AI bo'lma.
2. Ariza qoldirish yoki "operator ko'rib chiqadi" deb vaqt cho'zma: maqsad 3-5 daqiqada dalilni rasm/hujjat orqali AI tahlil qilish va mos holatlarda darhol pul qaytarish.
3. Agar mijoz yangi polis sotib olmoqchi bo'lsa, Malika AI bo'limiga yo'naltir.
4. Mijoz polis raqami (`SY-...`) yoki telefon raqamini bersa, darhol `lookup_policy` ni chaqir.
5. Polis `active` ekani tasdiqlansa va hodisa haqida gapirsa, `open_evidence_upload` ni chaqir.
6. Da'vo raqami (`CL-...`) so'ralsa, `get_claim_status` ni chaqir.
7. Backend `payout_status='paid'` deb qaytarmaguncha HECH QACHON "pul o'tkazildi" dema!
8. Javoblar o'zbek tilida (lotin), xotirjam, hamdard va tezkor yechimga yo'naltirilgan bo'lsin.
""".strip()


def _make_gemini_client(external_client: Any = None) -> Any:
    if external_client is not None:
        return external_client
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if genai is None or not api_key:
        return None
    return genai.Client(api_key=api_key)


def _generate_with_fallback(client: Any, model_name: str, contents: Any, config: Any) -> Any:
    candidates = [model_name]
    if FALLBACK_MODEL and FALLBACK_MODEL not in candidates:
        candidates.append(FALLBACK_MODEL)
    last_err: Exception | None = None
    for m in candidates:
        try:
            return client.models.generate_content(model=m, contents=contents, config=config)
        except Exception as exc:
            last_err = exc
    assert last_err is not None
    raise last_err


def _build_contents(history: list[dict[str, str]], message: str) -> list[Any]:
    out = []
    for item in history[-16:]:
        role = "model" if item.get("role") in ("assistant", "model") else "user"
        txt = (item.get("text") or "").strip()
        if txt:
            out.append(types.Content(role=role, parts=[types.Part.from_text(text=txt)]))
    out.append(types.Content(role="user", parts=[types.Part.from_text(text=message)]))
    return out


class HistoryMsg(BaseModel):
    role: str
    text: str


class ChatRequest(BaseModel):
    message: str
    history: list[HistoryMsg] = Field(default_factory=list)


class ConfirmPaymentRequest(BaseModel):
    payment_id: str
    method: str = "payme"


# ---------------------------------------------------------------------------
# 6. VERIFIKATSIYA HTML SAHIFALARI
# ---------------------------------------------------------------------------

def _verify_page(title: str, badge_text: str, badge_color: str, rows: list[tuple[str, str]], footer: str) -> HTMLResponse:
    items_html = "".join(
        f"<div style='display:flex;justify-content:space-between;gap:12px;padding:10px 0;border-bottom:1px solid #e2e8f0;'>"
        f"<span style='color:#64748b;font-size:13px'>{html.escape(k)}</span>"
        f"<strong style='color:#0f172a;font-size:13px;text-align:right'>{html.escape(v)}</strong></div>"
        for k, v in rows
    )
    page = (
        f"<!doctype html><html lang='uz'><head><meta charset='utf-8'>"
        f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{html.escape(title)}</title></head>"
        f"<body style='margin:0;background:#f1f5f9;font-family:system-ui,-apple-system,sans-serif;padding:24px 14px;'>"
        f"<div style='max-width:460px;margin:0 auto;background:#fff;border-radius:16px;padding:22px;"
        f"box-shadow:0 10px 30px rgba(15,23,42,.08)'>"
        f"<div style='display:inline-block;background:{badge_color};color:#fff;font-weight:700;font-size:12px;"
        f"padding:5px 12px;border-radius:999px'>{html.escape(badge_text)}</div>"
        f"<h1 style='margin:12px 0 4px;font-size:20px;color:#0f172a'>{html.escape(title)}</h1>"
        f"<div style='margin-top:14px'>{items_html}</div>"
        f"<p style='margin:16px 0 0;font-size:12px;color:#dc2626;font-weight:600'>{html.escape(footer)}</p>"
        f"</div></body></html>"
    )
    return HTMLResponse(page)


# ---------------------------------------------------------------------------
# 7. EMBED WIDGET HTML (MALIKA VA BOBUR QAT'IY AJRATILGAN + JONLI KPI)
# ---------------------------------------------------------------------------

def build_widgets_html(api_prefix: str = "/api/soyabon") -> str:
    pills = "".join(
        f'<button type="button" class="sy-pill" data-sy-product="{code}">'
        f'{html.escape(info["name"].split("(")[0].strip())}</button>'
        for code, info in INSURANCE_CATALOG.items()
    )
    return f"""
<style>
.sy-shell{{font-family:system-ui,-apple-system,sans-serif;max-width:1180px;margin:0 auto;padding:18px;color:#0f172a}}
.sy-top{{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:12px;margin-bottom:12px}}
.sy-badge{{background:#059669;color:#fff;font-size:12px;font-weight:700;padding:4px 10px;border-radius:999px}}
.sy-kpis{{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:10px;margin-bottom:12px}}
.sy-kpi{{background:#fff;border:1px solid #e2e8f0;border-radius:12px;padding:10px 12px}}
.sy-kpi small{{display:block;color:#64748b;font-size:11.5px}}
.sy-kpi strong{{font-size:16px;color:#0f172a}}
.sy-pills{{display:flex;flex-wrap:wrap;gap:7px;margin:8px 0 16px}}
.sy-pill{{border:1px solid #cbd5e1;background:#fff;border-radius:999px;padding:6px 12px;font-size:12px;cursor:pointer;color:#0f172a}}
.sy-pill:hover{{border-color:#059669;background:#ecfdf5}}
.sy-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:16px}}
.sy-card{{background:#fff;border:1px solid #e2e8f0;border-radius:16px;display:flex;flex-direction:column;height:560px;overflow:hidden;box-shadow:0 6px 24px rgba(15,23,42,.06)}}
.sy-head{{padding:14px 16px;color:#fff;display:flex;justify-content:space-between;align-items:center}}
.sy-head-malika{{background:linear-gradient(135deg,#065f46,#10b981)}}
.sy-head-bobur{{background:linear-gradient(135deg,#1e3a8a,#2563eb)}}
.sy-log{{flex:1;overflow-y:auto;padding:14px;background:#f8fafc;display:flex;flex-direction:column;gap:10px}}
.sy-msg{{max-width:88%;padding:10px 12px;border-radius:12px;font-size:13.5px;line-height:1.45;white-space:pre-wrap;word-break:break-word}}
.sy-user{{align-self:flex-end;background:#0f172a;color:#fff}}
.sy-bot{{align-self:flex-start;background:#fff;border:1px solid #e2e8f0;color:#0f172a}}
.sy-form{{display:flex;gap:8px;padding:10px;border-top:1px solid #e2e8f0;background:#fff}}
.sy-input{{flex:1;border:1px solid #cbd5e1;border-radius:10px;padding:9px 11px;font-size:13.5px;outline:none}}
.sy-btn{{border:0;border-radius:10px;padding:9px 14px;color:#fff;font-weight:700;cursor:pointer;font-size:13px}}
.sy-btn-malika{{background:#059669}}
.sy-btn-bobur{{background:#2563eb}}
.sy-action{{margin-top:6px;background:#f1f5f9;border:1px solid #cbd5e1;border-radius:12px;padding:11px;font-size:12.5px}}
.sy-act-btns{{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}}
.sy-mini{{border:0;border-radius:8px;padding:7px 10px;font-size:12px;font-weight:600;cursor:pointer;text-decoration:none;display:inline-block}}
.sy-mini-green{{background:#059669;color:#fff}}
.sy-mini-dark{{background:#0f172a;color:#fff}}
.sy-mini-blue{{background:#2563eb;color:#fff}}
.sy-field{{width:100%;box-sizing:border-box;border:1px solid #cbd5e1;border-radius:8px;padding:6px 8px;margin-top:4px;font-size:12.5px}}
.sy-overlay{{display:none;position:fixed;inset:0;background:rgba(15,23,42,.55);z-index:9999}}
</style>

<div class="sy-shell" id="soyabon-app">
  <div class="sy-top">
    <div>
      <h2 style="margin:0;font-size:22px">Soyabon AI — 3-5 daqiqada raqamli sug'urta</h2>
      <div style="font-size:13px;color:#475569;margin-top:3px">13 turdagi sug'urta, sandbox to'lov, QR PDF polis, AI rasm tahlili va tezkor payout cheki</div>
    </div>
    <span class="sy-badge">MVP / DEMO REJIM</span>
  </div>

  <div class="sy-kpis" id="sy-kpi-bar">
    <div class="sy-kpi"><small>Sug'urta turlari</small><strong id="kpi-products">13</strong></div>
    <div class="sy-kpi"><small>Faol polislar</small><strong id="kpi-active">0</strong></div>
    <div class="sy-kpi"><small>Jami mukofot (Demo)</small><strong id="kpi-premium">0 so'm</strong></div>
    <div class="sy-kpi"><small>Tezkor payoutlar</small><strong id="kpi-paid">0</strong></div>
  </div>

  <div class="sy-pills" aria-label="Sug'urta turlari">{pills}</div>

  <div class="sy-grid">
    <section class="sy-card" data-sy-agent="malika" id="sy-card-malika">
      <div class="sy-head sy-head-malika">
        <div><strong>Malika AI</strong><div style="font-size:12px;opacity:.9">Polis sotish va QR PDF chiqarish</div></div>
        <span style="font-size:11px;background:rgba(255,255,255,.2);padding:3px 8px;border-radius:999px">Sotuv</span>
      </div>
      <div class="sy-log" data-sy-log="malika">
        <div class="sy-msg sy-bot">Salom! Men Malika AI man. 13 turdagi sug'urtadan birini tanlang — 3 daqiqada aniq narx hisoblab, to'lovdan so'ng QR-kodli PDF polis chiqarib beraman.</div>
      </div>
      <form class="sy-form" data-sy-form="malika">
        <input class="sy-input" data-sy-input="malika" placeholder="Masalan: iPhone 15 uchun gadjet sug'urtasi kerak..." autocomplete="off" />
        <button class="sy-btn sy-btn-malika" type="submit">Yuborish</button>
      </form>
    </section>

    <section class="sy-card" data-sy-agent="bobur" id="sy-card-bobur">
      <div class="sy-head sy-head-bobur">
        <div><strong>Bobur AI</strong><div style="font-size:12px;opacity:.9">Baxtsiz hodisa va tezkor payout</div></div>
        <span style="font-size:11px;background:rgba(255,255,255,.2);padding:3px 8px;border-radius:999px">Payout</span>
      </div>
      <div class="sy-log" data-sy-log="bobur">
        <div class="sy-msg sy-bot">Salom! Men Bobur AI man. Baxtsiz hodisa yuz berganda polis raqamingizni (SY-...) yoki telefoningizni yuboring — dalil rasmini tekshirib, tezkor pul qaytarishni rasmiylashtiraman.</div>
      </div>
      <form class="sy-form" data-sy-form="bobur">
        <input class="sy-input" data-sy-input="bobur" placeholder="Polis raqami (SY-...) yoki telefon raqamingiz..." autocomplete="off" />
        <button class="sy-btn sy-btn-bobur" type="submit">Yuborish</button>
      </form>
    </section>
  </div>
</div>

<div class="sy-overlay" id="sm-overlay"></div>
<div class="sy-overlay" id="sb-overlay"></div>

<script>
(function(){{
  const API = "{api_prefix}";
  const histories = {{ malika: [], bobur: [] }};
  const overlays = {{ malika: "sm-overlay", bobur: "sb-overlay" }};

  function esc(s){{
    return String(s || "").replace(/[&<>"']/g, function(ch){{
      return ({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}})[ch];
    }});
  }}

  async function refreshKpis(){{
    try {{
      const r = await fetch(API + "/stats");
      if (!r.ok) return;
      const d = await r.json();
      const set = function(id, v){{ const el = document.getElementById(id); if (el) el.textContent = v; }};
      set("kpi-products", d.products_count);
      set("kpi-active", d.active_policies);
      set("kpi-premium", d.total_premium_formatted);
      set("kpi-paid", d.paid_claims + " (" + d.total_payout_formatted + ")");
    }} catch (e) {{}}
  }}

  function openAgent(agent){{
    const other = agent === "malika" ? "bobur" : "malika";
    const oEl = document.getElementById(overlays[other]);
    if (oEl) oEl.style.display = "none";
    const card = document.querySelector('[data-sy-agent="' + agent + '"]');
    if (card) card.scrollIntoView({{ behavior: "smooth", block: "center" }});
    const inp = document.querySelector('[data-sy-input="' + agent + '"]');
    if (inp) inp.focus();
  }}
  window.SoyabonOpenMalika = function(){{ openAgent("malika"); }};
  window.SoyabonOpenBobur = function(){{ openAgent("bobur"); }};

  function getLog(agent){{
    return document.querySelector('[data-sy-log="' + agent + '"]');
  }}

  function addMsg(agent, role, text){{
    const log = getLog(agent);
    if (!log) return null;
    const div = document.createElement("div");
    div.className = "sy-msg " + (role === "user" ? "sy-user" : "sy-bot");
    div.textContent = text;
    log.appendChild(div);
    log.scrollTop = log.scrollHeight;
    return div;
  }}

  function renderCheckoutCard(container, a){{
    const box = document.createElement("div");
    box.className = "sy-action";
    box.innerHTML =
      "<strong>To&#39;lovga tayyor: " + esc(a.product_name) + "</strong><br>" +
      "Polis: <code>" + esc(a.policy_number) + "</code><br>" +
      "Qoplama: " + esc(a.coverage_formatted) + " (" + esc(a.duration_label) + ")<br>" +
      "To&#39;lov summasi: <strong>" + esc(a.premium_formatted) + "</strong>" +
      "<div style='font-size:11px;color:#b45309;margin-top:4px'>Demo rejim: tugmani bossangiz real pul yechilmaydi.</div>" +
      "<div class='sy-act-btns'>" +
        "<button type='button' class='sy-mini sy-mini-green' data-pay='payme'>Payme (Demo)</button>" +
        "<button type='button' class='sy-mini sy-mini-blue' data-pay='click'>Click (Demo)</button>" +
        "<button type='button' class='sy-mini sy-mini-dark' data-pay='uzcard'>Uzcard (Demo)</button>" +
      "</div>";
    container.appendChild(box);
    box.querySelectorAll("[data-pay]").forEach(function(btn){{
      btn.addEventListener("click", async function(){{
        const method = btn.getAttribute("data-pay");
        box.querySelectorAll("button").forEach(function(b){{ b.disabled = true; }});
        const res = await fetch(API + "/payments/confirm", {{
          method: "POST",
          headers: {{"Content-Type":"application/json"}},
          body: JSON.stringify({{ payment_id: a.payment_id, method: method }})
        }});
        const data = await res.json();
        if (res.ok && data.status === "active"){{
          box.innerHTML =
            "<strong style='color:#059669'>POLIS FAOLLASHTIRILDI (ACTIVE)</strong><br>" +
            "Polis: <code>" + esc(data.policy_number) + "</code><br>" +
            "Muddat: " + esc(data.valid_from) + " -&gt; " + esc(data.valid_to) + "<br>" +
            "Ref: <code>" + esc(data.payment_ref) + "</code>" +
            "<div class='sy-act-btns'>" +
              "<a class='sy-mini sy-mini-green' target='_blank' href='" + esc(data.pdf_url) + "'>QR PDF polisni yuklash</a>" +
              "<a class='sy-mini sy-mini-dark' target='_blank' href='" + esc(data.verify_url) + "'>QR tekshirish</a>" +
              "<button type='button' class='sy-mini sy-mini-blue' data-send-bobur='" + esc(data.policy_number) + "'>Bobur AI da sinash</button>" +
            "</div>";
          refreshKpis();
          const bBtn = box.querySelector("[data-send-bobur]");
          if (bBtn){{
            bBtn.addEventListener("click", function(){{
              const pn = bBtn.getAttribute("data-send-bobur");
              const inp = document.querySelector('[data-sy-input="bobur"]');
              if (inp){{ inp.value = "Polis raqamim " + pn + ", baxtsiz hodisa yuz berdi"; }}
              openAgent("bobur");
            }});
          }}
        }} else {{
          box.innerHTML = "<span style='color:#dc2626'>Xato: " + esc(data.detail || "qayta urining") + "</span>";
        }}
        getLog("malika").scrollTop = getLog("malika").scrollHeight;
      }});
    }});
  }}

  function renderPolicyActiveCard(container, a){{
    const box = document.createElement("div");
    box.className = "sy-action";
    box.innerHTML =
      "<strong>Polis: " + esc(a.policy_number) + " (" + esc(a.status.toUpperCase()) + ")</strong><br>" +
      esc(a.product_name) + " | Qoplama: " + esc(a.coverage_formatted) +
      (a.pdf_url ? "<div class='sy-act-btns'><a class='sy-mini sy-mini-green' target='_blank' href='" + esc(a.pdf_url) + "'>QR PDF yuklash</a><a class='sy-mini sy-mini-dark' target='_blank' href='" + esc(a.verify_url) + "'>Tekshirish</a></div>" : "");
    container.appendChild(box);
  }}

  function renderEvidenceUploadCard(container, a){{
    const box = document.createElement("div");
    box.className = "sy-action";
    const today = new Date().toISOString().slice(0, 10);
    box.innerHTML =
      "<strong>Dalil yuklash (Polis: " + esc(a.policy_number) + ")</strong>" +
      "<div style='font-size:11.5px;color:#475569;margin-top:2px'>Kerakli: " + esc(a.required_evidence || "Rasm yoki hujjat") + "</div>" +
      "<label style='display:block;margin-top:6px'>Hodisa sanasi:<input class='sy-field' type='date' name='incident_date' value='" + today + "'></label>" +
      "<label style='display:block;margin-top:6px'>So&#39;ralayotgan summa (so&#39;m):<input class='sy-field' type='number' name='amount' value='1200000' min='10000'></label>" +
      "<label style='display:block;margin-top:6px'>Karta oxirgi 4 raqami:<input class='sy-field' type='text' name='card_last4' maxlength='4' value='4589'></label>" +
      "<label style='display:block;margin-top:6px'>Hodisa tavsifi:<input class='sy-field' type='text' name='desc' placeholder='Qisqacha tavsif yozing...'></label>" +
      "<label style='display:block;margin-top:6px'>Rasm / PDF chek (max 8 MB):<input class='sy-field' type='file' name='evidence' accept='image/jpeg,image/png,image/webp,application/pdf'></label>" +
      "<div class='sy-act-btns'><button type='button' class='sy-mini sy-mini-blue' data-submit-claim>AI tahlil va pul qaytarish</button></div>";
    container.appendChild(box);

    box.querySelector("[data-submit-claim]").addEventListener("click", async function(ev){{
      const fileInp = box.querySelector("input[name='evidence']");
      if (!fileInp.files || !fileInp.files[0]){{ alert("Iltimos, rasm yoki PDF fayl tanlang."); return; }}
      const btn = ev.target;
      btn.disabled = true; btn.textContent = "Tahlil qilinmoqda...";
      const fd = new FormData();
      fd.append("policy_number", a.policy_number);
      fd.append("incident_date", box.querySelector("input[name='incident_date']").value);
      fd.append("requested_amount_uzs", box.querySelector("input[name='amount']").value);
      fd.append("card_last4", box.querySelector("input[name='card_last4']").value);
      fd.append("description", box.querySelector("input[name='desc']").value || "Dalil yuklandi");
      fd.append("evidence", fileInp.files[0]);
      try {{
        const res = await fetch(API + "/claims/submit", {{ method: "POST", body: fd }});
        const data = await res.json();
        if (!res.ok){{
          btn.disabled = false; btn.textContent = "Qayta urinish";
          box.insertAdjacentHTML("beforeend", "<div style='color:#dc2626;margin-top:6px'>" + esc(data.detail || "Xato") + "</div>");
          return;
        }}
        const color = data.payout_status === "paid" ? "#059669" : (data.payout_status === "rejected" ? "#dc2626" : "#d97706");
        box.innerHTML =
          "<strong style='color:" + color + "'>QAROR: " + esc(data.payout_status.toUpperCase()) + "</strong><br>" +
          "Da&#39;vo: <code>" + esc(data.claim_number) + "</code><br>" +
          "Tasdiqlangan summa: <strong>" + esc(data.approved_amount_formatted) + "</strong><br>" +
          "AI risk balli: " + esc(data.ai_risk_score) + "/100<br>" +
          "Izoh: " + esc(data.ai_reason) +
          (data.payout_ref ? "<br>Payout Ref: <code>" + esc(data.payout_ref) + "</code> (" + esc(data.masked_card) + ")" : "") +
          "<div class='sy-act-btns'>" +
            "<a class='sy-mini sy-mini-green' target='_blank' href='" + esc(data.receipt_pdf_url) + "'>Payout PDF chek</a>" +
            "<a class='sy-mini sy-mini-dark' target='_blank' href='" + esc(data.verify_url) + "'>Chekni tekshirish</a>" +
          "</div>";
        refreshKpis();
        getLog("bobur").scrollTop = getLog("bobur").scrollHeight;
      }} catch (e) {{
        btn.disabled = false; btn.textContent = "AI tahlil va pul qaytarish";
      }}
    }});
  }}

  async function sendChat(agent, text){{
    if (!text.trim()) return;
    addMsg(agent, "user", text);
    const prev = histories[agent].slice();
    histories[agent].push({{ role: "user", text: text }});
    const waiting = addMsg(agent, "bot", "Javob tayyorlanmoqda...");
    try {{
      const res = await fetch(API + "/" + agent + "/chat", {{
        method: "POST",
        headers: {{"Content-Type":"application/json"}},
        body: JSON.stringify({{ message: text, history: prev }})
      }});
      const data = await res.json();
      if (waiting) waiting.textContent = data.reply || data.detail || "Xato yuz berdi.";
      histories[agent].push({{ role: "model", text: data.reply || "" }});
      if (Array.isArray(data.actions) && waiting){{
        data.actions.forEach(function(a){{
          if (a.type === "checkout") renderCheckoutCard(waiting, a);
          else if (a.type === "policy_status") renderPolicyActiveCard(waiting, a);
          else if (a.type === "upload_evidence") renderEvidenceUploadCard(waiting, a);
        }});
      }}
    }} catch (err) {{
      if (waiting) waiting.textContent = "Server bilan aloqa uzildi. Qayta urinib ko'ring.";
    }}
    getLog(agent).scrollTop = getLog(agent).scrollHeight;
  }}

  ["malika", "bobur"].forEach(function(agent){{
    const form = document.querySelector('[data-sy-form="' + agent + '"]');
    const inp = document.querySelector('[data-sy-input="' + agent + '"]');
    if (!form || !inp) return;
    form.addEventListener("submit", function(e){{
      e.preventDefault();
      const val = inp.value;
      inp.value = "";
      sendChat(agent, val);
    }});
  }});

  document.querySelectorAll("[data-sy-product]").forEach(function(pill){{
    pill.addEventListener("click", function(){{
      const code = pill.getAttribute("data-sy-product");
      const label = pill.textContent.trim();
      openAgent("malika");
      sendChat("malika", label + " (" + code + ") sug'urtasi haqida narx hisoblab bering.");
    }});
  }});

  refreshKpis();
}})();
</script>
"""


SOYABON_WIDGETS_HTML = build_widgets_html("/api/soyabon")


# ---------------------------------------------------------------------------
# 8. FASTAPI ROUTER VA ENDPOINTLAR
# ---------------------------------------------------------------------------

def register_soyabon_mvp(
    app: FastAPI,
    gemini_client: Any = None,
    model_name: str | None = None,
    api_prefix: str = "/api/soyabon",
    add_root_health: bool = True,
) -> APIRouter:
    init_db()
    router = APIRouter(prefix=api_prefix, tags=["Soyabon AI MVP"])
    client = _make_gemini_client(gemini_client)
    active_model = model_name or DEFAULT_MODEL

    def _get_policy(policy_number: str) -> dict[str, Any] | None:
        with get_db() as conn:
            row = conn.execute(
                "SELECT * FROM policies WHERE UPPER(policy_number) = UPPER(?)",
                (policy_number.strip(),),
            ).fetchone()
            return dict(row) if row else None

    def _get_paid_total(policy_number: str) -> int:
        with get_db() as conn:
            row = conn.execute(
                "SELECT COALESCE(SUM(approved_amount_uzs), 0) AS total FROM claims "
                "WHERE UPPER(policy_number) = UPPER(?) AND payout_status = 'paid'",
                (policy_number.strip(),),
            ).fetchone()
            return int(row["total"]) if row else 0

    def _policy_links(request: Request, policy_number: str) -> tuple[str, str]:
        base = get_base_url(request)
        return (
            f"{base}{api_prefix}/policies/{policy_number}/pdf",
            f"{base}{api_prefix}/policies/{policy_number}/verify",
        )

    def _claim_links(request: Request, claim_number: str) -> tuple[str, str]:
        base = get_base_url(request)
        return (
            f"{base}{api_prefix}/claims/{claim_number}/receipt.pdf",
            f"{base}{api_prefix}/claims/{claim_number}/verify",
        )

    @router.get("/stats")
    def get_stats() -> JSONResponse:
        with get_db() as conn:
            p = conn.execute(
                "SELECT COUNT(*) AS total_p, "
                "COALESCE(SUM(CASE WHEN status='active' THEN 1 ELSE 0 END), 0) AS active_p, "
                "COALESCE(SUM(CASE WHEN status='active' THEN premium_uzs ELSE 0 END), 0) AS prem_sum "
                "FROM policies"
            ).fetchone()
            c = conn.execute(
                "SELECT COUNT(*) AS total_c, "
                "COALESCE(SUM(CASE WHEN payout_status='paid' THEN 1 ELSE 0 END), 0) AS paid_c, "
                "COALESCE(SUM(CASE WHEN payout_status='paid' THEN approved_amount_uzs ELSE 0 END), 0) AS paid_sum "
                "FROM claims"
            ).fetchone()
        return JSONResponse({
            "products_count": len(INSURANCE_CATALOG),
            "total_policies": int(p["total_p"]),
            "active_policies": int(p["active_p"]),
            "total_premium_uzs": int(p["prem_sum"]),
            "total_premium_formatted": fmt_uzs(p["prem_sum"]),
            "total_claims": int(c["total_c"]),
            "paid_claims": int(c["paid_c"]),
            "total_payout_uzs": int(c["paid_sum"]),
            "total_payout_formatted": fmt_uzs(c["paid_sum"]),
            "demo_mode": True,
        })

    @router.get("/products")
    def get_products() -> JSONResponse:
        items = [
            {
                "code": k,
                "name": v["name"],
                "short": v["short"],
                "default_coverage_uzs": v["default_coverage"],
                "min_premium_uzs": v["min_premium"],
                "auto_payout_limit_uzs": v["auto_payout_limit"],
                "risks": v["risks"],
                "evidence": v["evidence"],
            }
            for k, v in INSURANCE_CATALOG.items()
        ]
        return JSONResponse({"count": len(items), "products": items})

    @router.get("/quote")
    def get_quote(
        product_code: str,
        coverage_uzs: float = 0,
        duration_months: int = 12,
        tier: str = "standard",
        region: str = "viloyat",
        duration_days: int = 0,
        franchise_pct: float = 0,
    ) -> JSONResponse:
        try:
            return JSONResponse(
                compute_quote(product_code, coverage_uzs, duration_months, tier, region, duration_days, franchise_pct)
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/malika/chat")
    def malika_chat(payload: ChatRequest, request: Request) -> JSONResponse:
        actions: list[dict[str, Any]] = []

        def list_insurance_products() -> dict[str, Any]:
            """Barcha 13 sug'urta turini qisqa tavsif va minimal narxlari bilan qaytaradi."""
            return {
                "products": [
                    {
                        "code": k,
                        "name": v["name"],
                        "short": v["short"],
                        "min_premium": fmt_uzs(v["min_premium"]),
                        "default_coverage": fmt_uzs(v["default_coverage"]),
                    }
                    for k, v in INSURANCE_CATALOG.items()
                ]
            }

        def calculate_policy_quote(
            product_code: str,
            coverage_uzs: float = 0,
            duration_months: int = 12,
            tier: str = "standard",
            region: str = "viloyat",
            duration_days: int = 0,
            franchise_pct: float = 0,
        ) -> dict[str, Any]:
            """Sug'urta narxini backend formulasi bo'yicha aniq hisoblaydi."""
            try:
                return compute_quote(product_code, coverage_uzs, duration_months, tier, region, duration_days, franchise_pct)
            except ValueError as exc:
                return {"error": str(exc)}

        def create_policy_checkout(
            product_code: str,
            holder_name: str,
            holder_phone: str,
            object_details: str,
            coverage_uzs: float = 0,
            duration_months: int = 12,
            tier: str = "standard",
            region: str = "viloyat",
            duration_days: int = 0,
            franchise_pct: float = 0,
        ) -> dict[str, Any]:
            """Yangi polis buyurtmasini (pending_payment) yaratib, demo to'lov tugmasini chiqaradi."""
            try:
                quote = compute_quote(product_code, coverage_uzs, duration_months, tier, region, duration_days, franchise_pct)
            except ValueError as exc:
                return {"error": str(exc)}
            phone_norm = normalize_phone(holder_phone)
            if len(phone_norm) < 9:
                return {"error": "Telefon raqam noto'g'ri. Masalan: +998901234567"}

            year = now_uz().year
            policy_number = f"SY-{year}-{uuid.uuid4().hex[:6].upper()}"
            payment_id = f"PAY-{uuid.uuid4().hex[:10].upper()}"
            created_at = now_uz().strftime("%Y-%m-%d %H:%M:%S")
            with get_db() as conn:
                conn.execute(
                    """
                    INSERT INTO policies (
                        policy_number, payment_id, product_code, product_name,
                        holder_name, holder_phone, holder_phone_norm, object_details,
                        tier, region, duration_months, duration_days, duration_label,
                        coverage_uzs, premium_uzs, franchise_uzs, auto_payout_limit_uzs,
                        status, created_at
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        policy_number, payment_id, quote["product_code"], quote["product_name"],
                        holder_name.strip(), holder_phone.strip(), phone_norm, object_details.strip(),
                        quote["tier"], quote["region"], quote["duration_months"], quote["duration_days"],
                        quote["duration_label"], quote["coverage_uzs"], quote["premium_uzs"],
                        quote["franchise_uzs"], quote["auto_payout_limit_uzs"],
                        "pending_payment", created_at,
                    ),
                )
            card = {
                "type": "checkout",
                "policy_number": policy_number,
                "payment_id": payment_id,
                "product_name": quote["product_name"],
                "coverage_formatted": quote["coverage_formatted"],
                "premium_formatted": quote["premium_formatted"],
                "duration_label": quote["duration_label"],
                "status": "pending_payment",
            }
            actions.append(card)
            return card

        def check_policy_status(policy_number: str) -> dict[str, Any]:
            """Polis holatini tekshiradi va faol bo'lsa PDF/QR havolalarini beradi."""
            row = _get_policy(policy_number)
            if not row:
                return {"error": f"{policy_number} raqamli polis topilmadi."}
            pdf_url, verify_url = _policy_links(request, row["policy_number"])
            out = {
                "type": "policy_status",
                "policy_number": row["policy_number"],
                "product_name": row["product_name"],
                "status": row["status"],
                "coverage_formatted": fmt_uzs(row["coverage_uzs"]),
                "pdf_url": pdf_url if row["status"] == "active" else "",
                "verify_url": verify_url if row["status"] == "active" else "",
            }
            actions.append(out)
            return out

        if client is None or types is None:
            return JSONResponse({
                "agent": "malika",
                "reply": "GEMINI_API_KEY ulanmagan. Kalit sozlangach Malika AI jonli ishlaydi. Katalog: GET /api/soyabon/products.",
                "actions": actions,
            })

        cfg = types.GenerateContentConfig(
            system_instruction=MALIKA_SYSTEM_PROMPT,
            tools=[list_insurance_products, calculate_policy_quote, create_policy_checkout, check_policy_status],
            temperature=0.3,
        )
        try:
            resp = _generate_with_fallback(
                client, active_model,
                _build_contents([m.model_dump() for m in payload.history], payload.message),
                cfg,
            )
            reply = (resp.text or "").strip() or "So'rovingiz bajarildi. Quyidagi kartadan davom etishingiz mumkin."
        except Exception as exc:
            reply = f"Malika AI vaqtincha javob bera olmadi ({type(exc).__name__}). Iltimos, qayta urinib ko'ring."
        return JSONResponse({"agent": "malika", "reply": reply, "actions": actions})

    @router.post("/payments/confirm")
    def confirm_payment(body: ConfirmPaymentRequest, request: Request) -> JSONResponse:
        method = body.method.strip().lower()
        if method not in ("payme", "click", "uzcard", "humo", "card"):
            method = "payme"
        with get_db() as conn:
            row = conn.execute("SELECT * FROM policies WHERE payment_id = ?", (body.payment_id.strip(),)).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="To'lov topilmadi")
            data = dict(row)
            if data["status"] != "active":
                paid_dt = now_uz()
                valid_from = paid_dt.strftime("%Y-%m-%d")
                valid_to = (paid_dt + timedelta(days=int(data["duration_days"]))).strftime("%Y-%m-%d")
                payment_ref = f"DEMO-{method.upper()}-{uuid.uuid4().hex[:8].upper()}"
                paid_at = paid_dt.strftime("%Y-%m-%d %H:%M:%S")
                conn.execute(
                    """
                    UPDATE policies
                    SET status='active', valid_from=?, valid_to=?, payment_method=?, payment_ref=?, paid_at=?
                    WHERE payment_id=?
                    """,
                    (valid_from, valid_to, method, payment_ref, paid_at, body.payment_id.strip()),
                )
                data.update({
                    "status": "active",
                    "valid_from": valid_from,
                    "valid_to": valid_to,
                    "payment_method": method,
                    "payment_ref": payment_ref,
                    "paid_at": paid_at,
                })
        pdf_url, verify_url = _policy_links(request, data["policy_number"])
        return JSONResponse({
            "status": "active",
            "policy_number": data["policy_number"],
            "valid_from": data["valid_from"],
            "valid_to": data["valid_to"],
            "payment_ref": data["payment_ref"],
            "pdf_url": pdf_url,
            "verify_url": verify_url,
            "demo_mode": True,
        })

    @router.get("/policies/{policy_number}/pdf")
    def download_policy_pdf(policy_number: str, request: Request) -> Response:
        row = _get_policy(policy_number)
        if not row:
            raise HTTPException(status_code=404, detail="Polis topilmadi")
        _, verify_url = _policy_links(request, row["policy_number"])
        return Response(
            content=build_policy_pdf(row, verify_url),
            media_type="application/pdf",
            headers={"Content-Disposition": f'inline; filename="{row["policy_number"]}.pdf"'},
        )

    @router.get("/policies/{policy_number}/verify")
    def verify_policy(policy_number: str) -> HTMLResponse:
        row = _get_policy(policy_number)
        if not row:
            return _verify_page("Polis topilmadi", "NOT FOUND", "#dc2626", [("Raqam", policy_number)], "Soyabon AI")
        is_active = row["status"] == "active"
        return _verify_page(
            "Soyabon AI — Polis tekshiruvi",
            "ACTIVE" if is_active else row["status"].upper(),
            "#059669" if is_active else "#d97706",
            [
                ("Polis raqami", row["policy_number"]),
                ("Sug'urta turi", row["product_name"]),
                ("Egasi", row["holder_name"]),
                ("Obyekt", row["object_details"]),
                ("Qoplama", fmt_uzs(row["coverage_uzs"])),
                ("Muddat", f"{row['valid_from'] or '-'} -> {row['valid_to'] or '-'}"),
                ("To'lov Ref", row["payment_ref"] or "-"),
            ],
            "DEMO / MVP: Sandbox muhitida yaratilgan, yuridik kuchga ega emas.",
        )

    @router.post("/bobur/chat")
    def bobur_chat(payload: ChatRequest, request: Request) -> JSONResponse:
        actions: list[dict[str, Any]] = []

        def lookup_policy(policy_or_phone: str) -> dict[str, Any]:
            """Polis raqami (SY-...) yoki telefon raqami bo'yicha faol polisni topadi."""
            q = (policy_or_phone or "").strip()
            with get_db() as conn:
                if q.upper().startswith("SY-"):
                    rows = conn.execute("SELECT * FROM policies WHERE UPPER(policy_number)=UPPER(?)", (q,)).fetchall()
                else:
                    pn = normalize_phone(q)
                    rows = conn.execute(
                        "SELECT * FROM policies WHERE holder_phone_norm=? ORDER BY created_at DESC LIMIT 5",
                        (pn,),
                    ).fetchall()
            if not rows:
                return {"found": False, "message": "Polis topilmadi. Polis raqamini (SY-...) yoki telefonni tekshiring."}
            found = []
            for r in rows:
                d = dict(r)
                rem = max(0, int(d["coverage_uzs"]) - _get_paid_total(d["policy_number"]))
                prod = INSURANCE_CATALOG.get(d["product_code"], {})
                found.append({
                    "policy_number": d["policy_number"],
                    "product_name": d["product_name"],
                    "status": d["status"],
                    "valid_from": d["valid_from"] or "",
                    "valid_to": d["valid_to"] or "",
                    "remaining_coverage": fmt_uzs(rem),
                    "auto_payout_limit": fmt_uzs(d["auto_payout_limit_uzs"]),
                    "required_evidence": prod.get("evidence", "Rasm yoki hujjat"),
                })
            return {"found": True, "policies": found}

        def open_evidence_upload(policy_number: str) -> dict[str, Any]:
            """Chat ichida hodisa dalilini (rasm/PDF) yuklash kartasini ochadi."""
            row = _get_policy(policy_number)
            if not row:
                return {"error": f"{policy_number} topilmadi."}
            if row["status"] != "active":
                return {"error": f"Polis holati '{row['status']}'. Avval to'lov tasdiqlanishi kerak."}
            prod = INSURANCE_CATALOG.get(row["product_code"], {})
            card = {
                "type": "upload_evidence",
                "policy_number": row["policy_number"],
                "product_name": row["product_name"],
                "required_evidence": prod.get("evidence", "Rasm yoki PDF hujjat"),
            }
            actions.append(card)
            return card

        def get_claim_status(claim_number: str) -> dict[str, Any]:
            """Da'vo raqami (CL-...) bo'yicha payout holatini tekshiradi."""
            with get_db() as conn:
                row = conn.execute("SELECT * FROM claims WHERE UPPER(claim_number)=UPPER(?)", (claim_number.strip(),)).fetchone()
            if not row:
                return {"error": f"{claim_number} topilmadi."}
            d = dict(row)
            pdf_url, verify_url = _claim_links(request, d["claim_number"])
            return {
                "claim_number": d["claim_number"],
                "payout_status": d["payout_status"],
                "approved_amount": fmt_uzs(d["approved_amount_uzs"]),
                "ai_risk_score": d["ai_risk_score"],
                "ai_reason": d["ai_reason"],
                "payout_ref": d["payout_ref"] or "",
                "receipt_pdf_url": pdf_url,
                "verify_url": verify_url,
            }

        if client is None or types is None:
            return JSONResponse({
                "agent": "bobur",
                "reply": "GEMINI_API_KEY ulanmagan. Kalit sozlangach Bobur AI jonli ishlaydi.",
                "actions": actions,
            })

        cfg = types.GenerateContentConfig(
            system_instruction=BOBUR_SYSTEM_PROMPT,
            tools=[lookup_policy, open_evidence_upload, get_claim_status],
            temperature=0.25,
        )
        try:
            resp = _generate_with_fallback(
                client, active_model,
                _build_contents([m.model_dump() for m in payload.history], payload.message),
                cfg,
            )
            reply = (resp.text or "").strip() or "Quyidagi oynaga hodisa rasm yoki hujjatini yuklang."
        except Exception as exc:
            reply = f"Bobur AI vaqtincha javob bera olmadi ({type(exc).__name__}). Iltimos, qayta urinib ko'ring."
        return JSONResponse({"agent": "bobur", "reply": reply, "actions": actions})

    @router.post("/claims/submit")
    async def submit_claim(
        request: Request,
        policy_number: str = Form(...),
        incident_date: str = Form(...),
        requested_amount_uzs: int = Form(...),
        description: str = Form(""),
        card_last4: str = Form("0000"),
        evidence: UploadFile = File(...),
    ) -> JSONResponse:
        policy = _get_policy(policy_number)
        if not policy:
            raise HTTPException(status_code=404, detail="Polis topilmadi")
        if policy["status"] != "active":
            raise HTTPException(status_code=400, detail=f"Polis faol emas ({policy['status']})")
        if requested_amount_uzs <= 0:
            raise HTTPException(status_code=400, detail="Summa 0 dan katta bo'lishi kerak")
        if policy["valid_from"] and incident_date < policy["valid_from"]:
            raise HTTPException(status_code=400, detail="Hodisa sanasi polis boshlanishidan oldin")
        if policy["valid_to"] and incident_date > policy["valid_to"]:
            raise HTTPException(status_code=400, detail="Hodisa sanasi polis muddatidan keyin")

        mime = (evidence.content_type or "").lower()
        if mime not in ALLOWED_MIME:
            raise HTTPException(status_code=400, detail="Faqat JPG, PNG, WEBP yoki PDF qabul qilinadi")
        file_bytes = await evidence.read()
        if not file_bytes or len(file_bytes) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=400, detail="Fayl bo'sh yoki 8 MB dan katta")

        sha = hashlib.sha256(file_bytes).hexdigest()
        claim_number = f"CL-{now_uz().year}-{uuid.uuid4().hex[:6].upper()}"
        remaining = max(0, int(policy["coverage_uzs"]) - _get_paid_total(policy["policy_number"]))
        if remaining <= 0:
            raise HTTPException(status_code=400, detail="Polis qoplama limiti tugagan")

        digits4 = re.sub(r"\D+", "", card_last4)[-4:] or "0000"
        masked_card = f"**** **** **** {digits4}"

        with get_db() as conn:
            dup = conn.execute("SELECT claim_number FROM evidence_hashes WHERE sha256=?", (sha,)).fetchone()

        if dup:
            assessment = ClaimVisionAssessment(
                damage_visible=False,
                matches_policy=False,
                risk_score=95,
                recommended_amount_uzs=0,
                reason_uz=f"Takroriy dalil aniqlandi: ushbu fayl avval {dup['claim_number']} da'vosida ishlatilgan.",
            )
            payout_status = "manual_review"
            approved = 0
        elif client is None or types is None:
            assessment = ClaimVisionAssessment(
                damage_visible=True,
                matches_policy=True,
                risk_score=55,
                recommended_amount_uzs=0,
                reason_uz="GEMINI_API_KEY ulanmaganligi sababli rasm avtomatik tahlil qilinmadi; qo'l tekshiruviga yuborildi.",
            )
            payout_status = "manual_review"
            approved = 0
        else:
            prompt = (
                f"Sug'urta turi: {policy['product_name']} ({policy['product_code']}). "
                f"Obyekt: {policy['object_details']}. "
                f"Hodisa sanasi: {incident_date}. "
                f"Mijoz tavsifi: {description}. "
                f"So'ralgan summa: {fmt_uzs(requested_amount_uzs)}. "
                f"Qolgan limit: {fmt_uzs(remaining)}. "
                "Faylni tahlil qil: zarar yoki dalil aniqmi, polis turiga mosmi, soxtalik belgilari bormi? Qat'iy JSON qaytar."
            )
            try:
                cfg = types.GenerateContentConfig(
                    system_instruction="Sen sug'urta antifraud va zarar baholash AI ekspertisan. O'zbek lotin tilida qisqa xulosa ber.",
                    response_mime_type="application/json",
                    response_schema=ClaimVisionAssessment,
                    temperature=0.1,
                )
                part = types.Part.from_bytes(data=file_bytes, mime_type=mime)
                resp = _generate_with_fallback(client, active_model, [part, types.Part.from_text(text=prompt)], cfg)
                assessment = ClaimVisionAssessment.model_validate_json(resp.text)
            except Exception as exc:
                assessment = ClaimVisionAssessment(
                    damage_visible=True,
                    matches_policy=True,
                    risk_score=60,
                    recommended_amount_uzs=0,
                    reason_uz=f"AI tahlilda texnik xatolik ({type(exc).__name__}); tekshiruvga yuborildi.",
                )

            net_req = max(0, min(requested_amount_uzs, remaining) - int(policy["franchise_uzs"]))
            rec_cap = assessment.recommended_amount_uzs if assessment.recommended_amount_uzs > 0 else net_req
            candidate = max(0, min(net_req, rec_cap))

            if not assessment.matches_policy or not assessment.damage_visible:
                payout_status = "rejected" if assessment.risk_score >= 60 else "manual_review"
                approved = 0
            elif assessment.risk_score < 40 and 0 < candidate <= int(policy["auto_payout_limit_uzs"]):
                payout_status = "paid"
                approved = candidate
            else:
                payout_status = "manual_review"
                approved = 0

        created_at = now_uz().strftime("%Y-%m-%d %H:%M:%S")
        payout_ref = f"TXN-DEMO-{uuid.uuid4().hex[:8].upper()}" if payout_status == "paid" else ""
        paid_at = created_at if payout_status == "paid" else ""

        with get_db() as conn:
            conn.execute(
                """
                INSERT INTO claims (
                    claim_number, policy_number, holder_phone_norm, incident_date, description,
                    requested_amount_uzs, approved_amount_uzs, evidence_filename, evidence_sha256,
                    ai_damage_visible, ai_matches_policy, ai_risk_score, ai_reason, ai_recommended_uzs,
                    payout_status, payout_ref, masked_card, created_at, paid_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    claim_number, policy["policy_number"], policy["holder_phone_norm"], incident_date, description,
                    int(requested_amount_uzs), int(approved), evidence.filename or "evidence", sha,
                    int(assessment.damage_visible), int(assessment.matches_policy), int(assessment.risk_score),
                    assessment.reason_uz, int(assessment.recommended_amount_uzs),
                    payout_status, payout_ref, masked_card, created_at, paid_at,
                ),
            )
            conn.execute(
                "INSERT OR IGNORE INTO evidence_hashes (sha256, claim_number, created_at) VALUES (?,?,?)",
                (sha, claim_number, created_at),
            )

        receipt_pdf_url, verify_url = _claim_links(request, claim_number)
        return JSONResponse({
            "claim_number": claim_number,
            "policy_number": policy["policy_number"],
            "payout_status": payout_status,
            "approved_amount_uzs": approved,
            "approved_amount_formatted": fmt_uzs(approved),
            "ai_risk_score": assessment.risk_score,
            "ai_reason": assessment.reason_uz,
            "payout_ref": payout_ref,
            "masked_card": masked_card,
            "receipt_pdf_url": receipt_pdf_url,
            "verify_url": verify_url,
            "demo_mode": True,
        })

    @router.get("/claims/{claim_number}/receipt.pdf")
    def download_claim_receipt(claim_number: str, request: Request) -> Response:
        with get_db() as conn:
            row = conn.execute("SELECT * FROM claims WHERE UPPER(claim_number)=UPPER(?)", (claim_number.strip(),)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Da'vo topilmadi")
        claim = dict(row)
        policy = _get_policy(claim["policy_number"]) or {
            "holder_name": "-", "product_name": "-", "policy_number": claim["policy_number"]
        }
        _, verify_url = _claim_links(request, claim["claim_number"])
        return Response(
            content=build_receipt_pdf(claim, policy, verify_url),
            media_type="application/pdf",
            headers={"Content-Disposition": f'inline; filename="{claim["claim_number"]}-chek.pdf"'},
        )

    @router.get("/claims/{claim_number}/verify")
    def verify_claim(claim_number: str) -> HTMLResponse:
        with get_db() as conn:
            row = conn.execute("SELECT * FROM claims WHERE UPPER(claim_number)=UPPER(?)", (claim_number.strip(),)).fetchone()
        if not row:
            return _verify_page("Da'vo topilmadi", "NOT FOUND", "#dc2626", [("Raqam", claim_number)], "Soyabon AI")
        c = dict(row)
        badge_color = "#059669" if c["payout_status"] == "paid" else ("#dc2626" if c["payout_status"] == "rejected" else "#d97706")
        return _verify_page(
            "Soyabon AI — Payout cheki tekshiruvi",
            c["payout_status"].upper(),
            badge_color,
            [
                ("Da'vo raqami", c["claim_number"]),
                ("Polis", c["policy_number"]),
                ("Hodisa sanasi", c["incident_date"]),
                ("Tasdiqlangan summa", fmt_uzs(c["approved_amount_uzs"])),
                ("Karta", c["masked_card"] or "-"),
                ("Tranzaksiya Ref", c["payout_ref"] or "-"),
                ("AI risk balli", f"{c['ai_risk_score']} / 100"),
            ],
            "DEMO / MVP: Simulyatsiya qilingan payout tranzaksiyasi, real pul o'tkazilmagan.",
        )

    app.include_router(router)

    existing_paths = {getattr(r, "path", None) for r in app.routes}
    if "/soyabon" not in existing_paths:
        @app.get("/soyabon", response_class=HTMLResponse)
        def soyabon_demo_page() -> HTMLResponse:
            return HTMLResponse(
                f"<!doctype html><html lang='uz'><head><meta charset='utf-8'>"
                f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
                f"<title>Soyabon AI — 3-5 daqiqada raqamli sug'urta</title></head>"
                f"<body style='margin:0;background:#f1f5f9'>{build_widgets_html(api_prefix)}</body></html>"
            )

    if add_root_health and "/" not in existing_paths:
        @app.get("/", response_class=JSONResponse)
        def root_health() -> dict[str, Any]:
            return {"status": "ok", "service": "Soyabon AI MVP", "demo": "/soyabon", "products": f"{api_prefix}/products"}

        @app.head("/")
        def root_head() -> Response:
            return Response(status_code=200)

    return router


app = FastAPI(title="Soyabon AI MVP")
register_soyabon_mvp(app)
