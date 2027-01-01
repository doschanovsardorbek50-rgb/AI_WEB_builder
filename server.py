import base64
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import threading
import time
import zipfile
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

import studio_engine as eng

load_dotenv(Path(__file__).resolve().parent / ".env", override=False)

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
STATIC_DIR.mkdir(parents=True, exist_ok=True)

SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
SUPABASE_ANON_KEY = (
    os.getenv("SUPABASE_ANON_KEY", "").strip()
    or os.getenv("SUPABASE_PUBLISHABLE_KEY", "").strip()
)
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "").strip()
ADMIN_API_KEY = os.getenv("ADMIN_API_KEY", "").strip()
ADMIN_EMAILS = {
    e.strip().lower() for e in os.getenv("ADMIN_EMAIL", "").split(",") if e.strip()
}
PRIMARY_ADMIN_EMAIL = next(iter(sorted(ADMIN_EMAILS)), "")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
ENV_ADMIN_TG_CHAT_ID = (
    os.getenv("ADMIN_TELEGRAM_CHAT_ID", "").strip()
    or os.getenv("TELEGRAM_CHAT_ID", "").strip()
)
ENV_PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "").strip().rstrip("/")
ENV_TG_WEBHOOK_SECRET = os.getenv("TELEGRAM_WEBHOOK_SECRET", "").strip()
ENABLE_DOCS = os.getenv("ENABLE_DOCS", "").strip().lower() in {"1", "true", "yes"}
SITES_SANDBOX_CSP = os.getenv("SITES_SANDBOX_CSP", "true").strip().lower() not in {"0", "false", "no"}

MAX_IMAGE_BYTES = 4 * 1024 * 1024
MAX_RECEIPT_BYTES = 2 * 1024 * 1024
MAX_IMAGES = 3
MAX_FILE_BYTES = 500_000
MAX_PROJECT_FILES = 40
MAX_BRIEF_BYTES = 16_000
MAX_PENDING_PAYMENTS = 3
MAX_TOTAL_CONTEXT_CHARS = 180_000
VALID_LEAD_STATUSES = {"yangi", "bog'lanildi", "yakunlandi", "bekor qilindi"}
VALID_RECEIPT_MIMES = {"image/jpeg", "image/jpg", "image/png", "image/webp"}
VALID_CHAT_IMAGE_MIMES = {"image/jpeg", "image/jpg", "image/png", "image/webp", "image/gif"}
RETRY_DELAYS_503 = (3, 6)
TASHKENT_TZ = timezone(timedelta(hours=5))

_HOST_RE = re.compile(r"^[a-zA-Z0-9.-]+(?::\d{1,5})?$")
_PAYMENT_ID_RE = re.compile(r"^[0-9a-fA-F-]{1,64}$")

DEFAULT_PLATFORM_SETTINGS: dict[str, Any] = {
    "brand_name": "Yasa AI",
    "card_number": "",
    "card_holder": "",
    "bank_name": "Uzcard / Humo",
    "support_telegram": "",
    "support_email": PRIMARY_ADMIN_EMAIL,
    "admin_telegram_chat_id": ENV_ADMIN_TG_CHAT_ID,
    "plans": {
        "free": {
            "title": "Free",
            "price_uzs": 0,
            "duration_days": 0,
            "max_projects": 1,
            "daily_ai_limit": 10,
            "bonus_projects": 0,
            "ai_credits": 0,
            "type": "subscription",
            "active": True,
            "description": "Sinab ko‘rish va birinchi saytni yaratish uchun",
        },
        "pack_1": {
            "title": "1 ta sayt paketi",
            "price_uzs": 49000,
            "duration_days": 0,
            "max_projects": 0,
            "daily_ai_limit": 0,
            "bonus_projects": 1,
            "ai_credits": 80,
            "type": "pack",
            "active": True,
            "description": "+1 ta sayt va +80 ta muddatsiz AI kredit",
        },
        "start": {
            "title": "Start",
            "price_uzs": 79000,
            "duration_days": 30,
            "max_projects": 5,
            "daily_ai_limit": 40,
            "bonus_projects": 0,
            "ai_credits": 0,
            "type": "subscription",
            "active": True,
            "description": "5 tagacha sayt, kuniga 40 ta AI so‘rov (30 kun)",
        },
        "pro": {
            "title": "Pro",
            "price_uzs": 149000,
            "duration_days": 30,
            "max_projects": 20,
            "daily_ai_limit": 120,
            "bonus_projects": 0,
            "ai_credits": 0,
            "type": "subscription",
            "active": True,
            "description": "20 tagacha sayt, kuniga 120 ta AI so‘rov (30 kun)",
        },
    },
}

app = FastAPI(
    title="Yasa AI",
    docs_url="/docs" if ENABLE_DOCS else None,
    redoc_url="/redoc" if ENABLE_DOCS else None,
    openapi_url="/openapi.json" if ENABLE_DOCS else None,
)

# ---------------- SECURITY HEADERS & SCOPED CORS ---------------- #


@app.middleware("http")
async def security_and_cors_middleware(request: Request, call_next):
    path = request.url.path
    is_lead_submit = (
        request.method in {"POST", "OPTIONS"}
        and path.startswith("/api/leads/")
        and len(path.strip("/").split("/")) == 3
    )

    if is_lead_submit and request.method == "OPTIONS":
        return Response(
            status_code=204,
            headers={
                "Access-Control-Allow-Origin": "*",
                "Access-Control-Allow-Methods": "POST, OPTIONS",
                "Access-Control-Allow-Headers": "Content-Type",
                "Access-Control-Max-Age": "86400",
            },
        )

    response = await call_next(request)

    if path.startswith("/sites/"):
        if SITES_SANDBOX_CSP:
            # Foydalanuvchi saytlari asosiy Studio localStorage/tokenlariga kira olmasligi uchun opaque origin
            response.headers["Content-Security-Policy"] = "sandbox allow-scripts allow-forms allow-popups"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
    else:
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if is_lead_submit:
            response.headers["Access-Control-Allow-Origin"] = "*"

    return response


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

_SETTINGS_CACHE: dict[str, Any] = {"ts": 0.0, "data": None}

# Eslatma: bitta worker (Render standard/free) uchun tezkor in-memory himoya.
# Bir nechta worker/serverga kengayganda Redis yoki Supabase RPC ga ko‘chiriladi.
_GUARD_LOCK = threading.Lock()
_RATE_BUCKETS: dict[str, deque[float]] = defaultdict(deque)
_ACTIVE_CHAT_USERS: set[str] = set()
_ACTIVE_CREATE_USERS: set[str] = set()


# ---------------- GENERAL HELPERS ---------------- #


def _check_rate_limit(bucket_key: str, max_hits: int, window_sec: float) -> bool:
    now_t = time.monotonic()
    with _GUARD_LOCK:
        dq = _RATE_BUCKETS[bucket_key]
        cutoff = now_t - window_sec
        while dq and dq[0] <= cutoff:
            dq.popleft()
        if len(dq) >= max_hits:
            return False
        dq.append(now_t)
        # Xotira o‘sib ketmasligi uchun vaqti-vaqti bilan eski kalitlarni tozalash
        if len(_RATE_BUCKETS) > 5000:
            stale = [k for k, v in _RATE_BUCKETS.items() if not v or v[-1] <= cutoff]
            for k in stale[:1000]:
                _RATE_BUCKETS.pop(k, None)
        return True


def _client_ip(request: Request) -> str:
    cf_ip = (request.headers.get("cf-connecting-ip") or "").strip()
    if cf_ip:
        return cf_ip[:64]
    xff = (request.headers.get("x-forwarded-for") or "").strip()
    if xff:
        return xff.split(",")[0].strip()[:64]
    return (request.client.host if request.client else "unknown")[:64]


def _validate_image_magic(data: bytes, mime: str) -> bool:
    if mime == "image/jpeg":
        return data.startswith(b"\xff\xd8\xff")
    if mime == "image/png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if mime == "image/webp":
        return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    if mime == "image/gif":
        return data.startswith((b"GIF87a", b"GIF89a"))
    return False


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def now_iso() -> str:
    return now_utc().isoformat()


def tashkent_day_start_iso() -> str:
    local_now = datetime.now(TASHKENT_TZ)
    start_local = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
    return start_local.astimezone(timezone.utc).isoformat()


def parse_iso_dt(val: Any) -> datetime | None:
    if not val:
        return None
    s = str(val).strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def public_base_url(request: Request) -> str:
    if ENV_PUBLIC_BASE_URL:
        return ENV_PUBLIC_BASE_URL
    raw_proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "https").split(",")[0].strip().lower()
    proto = raw_proto if raw_proto in {"http", "https"} else "https"
    raw_host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc).split(",")[0].strip()
    if not _HOST_RE.match(raw_host):
        raw_host = request.url.netloc
    if raw_host.endswith(".onrender.com"):
        proto = "https"
    return f"{proto}://{raw_host}".rstrip("/")


def lead_url_for_request(request: Request, slug: str) -> str:
    return f"{public_base_url(request)}/api/leads/{slug}"


def telegram_webhook_secret() -> str:
    if ENV_TG_WEBHOOK_SECRET:
        return ENV_TG_WEBHOOK_SECRET
    seed = f"{TELEGRAM_BOT_TOKEN}:{SUPABASE_SERVICE_ROLE_KEY[:24] or 'yasa-ai-secret'}"
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:48]


def _esc_html(s: Any) -> str:
    return str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _fmt_uzs(n: Any) -> str:
    try:
        return f"{int(n):,}".replace(",", " ") + " so‘m"
    except Exception:
        return f"{n} so‘m"


def _make_order_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "YASA-" + "".join(secrets.choice(alphabet) for _ in range(6))


def _decode_receipt_image(data_b64: str, mime_type: str = "") -> tuple[bytes, str, str] | None:
    raw = (data_b64 or "").strip()
    if not raw:
        return None
    mime = (mime_type or "").strip().lower()
    if raw.startswith("data:") and "," in raw:
        head, raw = raw.split(",", 1)
        m = re.match(r"^data:([^;]+);base64", head, flags=re.I)
        if m:
            mime = m.group(1).strip().lower()
    if mime == "image/jpg":
        mime = "image/jpeg"
    if mime not in VALID_RECEIPT_MIMES:
        raise HTTPException(
            status_code=400,
            detail="Chek rasmi faqat JPG, PNG yoki WEBP formatida bo‘lishi kerak.",
        )
    try:
        data = base64.b64decode(raw, validate=True)
    except Exception:
        raise HTTPException(status_code=400, detail="Chek rasmi o‘qilmadi.")
    if not data:
        return None
    if len(data) > MAX_RECEIPT_BYTES:
        raise HTTPException(status_code=400, detail="Chek rasmi hajmi 2 MB dan oshmasligi kerak.")
    if not _validate_image_magic(data, mime):
        raise HTTPException(status_code=400, detail="Yuklangan fayl haqiqiy JPG/PNG/WEBP rasm emas.")
    clean_b64 = base64.b64encode(data).decode("ascii")
    return data, mime, f"data:{mime};base64,{clean_b64}"


# ---------------- SUPABASE REST HELPERS ---------------- #


def _sb_headers(prefer: str = "") -> dict[str, str]:
    if not SUPABASE_URL or not SUPABASE_SERVICE_ROLE_KEY:
        raise HTTPException(
            status_code=500,
            detail="Serverda Supabase sozlanmagan.",
        )
    h = {
        "apikey": SUPABASE_SERVICE_ROLE_KEY,
        "Authorization": f"Bearer {SUPABASE_SERVICE_ROLE_KEY}",
        "Content-Type": "application/json",
    }
    if prefer:
        h["Prefer"] = prefer
    return h


def _sb_url(path: str) -> str:
    return f"{SUPABASE_URL}/rest/v1/{path.lstrip('/')}"


def _sb_req(
    method: str,
    path: str,
    *,
    json_body: Any = None,
    prefer: str = "",
    timeout: float = 25.0,
) -> Any:
    with httpx.Client(timeout=timeout) as client:
        resp = client.request(
            method,
            _sb_url(path),
            json=json_body,
            headers=_sb_headers(prefer),
        )
    if resp.status_code >= 400:
        print(f"[Supabase ERROR] {method} {path.split('?')[0]} -> {resp.status_code}: {resp.text[:400]}")
        raise HTTPException(
            status_code=502,
            detail=f"Ma’lumotlar bazasi xatosi ({resp.status_code}). Birozdan so‘ng qayta urinib ko‘ring.",
        )
    if not resp.text.strip():
        return None
    return resp.json()


def _sb_count(path: str) -> int:
    with httpx.Client(timeout=15.0) as client:
        resp = client.get(_sb_url(path), headers=_sb_headers("count=exact"))
    if resp.status_code >= 400:
        return 0
    cr = resp.headers.get("content-range", "")
    if "/" in cr:
        tail = cr.split("/", 1)[1].strip()
        if tail.isdigit():
            return int(tail)
    try:
        data = resp.json()
        return len(data) if isinstance(data, list) else 0
    except Exception:
        return 0


# ---------------- PLATFORM SETTINGS ---------------- #


def _deep_merge_settings(stored: dict[str, Any] | None) -> dict[str, Any]:
    out = json.loads(json.dumps(DEFAULT_PLATFORM_SETTINGS))
    if isinstance(stored, dict):
        for k, v in stored.items():
            if k == "plans" and isinstance(v, dict):
                for pk, pv in v.items():
                    if isinstance(pv, dict):
                        base = dict(out["plans"].get(pk, {}))
                        base.update(pv)
                        out["plans"][pk] = base
            elif v is not None:
                out[k] = v
    if not str(out.get("admin_telegram_chat_id") or "").strip() and ENV_ADMIN_TG_CHAT_ID:
        out["admin_telegram_chat_id"] = ENV_ADMIN_TG_CHAT_ID
    if not str(out.get("support_email") or "").strip() and PRIMARY_ADMIN_EMAIL:
        out["support_email"] = PRIMARY_ADMIN_EMAIL
    return out


def get_platform_settings(force_refresh: bool = False) -> dict[str, Any]:
    now_t = time.time()
    if not force_refresh and _SETTINGS_CACHE["data"] is not None and now_t - _SETTINGS_CACHE["ts"] < 30:
        return _SETTINGS_CACHE["data"]
    stored = None
    try:
        rows = _sb_req("GET", "app_settings?key=eq.platform&select=value&limit=1")
        if isinstance(rows, list) and rows and isinstance(rows[0].get("value"), dict):
            stored = rows[0]["value"]
    except HTTPException:
        stored = None
    merged = _deep_merge_settings(stored)
    _SETTINGS_CACHE["ts"] = now_t
    _SETTINGS_CACHE["data"] = merged
    return merged


def save_platform_settings(value: dict[str, Any]) -> dict[str, Any]:
    merged = _deep_merge_settings(value)
    _sb_req(
        "POST",
        "app_settings?on_conflict=key",
        json_body=[{"key": "platform", "value": merged, "updated_at": now_iso()}],
        prefer="resolution=merge-duplicates,return=minimal",
    )
    _SETTINGS_CACHE["ts"] = time.time()
    _SETTINGS_CACHE["data"] = merged
    return merged


# ---------------- AUTH, PROFILES & QUOTAS ---------------- #


def _supabase_user_from_token(token: str) -> dict[str, Any]:
    if not SUPABASE_URL:
        raise HTTPException(status_code=500, detail="SUPABASE_URL sozlanmagan.")
    apikey = SUPABASE_ANON_KEY or SUPABASE_SERVICE_ROLE_KEY
    with httpx.Client(timeout=15.0) as client:
        resp = client.get(
            f"{SUPABASE_URL}/auth/v1/user",
            headers={
                "apikey": apikey,
                "Authorization": f"Bearer {token}",
            },
        )
    if resp.status_code != 200:
        raise HTTPException(status_code=401, detail="Sessiya tugagan. Qaytadan kiring.")
    data = resp.json()
    if not data or not data.get("id"):
        raise HTTPException(status_code=401, detail="Foydalanuvchi aniqlanmadi.")
    return data


def _get_or_create_profile(auth_user: dict[str, Any]) -> dict[str, Any]:
    uid = str(auth_user["id"])
    email = str(auth_user.get("email") or "").strip().lower()
    meta = auth_user.get("user_metadata") or {}
    full_name = str(meta.get("full_name") or meta.get("name") or (email.split("@")[0] if email else "Foydalanuvchi")).strip()[:120]
    avatar_url = str(meta.get("avatar_url") or meta.get("picture") or "").strip()[:500]
    should_admin = bool(email and email in ADMIN_EMAILS)

    rows = _sb_req("GET", f"profiles?id=eq.{quote(uid, safe='')}&select=*&limit=1")
    if isinstance(rows, list) and rows:
        prof = rows[0]
        patch: dict[str, Any] = {}
        if should_admin and prof.get("role") != "admin":
            patch["role"] = "admin"
        if email and not prof.get("email"):
            patch["email"] = email
        if full_name and not prof.get("full_name"):
            patch["full_name"] = full_name
        if avatar_url and not prof.get("avatar_url"):
            patch["avatar_url"] = avatar_url
        if patch:
            patch["updated_at"] = now_iso()
            try:
                _sb_req("PATCH", f"profiles?id=eq.{quote(uid, safe='')}", json_body=patch, prefer="return=minimal")
                prof.update(patch)
            except HTTPException:
                pass
        return prof

    settings = get_platform_settings()
    free_cfg = settings["plans"].get("free", DEFAULT_PLATFORM_SETTINGS["plans"]["free"])
    payload = {
        "id": uid,
        "email": email,
        "full_name": full_name,
        "avatar_url": avatar_url,
        "role": "admin" if should_admin else "user",
        "plan": "free",
        "max_projects": int(free_cfg.get("max_projects", 1)),
        "daily_ai_limit": int(free_cfg.get("daily_ai_limit", 10)),
        "is_blocked": False,
        "updated_at": now_iso(),
    }
    try:
        created = _sb_req(
            "POST",
            "profiles?on_conflict=id",
            json_body=[payload],
            prefer="resolution=merge-duplicates,return=representation",
        )
        if isinstance(created, list) and created:
            return created[0]
    except HTTPException:
        minimal = {
            "id": uid,
            "email": email,
            "full_name": full_name,
            "role": "admin" if should_admin else "user",
            "plan": "free",
        }
        created = _sb_req(
            "POST",
            "profiles?on_conflict=id",
            json_body=[minimal],
            prefer="resolution=merge-duplicates,return=representation",
        )
        if isinstance(created, list) and created:
            return created[0]
    return payload


def compute_entitlements(profile: dict[str, Any], settings: dict[str, Any] | None = None) -> dict[str, Any]:
    s = settings or get_platform_settings()
    plans = s.get("plans") or DEFAULT_PLATFORM_SETTINGS["plans"]
    role = str(profile.get("role") or "user").lower()
    is_admin = role == "admin"

    raw_plan = str(profile.get("plan") or "free").lower()
    exp_dt = parse_iso_dt(profile.get("plan_expires_at"))
    plan_expired = False
    eff_plan = raw_plan if raw_plan in plans else "free"

    if eff_plan != "free" and exp_dt and exp_dt < now_utc():
        eff_plan = "free"
        plan_expired = True

    p_cfg = plans.get(eff_plan) or plans.get("free") or DEFAULT_PLATFORM_SETTINGS["plans"]["free"]
    bonus_projects = int(profile.get("bonus_projects") or 0)
    ai_credits = int(profile.get("ai_credits") or 0)

    if is_admin:
        max_projects = 9999
        daily_ai_limit = 99999
    else:
        base_max = int(p_cfg.get("max_projects", 1))
        max_projects = max(1, base_max + max(0, bonus_projects))
        daily_ai_limit = max(0, int(p_cfg.get("daily_ai_limit", 10)))

    return {
        "role": role,
        "is_admin": is_admin,
        "raw_plan": raw_plan,
        "effective_plan": eff_plan,
        "plan_title": "Admin" if is_admin else str(p_cfg.get("title") or eff_plan.upper()),
        "plan_expires_at": profile.get("plan_expires_at"),
        "plan_expired": plan_expired,
        "bonus_projects": bonus_projects,
        "ai_credits": ai_credits,
        "max_projects": max_projects,
        "daily_ai_limit": daily_ai_limit,
    }


def count_user_projects(user_id: str) -> int:
    return _sb_count(f"projects?owner_id=eq.{quote(user_id, safe='')}&select=slug")


def count_user_ai_today(user_id: str) -> int:
    since = quote(tashkent_day_start_iso(), safe="")
    return _sb_count(f"usage_logs?user_id=eq.{quote(user_id, safe='')}&created_at=gte.{since}&select=id")


def log_ai_usage(user_id: str | None, slug: str, model_name: str):
    if not user_id:
        return
    try:
        _sb_req(
            "POST",
            "usage_logs",
            json_body={
                "user_id": user_id,
                "project_slug": slug,
                "model": model_name,
                "action": "chat_generate",
                "created_at": now_iso(),
            },
            prefer="return=minimal",
        )
    except HTTPException:
        try:
            _sb_req(
                "POST",
                "usage_logs",
                json_body={"user_id": user_id, "created_at": now_iso()},
                prefer="return=minimal",
            )
        except Exception:
            pass


def consume_one_ai_credit(user_id: str | None):
    if not user_id:
        return
    q_uid = quote(user_id, safe="")
    for _ in range(3):
        try:
            rows = _sb_req("GET", f"profiles?id=eq.{q_uid}&select=ai_credits&limit=1")
            if not isinstance(rows, list) or not rows:
                return
            cur = int(rows[0].get("ai_credits") or 0)
            if cur <= 0:
                return
            updated = _sb_req(
                "PATCH",
                f"profiles?id=eq.{q_uid}&ai_credits=eq.{cur}",
                json_body={"ai_credits": cur - 1, "updated_at": now_iso()},
                prefer="return=representation",
            )
            if isinstance(updated, list) and updated:
                return
        except Exception:
            return


def get_current_user(
    authorization: str | None = Header(default=None),
    x_admin_key: str | None = Header(default=None),
) -> dict[str, Any]:
    auth_header = (authorization or "").strip()
    if auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
        if not token:
            raise HTTPException(status_code=401, detail="Token bo‘sh.")
        auth_user = _supabase_user_from_token(token)
        profile = _get_or_create_profile(auth_user)
        ent = compute_entitlements(profile)
        if profile.get("is_blocked") and not ent["is_admin"]:
            raise HTTPException(status_code=403, detail="Akkountingiz admin tomonidan bloklangan.")
        return {
            "id": str(profile["id"]),
            "email": str(profile.get("email") or auth_user.get("email") or ""),
            "full_name": str(profile.get("full_name") or ""),
            "avatar_url": str(profile.get("avatar_url") or ""),
            "profile": profile,
            "auth_mode": "supabase",
            **ent,
        }

    # Zaxira: faqat ADMIN_API_KEY sozlangan bo‘lsa ishlaydi
    provided_key = (x_admin_key or "").strip()
    if ADMIN_API_KEY and provided_key and hmac.compare_digest(provided_key, ADMIN_API_KEY):
        synth_profile = {
            "id": None,
            "email": PRIMARY_ADMIN_EMAIL or "admin@yasa.ai",
            "full_name": "Admin",
            "role": "admin",
            "plan": "pro",
            "bonus_projects": 0,
            "ai_credits": 0,
            "is_blocked": False,
        }
        return {
            "id": None,
            "email": synth_profile["email"],
            "full_name": "Admin",
            "avatar_url": "",
            "profile": synth_profile,
            "auth_mode": "api_key",
            **compute_entitlements(synth_profile),
        }

    raise HTTPException(status_code=401, detail="Davom etish uchun Yasa AI akkauntingizga kiring.")


def require_admin(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if not user.get("is_admin"):
        raise HTTPException(status_code=403, detail="Bu bo‘lim faqat Admin uchun.")
    return user


# ---------------- PROJECT & DB HELPERS ---------------- #


def get_project_row(slug: str) -> dict[str, Any] | None:
    rows = _sb_req(
        "GET",
        f"projects?slug=eq.{quote(slug, safe='')}&select=*&limit=1",
    )
    if isinstance(rows, list) and rows:
        return rows[0]
    return None


def require_project_access(slug: str, user: dict[str, Any]) -> dict[str, Any]:
    project = get_project_row(slug)
    if not project:
        raise HTTPException(status_code=404, detail="Loyiha topilmadi.")
    if not user.get("is_admin"):
        if str(project.get("owner_id") or "") != str(user.get("id") or ""):
            raise HTTPException(status_code=403, detail="Bu loyihaga kirish huquqingiz yo‘q.")
        if project.get("is_active") is False:
            reason = str(project.get("disabled_reason") or "").strip()
            msg = "Bu loyiha admin tomonidan vaqtincha to‘xtatilgan."
            if reason:
                msg += f" Sabab: {reason}"
            raise HTTPException(status_code=403, detail=msg)
    return project


def get_project_files_map(slug: str) -> dict[str, str]:
    rows = _sb_req(
        "GET",
        f"project_files?project_slug=eq.{quote(slug, safe='')}&select=file_path,content&order=file_path.asc",
    )
    out: dict[str, str] = {}
    if isinstance(rows, list):
        for r in rows:
            p = str(r.get("file_path") or "").strip()
            if p:
                out[p] = str(r.get("content") or "")
    return out


def upsert_project_files(slug: str, files: dict[str, str]):
    if not files:
        return
    stamp = now_iso()
    payload = [
        {"project_slug": slug, "file_path": path, "content": content, "updated_at": stamp}
        for path, content in files.items()
    ]
    _sb_req(
        "POST",
        "project_files?on_conflict=project_slug,file_path",
        json_body=payload,
        prefer="resolution=merge-duplicates,return=minimal",
    )


def delete_project_file_db(slug: str, file_path: str):
    _sb_req(
        "DELETE",
        f"project_files?project_slug=eq.{quote(slug, safe='')}&file_path=eq.{quote(file_path, safe='')}",
    )


def save_version_snapshot(slug: str, label: str, files: dict[str, str]) -> dict[str, Any] | None:
    if not files:
        return None
    rows = _sb_req(
        "POST",
        "project_versions",
        json_body={
            "project_slug": slug,
            "label": (label or "AI yangilanish")[:120],
            "files_snapshot": files,
        },
        prefer="return=representation",
    )
    return rows[0] if isinstance(rows, list) and rows else None


def list_versions_meta(slug: str, limit: int = 30) -> list[dict[str, Any]]:
    rows = _sb_req(
        "GET",
        f"project_versions?project_slug=eq.{quote(slug, safe='')}&select=id,label,created_at&order=created_at.desc&limit={limit}",
    )
    return rows if isinstance(rows, list) else []


def list_messages(slug: str, limit: int = 80) -> list[dict[str, Any]]:
    rows = _sb_req(
        "GET",
        f"studio_messages?project_slug=eq.{quote(slug, safe='')}&select=id,role,content,changed_files,created_at&order=created_at.asc&limit={limit}",
    )
    return rows if isinstance(rows, list) else []


def save_message(slug: str, role: str, content: str, changed_files: list[str] | None = None):
    _sb_req(
        "POST",
        "studio_messages",
        json_body={
            "project_slug": slug,
            "role": role,
            "content": content,
            "changed_files": changed_files or [],
        },
        prefer="return=minimal",
    )


def sync_project_record(
    slug: str,
    *,
    name: str | None = None,
    telegram_chat_id: str | None = None,
    live_brief: dict[str, Any] | None = None,
    files: dict[str, str] | None = None,
):
    patch: dict[str, Any] = {"updated_at": now_iso()}
    if name is not None and name.strip():
        patch["name"] = name.strip()[:120]
    if telegram_chat_id is not None:
        patch["telegram_chat_id"] = telegram_chat_id.strip()[:40] or None
    if live_brief is not None:
        patch["live_brief"] = live_brief
    if files is not None:
        patch["is_multifile"] = len(files) > 1 or bool(files)
        if "index.html" in files:
            patch["html_code"] = files["index.html"]
    _sb_req(
        "PATCH",
        f"projects?slug=eq.{quote(slug, safe='')}",
        json_body=patch,
        prefer="return=minimal",
    )


def load_effective_files(slug: str, project: dict[str, Any]) -> tuple[dict[str, str], bool]:
    files = get_project_files_map(slug)
    if files:
        return files, False
    legacy_html = str(project.get("html_code") or "").strip()
    if legacy_html:
        return {"index.html": legacy_html}, True
    return {}, False


def make_unique_slug(desired: str) -> str:
    base = eng.make_slug(desired)
    candidate = base
    for n in range(2, 50):
        if not get_project_row(candidate):
            return candidate
        candidate = f"{base[:42]}-{n}"
    return f"{base[:36]}-{int(time.time())}"


# ---------------- TELEGRAM HELPERS ---------------- #


def _tg_call(method: str, *, json_body: dict[str, Any] | None = None, data: dict[str, Any] | None = None, files: Any = None) -> dict[str, Any]:
    if not TELEGRAM_BOT_TOKEN:
        return {"ok": False, "description": "TELEGRAM_BOT_TOKEN sozlanmagan"}
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/{method}"
    try:
        with httpx.Client(timeout=20.0) as client:
            resp = client.post(url, json=json_body, data=data, files=files)
        return resp.json()
    except Exception as exc:
        return {"ok": False, "description": str(exc)}


def send_telegram_lead_alert(chat_id: str, project_name: str, slug: str, customer: str, phone: str, note: str):
    if not TELEGRAM_BOT_TOKEN or not chat_id:
        return
    text = (
        f"📩 <b>Yangi ariza — {_esc_html(project_name)}</b>\n"
        f"🌐 Sayt: <code>{_esc_html(slug)}</code>\n\n"
        f"👤 Ism: <b>{_esc_html(customer)}</b>\n"
        f"📞 Telefon: <code>{_esc_html(phone)}</code>\n"
    )
    if note.strip():
        text += f"📝 Izoh:\n{_esc_html(note.strip()[:2000])}\n"
    _tg_call(
        "sendMessage",
        json_body={
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        },
    )


def send_telegram_payment_alert(
    payment: dict[str, Any],
    user_email: str,
    plan_title: str,
    receipt_bytes: bytes | None = None,
    receipt_mime: str = "image/jpeg",
) -> bool:
    settings = get_platform_settings()
    chat_id = str(settings.get("admin_telegram_chat_id") or ENV_ADMIN_TG_CHAT_ID or "").strip()
    if not TELEGRAM_BOT_TOKEN or not chat_id:
        return False

    pid = payment["id"]
    caption = (
        f"💳 <b>Yangi to‘lov — Yasa AI</b>\n"
        f"🧾 Buyurtma: <code>{_esc_html(payment.get('order_code'))}</code>\n"
        f"👤 Foydalanuvchi: <code>{_esc_html(user_email)}</code>\n"
        f"📦 Tarif: <b>{_esc_html(plan_title)}</b>\n"
        f"💰 Summa: <b>{_esc_html(_fmt_uzs(payment.get('amount_uzs')))}</b>\n"
    )
    note = str(payment.get("receipt_note") or "").strip()
    if note:
        caption += f"📝 Izoh: {_esc_html(note[:300])}\n"

    markup = {
        "inline_keyboard": [
            [
                {"text": "✅ Tasdiqlash", "callback_data": f"pay_ok:{pid}"},
                {"text": "❌ Rad etish", "callback_data": f"pay_no:{pid}"},
            ]
        ]
    }

    if receipt_bytes:
        ext = "png" if "png" in receipt_mime else "webp" if "webp" in receipt_mime else "jpg"
        res = _tg_call(
            "sendPhoto",
            data={
                "chat_id": chat_id,
                "caption": caption[:1000],
                "parse_mode": "HTML",
                "reply_markup": json.dumps(markup),
            },
            files={"photo": (f"{payment.get('order_code', 'chek')}.{ext}", receipt_bytes, receipt_mime)},
        )
    else:
        res = _tg_call(
            "sendMessage",
            json_body={
                "chat_id": chat_id,
                "text": caption + "\n<i>(Chek rasmi yuklanmagan)</i>",
                "parse_mode": "HTML",
                "reply_markup": markup,
            },
        )
    return bool(res.get("ok"))


# ---------------- PAYMENT APPROVAL ENGINE ---------------- #


def approve_payment_record(payment_id: int | str, admin_note: str = "") -> tuple[bool, str, dict[str, Any] | None]:
    # Atomik tekshiruv: faqat 'pending' holatdagi to‘lov 1 marta tasdiqlanadi
    rows = _sb_req(
        "PATCH",
        f"payments?id=eq.{quote(str(payment_id), safe='')}&status=eq.pending",
        json_body={
            "status": "paid",
            "admin_note": (admin_note or "Tasdiqlandi")[:500],
            "approved_at": now_iso(),
        },
        prefer="return=representation",
    )
    if not isinstance(rows, list) or not rows:
        return False, "Bu to‘lov allaqachon ko‘rib chiqilgan yoki topilmadi.", None

    payment = rows[0]
    uid = str(payment["user_id"])
    item_code = str(payment["item_code"])
    settings = get_platform_settings(force_refresh=True)
    plan_cfg = (settings.get("plans") or {}).get(item_code) or DEFAULT_PLATFORM_SETTINGS["plans"].get(item_code) or {}

    prof_rows = _sb_req("GET", f"profiles?id=eq.{quote(uid, safe='')}&select=*&limit=1")
    if not isinstance(prof_rows, list) or not prof_rows:
        return True, "To‘lov tasdiqlandi, lekin profil topilmadi.", payment
    prof = prof_rows[0]

    patch: dict[str, Any] = {"updated_at": now_iso()}
    bonus_add = int(plan_cfg.get("bonus_projects") or 0)
    credits_add = int(plan_cfg.get("ai_credits") or 0)

    if str(payment.get("item_type")) == "pack":
        patch["bonus_projects"] = int(prof.get("bonus_projects") or 0) + max(0, bonus_add)
        patch["ai_credits"] = int(prof.get("ai_credits") or 0) + max(0, credits_add)
    else:
        days = int(plan_cfg.get("duration_days") or 30)
        cur_exp = parse_iso_dt(prof.get("plan_expires_at"))
        base_dt = cur_exp if (prof.get("plan") == item_code and cur_exp and cur_exp > now_utc()) else now_utc()
        patch["plan"] = item_code
        patch["max_projects"] = int(plan_cfg.get("max_projects") or 1)
        patch["daily_ai_limit"] = int(plan_cfg.get("daily_ai_limit") or 10)
        patch["plan_expires_at"] = (base_dt + timedelta(days=max(1, days))).isoformat()
        if bonus_add:
            patch["bonus_projects"] = int(prof.get("bonus_projects") or 0) + bonus_add
        if credits_add:
            patch["ai_credits"] = int(prof.get("ai_credits") or 0) + credits_add

    try:
        _sb_req("PATCH", f"profiles?id=eq.{quote(uid, safe='')}", json_body=patch, prefer="return=minimal")
    except Exception:
        # Profil yangilanmay qolsa, foydalanuvchi pulini yo‘qotmasligi uchun pending holatiga qaytaramiz
        try:
            _sb_req(
                "PATCH",
                f"payments?id=eq.{quote(str(payment_id), safe='')}",
                json_body={
                    "status": "pending",
                    "approved_at": None,
                    "admin_note": "Profil yangilashda xato yuz berdi — qayta tasdiqlang",
                },
                prefer="return=minimal",
            )
        except Exception:
            pass
        raise

    return True, "To‘lov tasdiqlandi va tarif/limit foydalanuvchiga ochildi.", payment


def reject_payment_record(payment_id: int | str, admin_note: str = "") -> tuple[bool, str, dict[str, Any] | None]:
    rows = _sb_req(
        "PATCH",
        f"payments?id=eq.{quote(str(payment_id), safe='')}&status=eq.pending",
        json_body={
            "status": "rejected",
            "admin_note": (admin_note or "Rad etildi")[:500],
        },
        prefer="return=representation",
    )
    if not isinstance(rows, list) or not rows:
        return False, "Bu to‘lov allaqachon ko‘rib chiqilgan yoki topilmadi.", None
    return True, "To‘lov rad etildi.", rows[0]


# ---------------- PYDANTIC MODELS ---------------- #


class CreateProjectIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    slug: str | None = None
    telegram_chat_id: str | None = None


class UpdateProjectIn(BaseModel):
    name: str | None = None
    telegram_chat_id: str | None = None
    live_brief: dict[str, Any] | None = None


class SaveFileIn(BaseModel):
    file_path: str
    content: str
    create_snapshot: bool = False


class DeleteFileIn(BaseModel):
    file_path: str


class PreviewIn(BaseModel):
    active_page: str = "index.html"
    draft_files: dict[str, str] | None = None


class ImageIn(BaseModel):
    mime_type: str = "image/png"
    data_b64: str


class ChatIn(BaseModel):
    message: str = ""
    images: list[ImageIn] = Field(default_factory=list)
    selected_element: dict[str, Any] | None = None
    runtime_error: dict[str, Any] | None = None
    active_page: str = "index.html"
    force_build: bool = False


class LeadIn(BaseModel):
    customer_name: str
    phone: str
    note: str = ""


class LeadStatusIn(BaseModel):
    status: str


class PaymentCreateIn(BaseModel):
    item_code: str
    receipt_note: str = ""
    receipt_mime_type: str = ""
    receipt_data_b64: str = ""


class AdminPaymentActionIn(BaseModel):
    admin_note: str = ""


class AdminUserUpdateIn(BaseModel):
    role: str | None = None
    plan: str | None = None
    plan_expires_at: str | None = None
    bonus_projects: int | None = None
    ai_credits: int | None = None
    is_blocked: bool | None = None


class AdminProjectUpdateIn(BaseModel):
    name: str | None = None
    owner_id: str | None = None
    is_active: bool | None = None
    disabled_reason: str | None = None


class AdminSettingsIn(BaseModel):
    brand_name: str | None = None
    card_number: str | None = None
    card_holder: str | None = None
    bank_name: str | None = None
    support_telegram: str | None = None
    support_email: str | None = None
    admin_telegram_chat_id: str | None = None
    plans: dict[str, Any] | None = None


# ---------------- LEGAL HTML PAGES (GOOGLE OAUTH) ---------------- #


def _legal_page(title: str, body_html: str, settings: dict[str, Any]) -> HTMLResponse:
    brand = _esc_html(settings.get("brand_name") or "Yasa AI")
    email = _esc_html(settings.get("support_email") or PRIMARY_ADMIN_EMAIL or "support@yasa.ai")
    html = f"""<!DOCTYPE html>
<html lang="uz">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>{_esc_html(title)} — {brand}</title>
<style>
  body {{ margin:0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; background:#060913; color:#e2e8f0; line-height:1.7; }}
  .wrap {{ max-width:780px; margin:0 auto; padding:40px 20px 64px; }}
  a {{ color:#7dd3fc; }}
  .card {{ background:#0b1020; border:1px solid rgba(148,163,184,0.18); border-radius:16px; padding:28px; }}
  h1 {{ margin-top:0; color:#fff; font-size:1.7rem; }}
  h2 {{ color:#fff; font-size:1.12rem; margin-top:24px; }}
  .muted {{ color:#94a3b8; font-size:0.9rem; }}
</style>
</head>
<body>
  <div class="wrap">
    <p><a href="/">← {brand} sahifasiga qaytish</a></p>
    <div class="card">
      <h1>{_esc_html(title)}</h1>
      <p class="muted">Oxirgi yangilanish: 2026-yil · {brand}</p>
      {body_html}
      <h2>Aloqa</h2>
      <p>Savollar yoki ma’lumotlarni o‘chirish bo‘yicha murojaat uchun: <a href="mailto:{email}">{email}</a></p>
    </div>
  </div>
</body>
</html>"""
    return HTMLResponse(html)


@app.get("/privacy")
def privacy_page():
    s = get_platform_settings()
    body = """
    <p>Ushbu maxfiylik siyosati <strong>Yasa AI</strong> veb-platformasidan foydalanganingizda qanday ma’lumotlar qayta ishlanishini tushuntiradi.</p>
    <h2>1. Qaysi ma’lumotlar yig‘iladi</h2>
    <ul>
      <li>Ro‘yxatdan o‘tishda: Google yoki email orqali kirilganda email manzil, ism va profil rasmi havolasi.</li>
      <li>Loyiha ma’lumotlari: yaratgan saytlaringiz kodi, chat yozishmalari, versiyalar va siz kiritgan arizalar.</li>
      <li>To‘lov so‘rovlari: tarif buyurtma kodi, summa va ixtiyoriy yuklangan to‘lov cheki rasmi.</li>
    </ul>
    <h2>2. Ma’lumotlardan foydalanish maqsadi</h2>
    <p>Ma’lumotlar faqat akkauntingizga kirish, saytlaringizni saqlash, AI orqali kod yaratish, limit va to‘lovlarni tasdiqlash hamda texnik yordam ko‘rsatish uchun ishlatiladi. Ma’lumotlaringiz uchinchi shaxslarga sotilmaydi.</p>
    <h2>3. Xavfsizlik va saqlash</h2>
    <p>Foydalanuvchi autentifikatsiyasi va ma’lumotlar bazasi himoyalangan Supabase infratuzilmasida saqlanadi. Parollar bizning serverda ochiq ko‘rinishda saqlanmaydi.</p>
    <h2>4. Ma’lumotlarni o‘chirish huquqi</h2>
    <p>Istalgan payt o‘z loyihalaringizni tizimdan o‘chirishingiz yoki akkaunt ma’lumotlaringizni to‘liq o‘chirishni qo‘llab-quvvatlash pochtasiga yozib so‘rashingiz mumkin.</p>
    """
    return _legal_page("Maxfiylik siyosati", body, s)


@app.get("/terms")
def terms_page():
    s = get_platform_settings()
    body = """
    <p><strong>Yasa AI</strong> platformasidan foydalanish orqali siz quyidagi shartlarga rozilik bildirasiz.</p>
    <h2>1. Xizmatdan foydalanish</h2>
    <p>Yasa AI sun’iy intellekt yordamida veb-saytlar yaratish va tahrirlash imkonini beradi. Platformadan faqat qonuniy maqsadlarda foydalanish shart.</p>
    <h2>2. Taqiqlangan kontent</h2>
    <p>Firibgarlik, zararli kod, noqonuniy mahsulotlar, spam yoki boshqalar huquqlarini buzadigan saytlar yaratish taqiqlanadi. Qoidabuzar loyihalar va akkauntlar ogohlantirishsiz to‘xtatilishi mumkin.</p>
    <h2>3. Tariflar, limitlar va to‘lovlar</h2>
    <p>Har bir tarifda kunlik AI so‘rov va saytlar soni chegaralangan. Pullik paket va oylik obunalar to‘lov tasdiqlangach faollashtiriladi. Oylik obuna tugagach akkaunt avtomatik ravishda bepul tarif limitiga o‘tadi, saqlangan saytlar esa o‘chirilmaydi.</p>
    <h2>4. AI natijalari uchun javobgarlik</h2>
    <p>AI yaratgan kod va matnlarni ommaga e’lon qilishdan oldin tekshirish foydalanuvchining zimmasidadir.</p>
    """
    return _legal_page("Foydalanish shartlari", body, s)


# ---------------- PUBLIC ROUTES ---------------- #


@app.get("/api/health")
def health():
    # Ichki model nomlari va env flaglar tashqariga ochilmaydi (Admin -> Umumiy da ko‘rinadi)
    return {"ok": True, "service": "Yasa AI"}


@app.get("/api/config")
def public_config(request: Request):
    s = get_platform_settings()
    return {
        "brand_name": s.get("brand_name") or "Yasa AI",
        "supabase_url": SUPABASE_URL,
        "supabase_anon_key": SUPABASE_ANON_KEY,
        "site_url": public_base_url(request),
        "support_email": s.get("support_email") or "",
        "support_telegram": s.get("support_telegram") or "",
        "auth_enabled": bool(SUPABASE_URL and SUPABASE_ANON_KEY),
        "payment_configured": bool(str(s.get("card_number") or "").strip()),
        "legacy_key_enabled": bool(ADMIN_API_KEY),
    }


@app.get("/api/plans")
def public_plans():
    s = get_platform_settings()
    plans_out = []
    for code, cfg in (s.get("plans") or {}).items():
        if not isinstance(cfg, dict) or not cfg.get("active", True):
            continue
        plans_out.append({"code": code, **cfg})
    return {
        "brand_name": s.get("brand_name") or "Yasa AI",
        "plans": plans_out,
        "payment": {
            "card_number": s.get("card_number") or "",
            "card_holder": s.get("card_holder") or "",
            "bank_name": s.get("bank_name") or "Uzcard / Humo",
            "support_telegram": s.get("support_telegram") or "",
            "configured": bool(str(s.get("card_number") or "").strip()),
        },
    }


@app.get("/")
def serve_studio():
    index_file = STATIC_DIR / "index.html"
    if not index_file.exists():
        return HTMLResponse(
            "<h2>Yasa AI backend ishlayapti!</h2><p>Endi <code>static/</code> fayllarini joylang.</p>",
            status_code=200,
        )
    return FileResponse(str(index_file), media_type="text/html; charset=utf-8")


@app.get("/sites/{slug}")
def serve_published_site_root(slug: str, request: Request):
    project = get_project_row(slug)
    if not project:
        return HTMLResponse("<h2>Sayt topilmadi</h2>", status_code=404)
    if project.get("is_active") is False:
        reason = _esc_html(project.get("disabled_reason") or "")
        return HTMLResponse(
            f"<h2>Bu sayt vaqtincha to‘xtatilgan</h2><p>{reason}</p>",
            status_code=403,
        )
    files, migrated = load_effective_files(slug, project)
    lead_url = lead_url_for_request(request, slug)
    if migrated or ("index.html" in files and len(files) == 1):
        raw_html = files.get("index.html", "")
        if not raw_html.strip():
            return HTMLResponse("<h2>Bu loyiha hali yaratilmagan.</h2>", status_code=404)
        return HTMLResponse(eng.render_published_page({"index.html": raw_html}, slug, "index.html", lead_url))
    if "index.html" not in files:
        return HTMLResponse("<h2>index.html topilmadi.</h2>", status_code=404)
    return HTMLResponse(eng.render_published_page(files, slug, "index.html", lead_url))


@app.get("/sites/{slug}/{subpath:path}")
def serve_published_site_file(slug: str, subpath: str, request: Request):
    if not subpath or subpath.endswith("/"):
        return serve_published_site_root(slug, request)
    project = get_project_row(slug)
    if not project:
        return HTMLResponse("<h2>Sayt topilmadi</h2>", status_code=404)
    if project.get("is_active") is False:
        return Response("Sayt vaqtincha to‘xtatilgan", status_code=403)
    try:
        safe_path = eng.sanitize_file_path(subpath)
    except ValueError:
        return Response("Noto‘g‘ri yo‘l", status_code=400)
    files, _ = load_effective_files(slug, project)
    if safe_path not in files:
        return Response("Fayl topilmadi", status_code=404)
    if safe_path.endswith(".html"):
        return HTMLResponse(eng.render_published_page(files, slug, safe_path, lead_url_for_request(request, slug)))
    return Response(content=files[safe_path], media_type=eng.guess_mime_type(safe_path))


@app.post("/api/leads/{slug}")
def submit_lead(slug: str, body: LeadIn, request: Request):
    ip = _client_ip(request)
    if not _check_rate_limit(f"lead:{ip}:{slug}", 5, 300) or not _check_rate_limit(f"lead_ip:{ip}", 20, 600):
        return JSONResponse(
            {"ok": False, "error": "Juda ko‘p so‘rov yuborildi. Birozdan so‘ng qayta urinib ko‘ring."},
            status_code=429,
        )

    name = body.customer_name.strip()
    phone = body.phone.strip()
    note = (body.note or "").strip()
    if not name:
        return {"ok": False, "error": "Ism kiritilishi shart."}
    if len(re.sub(r"\D", "", phone)) < 7:
        return {"ok": False, "error": "Telefon raqami noto‘g‘ri."}
    project = get_project_row(slug)
    if not project:
        raise HTTPException(status_code=404, detail="Loyiha topilmadi.")
    if project.get("is_active") is False:
        return {"ok": False, "error": "Bu sayt vaqtincha to‘xtatilgan."}
    rows = _sb_req(
        "POST",
        "leads",
        json_body={
            "project_slug": slug,
            "customer_name": name[:120],
            "phone": phone[:40],
            "note": note[:3000],
            "status": "yangi",
        },
        prefer="return=representation",
    )
    tg_id = str(project.get("telegram_chat_id") or "").strip()
    if tg_id:
        send_telegram_lead_alert(tg_id, str(project.get("name") or slug), slug, name, phone, note)
    lead_id = rows[0].get("id") if isinstance(rows, list) and rows else None
    return {"ok": True, "id": lead_id}


# ---------------- TELEGRAM WEBHOOK ---------------- #


@app.post("/api/telegram/webhook")
async def telegram_webhook(
    request: Request,
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
):
    expected = telegram_webhook_secret()
    got = (x_telegram_bot_api_secret_token or "").strip()
    if not got or not hmac.compare_digest(got, expected):
        raise HTTPException(status_code=403, detail="Invalid secret token")

    try:
        update = await request.json()
    except Exception:
        return {"ok": True}

    cb = update.get("callback_query")
    if not cb:
        return {"ok": True}

    cb_id = cb.get("id")
    data = str(cb.get("data") or "")
    msg = cb.get("message") or {}
    chat_id = str((msg.get("chat") or {}).get("id") or "")
    msg_id = msg.get("message_id")

    settings = get_platform_settings(force_refresh=True)
    allowed_admin_tg = str(settings.get("admin_telegram_chat_id") or ENV_ADMIN_TG_CHAT_ID or "").strip()
    if not allowed_admin_tg or chat_id != allowed_admin_tg:
        _tg_call("answerCallbackQuery", json_body={"callback_query_id": cb_id, "text": "Ruxsat yo‘q.", "show_alert": True})
        return {"ok": True}

    if data.startswith("pay_ok:") or data.startswith("pay_no:"):
        action, pid = data.split(":", 1)
        if not _PAYMENT_ID_RE.match(pid):
            _tg_call("answerCallbackQuery", json_body={"callback_query_id": cb_id, "text": "Noto‘g‘ri buyurtma ID.", "show_alert": True})
            return {"ok": True}

        if action == "pay_ok":
            ok, note_msg, _ = approve_payment_record(pid, admin_note="Telegram orqali tasdiqlandi")
            status_line = "\n\n✅ <b>HOLAT: TASDIQLANDI</b>"
        else:
            ok, note_msg, _ = reject_payment_record(pid, admin_note="Telegram orqali rad etildi")
            status_line = "\n\n❌ <b>HOLAT: RAD ETILDI</b>"

        _tg_call("answerCallbackQuery", json_body={"callback_query_id": cb_id, "text": note_msg[:180], "show_alert": not ok})

        if ok and msg_id and chat_id:
            if msg.get("photo"):
                old_cap = _esc_html(str(msg.get("caption") or "")[:850])
                _tg_call(
                    "editMessageCaption",
                    json_body={
                        "chat_id": chat_id,
                        "message_id": msg_id,
                        "caption": old_cap + status_line,
                        "parse_mode": "HTML",
                    },
                )
            else:
                old_txt = _esc_html(str(msg.get("text") or "")[:3400])
                _tg_call(
                    "editMessageText",
                    json_body={
                        "chat_id": chat_id,
                        "message_id": msg_id,
                        "text": old_txt + status_line,
                        "parse_mode": "HTML",
                    },
                )
    return {"ok": True}


# ---------------- ACCOUNT & PAYMENTS (USER) ---------------- #


@app.post("/api/auth/verify")
def verify_auth_endpoint(user: dict[str, Any] = Depends(get_current_user)):
    return {
        "ok": True,
        "auth_mode": user.get("auth_mode"),
        "email": user.get("email"),
        "role": user.get("role"),
        "is_admin": user.get("is_admin"),
    }


@app.get("/api/me")
def get_my_account(user: dict[str, Any] = Depends(get_current_user)):
    uid = user.get("id")
    projects_used = count_user_projects(uid) if uid else _sb_count("projects?select=slug")
    ai_used_today = count_user_ai_today(uid) if uid else 0
    recent_payments: list[dict[str, Any]] = []
    if uid:
        try:
            rows = _sb_req(
                "GET",
                f"payments?user_id=eq.{quote(uid, safe='')}&select=id,order_code,item_code,item_type,amount_uzs,method,status,receipt_note,admin_note,created_at,approved_at&order=created_at.desc&limit=20",
            )
            if isinstance(rows, list):
                recent_payments = rows
        except HTTPException:
            recent_payments = []

    return {
        "ok": True,
        "user": {
            "id": uid,
            "email": user.get("email"),
            "full_name": user.get("full_name"),
            "avatar_url": user.get("avatar_url"),
            "role": user.get("role"),
            "is_admin": user.get("is_admin"),
        },
        "plan": {
            "code": user.get("effective_plan"),
            "raw_code": user.get("raw_plan"),
            "title": user.get("plan_title"),
            "expires_at": user.get("plan_expires_at"),
            "expired": user.get("plan_expired"),
            "bonus_projects": user.get("bonus_projects"),
            "ai_credits": user.get("ai_credits"),
            "max_projects": user.get("max_projects"),
            "daily_ai_limit": user.get("daily_ai_limit"),
        },
        "usage": {
            "projects_used": projects_used,
            "ai_used_today": ai_used_today,
            "ai_remaining_today": max(0, int(user.get("daily_ai_limit") or 0) - ai_used_today),
        },
        "payments": recent_payments,
    }


@app.post("/api/payments")
def create_payment_request(body: PaymentCreateIn, user: dict[str, Any] = Depends(get_current_user)):
    uid = user.get("id")
    if not uid:
        raise HTTPException(status_code=400, detail="To‘lov yuborish uchun oddiy akkaunt bilan kiring.")

    if not _check_rate_limit(f"pay:{uid}", 5, 3600):
        raise HTTPException(status_code=429, detail="1 soat ichida juda ko‘p to‘lov so‘rovi yuborildi. Biroz kuting.")

    pending_now = _sb_count(f"payments?user_id=eq.{quote(uid, safe='')}&status=eq.pending&select=id")
    if pending_now >= MAX_PENDING_PAYMENTS:
        raise HTTPException(
            status_code=429,
            detail=f"Sizda allaqachon {pending_now} ta tekshirilayotgan to‘lov bor. Avval ular ko‘rib chiqilishini kuting.",
        )

    settings = get_platform_settings()
    plans = settings.get("plans") or {}
    item_code = body.item_code.strip().lower()
    cfg = plans.get(item_code)
    if not isinstance(cfg, dict) or not cfg.get("active", True) or int(cfg.get("price_uzs") or 0) <= 0:
        raise HTTPException(status_code=400, detail="Noto‘g‘ri tarif yoki paket tanlandi.")

    if not body.receipt_data_b64.strip():
        raise HTTPException(status_code=400, detail="To‘lov cheki skrinshotini yuklash majburiy.")

    decoded = _decode_receipt_image(body.receipt_data_b64, body.receipt_mime_type)
    if not decoded:
        raise HTTPException(status_code=400, detail="To‘lov cheki skrinshotini yuklash majburiy.")
    receipt_bytes, receipt_mime, receipt_data_url = decoded

    order_code = _make_order_code()
    item_type = "pack" if cfg.get("type") == "pack" else "subscription"
    rows = _sb_req(
        "POST",
        "payments",
        json_body={
            "order_code": order_code,
            "user_id": uid,
            "item_code": item_code,
            "item_type": item_type,
            "amount_uzs": int(cfg["price_uzs"]),
            "method": "card_manual",
            "status": "pending",
            "receipt_url": receipt_data_url,
            "receipt_note": (body.receipt_note or "").strip()[:500],
        },
        prefer="return=representation",
    )
    payment = rows[0] if isinstance(rows, list) and rows else {"id": 0, "order_code": order_code, "amount_uzs": int(cfg["price_uzs"]), "receipt_note": body.receipt_note}
    tg_sent = send_telegram_payment_alert(
        payment,
        user.get("email") or "",
        str(cfg.get("title") or item_code),
        receipt_bytes=receipt_bytes,
        receipt_mime=receipt_mime,
    )
    payment_out = {k: v for k, v in payment.items() if k != "receipt_url"}
    payment_out["has_receipt"] = bool(receipt_data_url)
    return {"ok": True, "payment": payment_out, "telegram_sent": tg_sent}


# ---------------- STUDIO PROJECTS API ---------------- #


@app.get("/api/projects")
def list_projects(
    request: Request,
    scope: str = Query(default="mine"),
    user: dict[str, Any] = Depends(get_current_user),
):
    select_cols = "slug,name,owner_id,is_active,disabled_reason,telegram_chat_id,is_multifile,live_brief,created_at,updated_at"
    if user.get("is_admin") and scope == "all":
        query = f"projects?select={select_cols}&order=updated_at.desc.nullslast,created_at.desc"
    elif user.get("id"):
        query = f"projects?owner_id=eq.{quote(user['id'], safe='')}&select={select_cols}&order=updated_at.desc.nullslast,created_at.desc"
    else:
        query = f"projects?select={select_cols}&order=updated_at.desc.nullslast,created_at.desc"

    try:
        rows = _sb_req("GET", query)
    except HTTPException:
        fallback_cols = "slug,name,telegram_chat_id,is_multifile,live_brief,created_at,updated_at"
        if not user.get("is_admin"):
            raise
        rows = _sb_req("GET", f"projects?select={fallback_cols}&order=updated_at.desc.nullslast,created_at.desc")

    projects = rows if isinstance(rows, list) else []
    base = public_base_url(request)
    for p in projects:
        s = p.get("slug", "")
        p["site_url"] = f"{base}/sites/{s}"
        p["lead_endpoint"] = f"{base}/api/leads/{s}"
        if p.get("is_active") is None:
            p["is_active"] = True
    return {"projects": projects}


@app.post("/api/projects")
def create_project(
    body: CreateProjectIn,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),
):
    uid = user.get("id")
    if uid and not user.get("is_admin"):
        with _GUARD_LOCK:
            if uid in _ACTIVE_CREATE_USERS:
                raise HTTPException(status_code=429, detail="Oldingi loyiha yaratilmoqda, biroz kuting.")
            _ACTIVE_CREATE_USERS.add(uid)
    try:
        if not user.get("is_admin") and uid:
            used = count_user_projects(uid)
            limit = int(user.get("max_projects") or 1)
            if used >= limit:
                raise HTTPException(
                    status_code=403,
                    detail=f"Sayt yaratish limitingiz to‘ldi ({used}/{limit}). Tarifingizni yangilang yoki «1 ta sayt paketi» oling.",
                )

        slug = make_unique_slug(body.slug or body.name)
        record: dict[str, Any] = {
            "slug": slug,
            "name": body.name.strip()[:120],
            "telegram_chat_id": (body.telegram_chat_id or "").strip()[:40] or None,
            "html_code": "",
            "live_brief": {},
            "is_multifile": True,
            "updated_at": now_iso(),
        }
        if uid:
            record["owner_id"] = uid
            record["is_active"] = True

        _sb_req("POST", "projects", json_body=record, prefer="return=representation")
        welcome = (
            f"Salom! **{body.name.strip()}** loyihasi uchun **Yasa AI** tayyor.\n\n"
            "Qanday sayt qurmoqchisiz? G‘oyangizni yozing yoki namuna skrinshot tashlang — "
            "men loyihani toza fayllarga (`index.html`, `css/style.css`, `js/data.js`, `js/app.js`) bo‘lib yaratib beraman."
        )
        save_message(slug, "assistant", welcome, [])
        base = public_base_url(request)
        return {
            "ok": True,
            "slug": slug,
            "name": record["name"],
            "site_url": f"{base}/sites/{slug}",
            "lead_endpoint": f"{base}/api/leads/{slug}",
        }
    finally:
        if uid and not user.get("is_admin"):
            with _GUARD_LOCK:
                _ACTIVE_CREATE_USERS.discard(uid)


@app.get("/api/projects/{slug}")
def get_project_workspace(
    slug: str,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),
):
    project = require_project_access(slug, user)
    files, migrated = load_effective_files(slug, project)
    messages = list_messages(slug, limit=100)
    if not messages:
        if files:
            msg_text = (
                f"**{project.get('name', slug)}** loyihasi yuklandi "
                f"({len(files)} ta fayl{' — eski sayt avtomatik ochildi' if migrated else ''}).\n\n"
                "Preview oynasida **«Tanlash»** tugmasini yoqib istalgan blokni bosib tahrirlashingiz "
                "yoki chatga buyruq yozishingiz mumkin."
            )
        else:
            msg_text = f"**{project.get('name', slug)}** loyihasi bo‘sh. Qanday sayt yaratamiz?"
        messages = [
            {
                "id": "welcome",
                "role": "assistant",
                "content": msg_text,
                "changed_files": [],
                "created_at": now_iso(),
            }
        ]

    lead_url = lead_url_for_request(request, slug)
    base = public_base_url(request)
    validation = eng.validate_project_files(files) if files else {"ok": False, "file_count": 0, "warnings": [], "html_pages": []}
    preview_html = eng.bundle_preview_html(files, "index.html", lead_url) if files else ""

    return {
        "project": {
            "slug": project.get("slug"),
            "name": project.get("name"),
            "owner_id": project.get("owner_id"),
            "is_active": True if project.get("is_active") is None else bool(project.get("is_active")),
            "telegram_chat_id": project.get("telegram_chat_id") or "",
            "live_brief": project.get("live_brief") or {},
            "is_multifile": bool(project.get("is_multifile")),
            "site_url": f"{base}/sites/{slug}",
            "lead_endpoint": lead_url,
            "migrated_from_legacy": migrated,
        },
        "files": files,
        "messages": messages,
        "versions": list_versions_meta(slug),
        "validation": validation,
        "preview_html": preview_html,
    }


@app.patch("/api/projects/{slug}")
def update_project_meta(slug: str, body: UpdateProjectIn, user: dict[str, Any] = Depends(get_current_user)):
    require_project_access(slug, user)
    if body.live_brief is not None and len(json.dumps(body.live_brief, ensure_ascii=False).encode("utf-8")) > MAX_BRIEF_BYTES:
        raise HTTPException(status_code=400, detail="Brief ma’lumoti juda katta.")
    sync_project_record(slug, name=body.name, telegram_chat_id=body.telegram_chat_id, live_brief=body.live_brief)
    return {"ok": True}


@app.delete("/api/projects/{slug}")
def delete_project(slug: str, user: dict[str, Any] = Depends(get_current_user)):
    require_project_access(slug, user)
    q = quote(slug, safe="")
    _sb_req("DELETE", f"project_files?project_slug=eq.{q}")
    _sb_req("DELETE", f"project_versions?project_slug=eq.{q}")
    _sb_req("DELETE", f"studio_messages?project_slug=eq.{q}")
    _sb_req("DELETE", f"projects?slug=eq.{q}")
    return {"ok": True}


@app.put("/api/projects/{slug}/files")
def save_single_file(slug: str, body: SaveFileIn, request: Request, user: dict[str, Any] = Depends(get_current_user)):
    project = require_project_access(slug, user)
    try:
        safe_path = eng.sanitize_file_path(body.file_path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if len(body.content.encode("utf-8")) > MAX_FILE_BYTES:
        raise HTTPException(status_code=400, detail="Fayl hajmi 500 KB dan oshmasligi kerak.")

    files, migrated = load_effective_files(slug, project)
    if safe_path not in files and len(files) >= MAX_PROJECT_FILES:
        raise HTTPException(status_code=400, detail=f"Bitta loyihada ko‘pi bilan {MAX_PROJECT_FILES} ta fayl bo‘lishi mumkin.")

    if migrated:
        upsert_project_files(slug, files)
    files[safe_path] = body.content
    upsert_project_files(slug, {safe_path: body.content})
    sync_project_record(slug, files=files)
    version_row = save_version_snapshot(slug, f"Qo‘lda tahrir: {safe_path}", files) if body.create_snapshot else None
    lead_url = lead_url_for_request(request, slug)
    return {
        "ok": True,
        "file_path": safe_path,
        "validation": eng.validate_project_files(files),
        "preview_html": eng.bundle_preview_html(files, "index.html", lead_url),
        "version": version_row,
        "versions": list_versions_meta(slug),
    }


@app.post("/api/projects/{slug}/files/delete")
def delete_single_file(slug: str, body: DeleteFileIn, request: Request, user: dict[str, Any] = Depends(get_current_user)):
    project = require_project_access(slug, user)
    try:
        safe_path = eng.sanitize_file_path(body.file_path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if safe_path == "index.html":
        raise HTTPException(status_code=400, detail="index.html faylini o‘chirib bo‘lmaydi.")
    delete_project_file_db(slug, safe_path)
    files, _ = load_effective_files(slug, project)
    sync_project_record(slug, files=files)
    lead_url = lead_url_for_request(request, slug)
    return {
        "ok": True,
        "files": files,
        "validation": eng.validate_project_files(files),
        "preview_html": eng.bundle_preview_html(files, "index.html", lead_url) if files else "",
    }


@app.post("/api/projects/{slug}/preview")
def render_preview(slug: str, body: PreviewIn, request: Request, user: dict[str, Any] = Depends(get_current_user)):
    project = require_project_access(slug, user)
    files, _ = load_effective_files(slug, project)
    if body.draft_files:
        for k, v in body.draft_files.items():
            if len(str(v).encode("utf-8")) > MAX_FILE_BYTES:
                continue
            try:
                files[eng.sanitize_file_path(k)] = v
            except ValueError:
                continue
    lead_url = lead_url_for_request(request, slug)
    return {
        "ok": True,
        "preview_html": eng.bundle_preview_html(files, body.active_page, lead_url) if files else "",
        "validation": eng.validate_project_files(files) if files else {"ok": False, "warnings": []},
    }


@app.get("/api/projects/{slug}/export")
def export_project_zip(slug: str, user: dict[str, Any] = Depends(get_current_user)):
    project = require_project_access(slug, user)
    files, _ = load_effective_files(slug, project)
    if not files:
        raise HTTPException(status_code=400, detail="Yuklab olish uchun fayllar yo‘q.")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path, content in sorted(files.items()):
            zf.writestr(path, content.encode("utf-8"))
        zf.writestr(
            "README.txt",
            f"{project.get('name', slug)} — Yasa AI bilan yaratilgan.\n"
            "index.html faylini brauzerda ochishingiz yoki istalgan hostingga joylashingiz mumkin.\n",
        )
    buf.seek(0)
    return Response(
        content=buf.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{slug}.zip"'},
    )


@app.post("/api/projects/{slug}/versions/{version_id}/restore")
def restore_version(slug: str, version_id: str, request: Request, user: dict[str, Any] = Depends(get_current_user)):
    require_project_access(slug, user)
    rows = _sb_req(
        "GET",
        f"project_versions?id=eq.{quote(version_id, safe='')}&project_slug=eq.{quote(slug, safe='')}&select=*&limit=1",
    )
    if not isinstance(rows, list) or not rows:
        raise HTTPException(status_code=404, detail="Versiya topilmadi.")
    raw_snap = rows[0].get("files_snapshot") or {}
    if not isinstance(raw_snap, dict) or not raw_snap:
        raise HTTPException(status_code=400, detail="Versiya snapshot bo‘sh.")

    clean_snap: dict[str, str] = {}
    for k, v in raw_snap.items():
        try:
            clean_snap[eng.sanitize_file_path(str(k))] = str(v)
        except ValueError:
            continue
    if not clean_snap:
        raise HTTPException(status_code=400, detail="Versiyada yaroqli fayllar topilmadi.")

    # Xavfsiz ketma-ketlik: avval yangi fayllarni yozamiz, keyin ortiqcha eskisini o‘chiramiz
    old_files = get_project_files_map(slug)
    upsert_project_files(slug, clean_snap)
    for old_path in list(old_files.keys()):
        if old_path not in clean_snap:
            delete_project_file_db(slug, old_path)

    sync_project_record(slug, files=clean_snap)
    label = str(rows[0].get("label") or "oldingi versiya")
    save_message(slug, "assistant", f"↩️ Loyiha **«{label}»** versiyasiga qaytarildi.", sorted(clean_snap.keys()))
    lead_url = lead_url_for_request(request, slug)
    return {
        "ok": True,
        "files": clean_snap,
        "messages": list_messages(slug, limit=100),
        "versions": list_versions_meta(slug),
        "validation": eng.validate_project_files(clean_snap),
        "preview_html": eng.bundle_preview_html(clean_snap, "index.html", lead_url),
    }


# ---------------- LEADS API (OWNER & ADMIN) ---------------- #


@app.get("/api/leads")
def list_leads(
    project_slug: str | None = Query(default=None),
    user: dict[str, Any] = Depends(get_current_user),
):
    if user.get("is_admin"):
        query = "leads?select=*&order=created_at.desc&limit=200"
        if project_slug:
            query += f"&project_slug=eq.{quote(project_slug, safe='')}"
        rows = _sb_req("GET", query)
        return {"leads": rows if isinstance(rows, list) else []}

    if project_slug:
        require_project_access(project_slug, user)
        rows = _sb_req(
            "GET",
            f"leads?project_slug=eq.{quote(project_slug, safe='')}&select=*&order=created_at.desc&limit=200",
        )
        return {"leads": rows if isinstance(rows, list) else []}

    owned = _sb_req("GET", f"projects?owner_id=eq.{quote(user['id'], safe='')}&select=slug")
    slugs = [str(r.get("slug")) for r in (owned or []) if r.get("slug")]
    if not slugs:
        return {"leads": []}
    in_list = ",".join(quote(s, safe="") for s in slugs)
    rows = _sb_req("GET", f"leads?project_slug=in.({in_list})&select=*&order=created_at.desc&limit=200")
    return {"leads": rows if isinstance(rows, list) else []}


@app.patch("/api/leads/{lead_id}")
def update_lead_status(lead_id: str, body: LeadStatusIn, user: dict[str, Any] = Depends(get_current_user)):
    status_val = body.status.strip().lower()
    if status_val not in VALID_LEAD_STATUSES:
        raise HTTPException(status_code=400, detail="Noto‘g‘ri ariza holati.")
    if not user.get("is_admin"):
        lrows = _sb_req("GET", f"leads?id=eq.{quote(lead_id, safe='')}&select=id,project_slug&limit=1")
        if not isinstance(lrows, list) or not lrows:
            raise HTTPException(status_code=404, detail="Ariza topilmadi.")
        require_project_access(str(lrows[0]["project_slug"]), user)
    _sb_req(
        "PATCH",
        f"leads?id=eq.{quote(lead_id, safe='')}",
        json_body={"status": status_val},
        prefer="return=minimal",
    )
    return {"ok": True, "status": status_val}


# ---------------- ADMIN PANEL API ---------------- #


@app.get("/api/admin/overview")
def admin_overview(admin: dict[str, Any] = Depends(require_admin)):
    since = quote(tashkent_day_start_iso(), safe="")
    users_cnt = _sb_count("profiles?select=id")
    projects_cnt = _sb_count("projects?select=slug")
    leads_cnt = _sb_count("leads?select=id")
    ai_today = _sb_count(f"usage_logs?created_at=gte.{since}&select=id")
    pending_cnt = _sb_count("payments?status=eq.pending&select=id")
    paid_rows = _sb_req("GET", "payments?status=eq.paid&select=amount_uzs")
    revenue_uzs = sum(int(r.get("amount_uzs") or 0) for r in (paid_rows or []))
    return {
        "ok": True,
        "users_count": users_cnt,
        "projects_count": projects_cnt,
        "leads_count": leads_cnt,
        "ai_today": ai_today,
        "pending_payments": pending_cnt,
        "total_revenue_uzs": revenue_uzs,
        "system": {
            "supabase_configured": bool(SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY),
            "supabase_anon_configured": bool(SUPABASE_ANON_KEY),
            "gemini_configured": bool(GEMINI_API_KEY),
            "telegram_configured": bool(TELEGRAM_BOT_TOKEN),
            "model": GEMINI_MODEL or "not-set",
            "admin_api_key_enabled": bool(ADMIN_API_KEY),
            "public_base_url_env_set": bool(ENV_PUBLIC_BASE_URL),
            "tg_webhook_secret_env_set": bool(ENV_TG_WEBHOOK_SECRET),
            "sites_sandbox_csp": SITES_SANDBOX_CSP,
        },
    }


@app.get("/api/admin/users")
def admin_list_users(admin: dict[str, Any] = Depends(require_admin)):
    rows = _sb_req("GET", "profiles?select=*&order=created_at.desc&limit=300")
    proj_rows = _sb_req("GET", "projects?select=slug,owner_id")
    since = quote(tashkent_day_start_iso(), safe="")
    try:
        usage_rows = _sb_req("GET", f"usage_logs?created_at=gte.{since}&select=user_id")
    except HTTPException:
        usage_rows = []

    proj_map: dict[str, int] = {}
    for p in proj_rows or []:
        oid = str(p.get("owner_id") or "")
        if oid:
            proj_map[oid] = proj_map.get(oid, 0) + 1

    usage_map: dict[str, int] = {}
    for u in usage_rows or []:
        uid = str(u.get("user_id") or "")
        if uid:
            usage_map[uid] = usage_map.get(uid, 0) + 1

    settings = get_platform_settings()
    out = []
    for prof in rows or []:
        uid = str(prof.get("id") or "")
        ent = compute_entitlements(prof, settings)
        out.append({
            **prof,
            "effective_plan": ent["effective_plan"],
            "plan_title": ent["plan_title"],
            "projects_used": proj_map.get(uid, 0),
            "ai_used_today": usage_map.get(uid, 0),
        })
    return {"users": out}


@app.patch("/api/admin/users/{user_id}")
def admin_update_user(user_id: str, body: AdminUserUpdateIn, admin: dict[str, Any] = Depends(require_admin)):
    is_self = bool(admin.get("id") and str(admin.get("id")) == str(user_id))
    settings = get_platform_settings()
    plans = settings.get("plans") or {}
    patch: dict[str, Any] = {"updated_at": now_iso()}
    if body.role is not None:
        if body.role not in {"user", "admin"}:
            raise HTTPException(status_code=400, detail="Noto‘g‘ri rol.")
        if is_self and body.role != "admin":
            raise HTTPException(status_code=400, detail="O‘zingizning admin huquqingizni olib tashlab bo‘lmaydi.")
        patch["role"] = body.role
    if body.plan is not None:
        if body.plan not in plans:
            raise HTTPException(status_code=400, detail="Noto‘g‘ri tarif kodi.")
        patch["plan"] = body.plan
        patch["max_projects"] = int(plans[body.plan].get("max_projects") or 1)
        patch["daily_ai_limit"] = int(plans[body.plan].get("daily_ai_limit") or 10)
    if body.plan_expires_at is not None:
        raw_exp = body.plan_expires_at.strip()
        if raw_exp:
            parsed_exp = parse_iso_dt(raw_exp)
            if not parsed_exp:
                raise HTTPException(status_code=400, detail="Tugash sanasi noto‘g‘ri formatda.")
            patch["plan_expires_at"] = parsed_exp.isoformat()
        else:
            patch["plan_expires_at"] = None
    if body.bonus_projects is not None:
        patch["bonus_projects"] = max(0, int(body.bonus_projects))
    if body.ai_credits is not None:
        patch["ai_credits"] = max(0, int(body.ai_credits))
    if body.is_blocked is not None:
        if is_self and body.is_blocked:
            raise HTTPException(status_code=400, detail="O‘zingizni bloklab bo‘lmaydi.")
        patch["is_blocked"] = bool(body.is_blocked)
    _sb_req("PATCH", f"profiles?id=eq.{quote(user_id, safe='')}", json_body=patch, prefer="return=minimal")
    return {"ok": True}


@app.get("/api/admin/projects")
def admin_list_projects(request: Request, admin: dict[str, Any] = Depends(require_admin)):
    rows = _sb_req(
        "GET",
        "projects?select=slug,name,owner_id,is_active,disabled_reason,is_multifile,created_at,updated_at&order=updated_at.desc.nullslast,created_at.desc&limit=300",
    )
    profs = _sb_req("GET", "profiles?select=id,email")
    email_map = {str(p["id"]): p.get("email", "") for p in (profs or [])}
    base = public_base_url(request)
    out = []
    for p in rows or []:
        oid = str(p.get("owner_id") or "")
        out.append({
            **p,
            "is_active": True if p.get("is_active") is None else bool(p.get("is_active")),
            "owner_email": email_map.get(oid, "—"),
            "site_url": f"{base}/sites/{p.get('slug', '')}",
        })
    return {"projects": out}


@app.patch("/api/admin/projects/{slug}")
def admin_update_project(slug: str, body: AdminProjectUpdateIn, admin: dict[str, Any] = Depends(require_admin)):
    patch: dict[str, Any] = {"updated_at": now_iso()}
    if body.name is not None and body.name.strip():
        patch["name"] = body.name.strip()[:120]
    if body.owner_id is not None:
        patch["owner_id"] = body.owner_id.strip() or None
    if body.is_active is not None:
        patch["is_active"] = bool(body.is_active)
    if body.disabled_reason is not None:
        patch["disabled_reason"] = body.disabled_reason.strip()[:300]
    _sb_req("PATCH", f"projects?slug=eq.{quote(slug, safe='')}", json_body=patch, prefer="return=minimal")
    return {"ok": True}


@app.get("/api/admin/payments")
def admin_list_payments(
    status: str = Query(default=""),
    admin: dict[str, Any] = Depends(require_admin),
):
    # Xotira tejamkorligi: base64 receipt_url ni ro‘yxat bilan tortib olmaymiz
    q = "payments?select=id,order_code,user_id,item_code,item_type,amount_uzs,method,status,receipt_note,admin_note,created_at,approved_at&order=created_at.desc&limit=100"
    if status in {"pending", "paid", "rejected"}:
        q += f"&status=eq.{status}"
    rows = _sb_req("GET", q) or []

    has_receipt_ids: set[str] = set()
    ids = [str(r.get("id")) for r in rows if r.get("id") is not None]
    if ids:
        in_ids = ",".join(quote(i, safe="") for i in ids)
        try:
            rc_rows = _sb_req(
                "GET",
                f"payments?id=in.({in_ids})&or=(receipt_url.like.data:*,receipt_url.like.http*)&select=id",
            )
            has_receipt_ids = {str(x.get("id")) for x in (rc_rows or []) if x.get("id") is not None}
        except HTTPException:
            has_receipt_ids = set()

    profs = _sb_req("GET", "profiles?select=id,email,full_name")
    prof_map = {str(p["id"]): p for p in (profs or [])}
    settings = get_platform_settings()
    plans = settings.get("plans") or {}
    out = []
    for r in rows:
        p = prof_map.get(str(r.get("user_id") or "")) or {}
        clean = dict(r)
        clean["has_receipt"] = str(r.get("id")) in has_receipt_ids
        clean["user_email"] = p.get("email", "—")
        clean["user_name"] = p.get("full_name", "")
        clean["item_title"] = (plans.get(r.get("item_code")) or {}).get("title", r.get("item_code"))
        out.append(clean)
    return {"payments": out}


@app.get("/api/admin/payments/{payment_id}/receipt")
def admin_get_payment_receipt(payment_id: str, admin: dict[str, Any] = Depends(require_admin)):
    rows = _sb_req("GET", f"payments?id=eq.{quote(payment_id, safe='')}&select=receipt_url&limit=1")
    if not isinstance(rows, list) or not rows:
        raise HTTPException(status_code=404, detail="To‘lov topilmadi.")
    return {"ok": True, "receipt_url": rows[0].get("receipt_url") or ""}


@app.post("/api/admin/payments/{payment_id}/approve")
def admin_approve_payment(payment_id: str, body: AdminPaymentActionIn, admin: dict[str, Any] = Depends(require_admin)):
    ok, msg, payment = approve_payment_record(payment_id, admin_note=body.admin_note or "Admin paneldan tasdiqlandi")
    if not ok:
        raise HTTPException(status_code=409, detail=msg)
    return {"ok": True, "message": msg, "payment": {k: v for k, v in (payment or {}).items() if k != "receipt_url"}}


@app.post("/api/admin/payments/{payment_id}/reject")
def admin_reject_payment(payment_id: str, body: AdminPaymentActionIn, admin: dict[str, Any] = Depends(require_admin)):
    ok, msg, payment = reject_payment_record(payment_id, admin_note=body.admin_note or "Admin paneldan rad etildi")
    if not ok:
        raise HTTPException(status_code=409, detail=msg)
    return {"ok": True, "message": msg, "payment": {k: v for k, v in (payment or {}).items() if k != "receipt_url"}}


@app.get("/api/admin/settings")
def admin_get_settings(admin: dict[str, Any] = Depends(require_admin)):
    return {"ok": True, "settings": get_platform_settings(force_refresh=True)}


@app.put("/api/admin/settings")
def admin_put_settings(body: AdminSettingsIn, admin: dict[str, Any] = Depends(require_admin)):
    cur = get_platform_settings(force_refresh=True)
    upd = body.model_dump(exclude_none=True)
    merged = dict(cur)
    for k, v in upd.items():
        if k == "plans" and isinstance(v, dict):
            cur_plans = dict(cur.get("plans") or {})
            for pk, pv in v.items():
                if isinstance(pv, dict):
                    base_plan = dict(cur_plans.get(pk) or {})
                    base_plan.update(pv)
                    cur_plans[pk] = base_plan
            merged["plans"] = cur_plans
        else:
            merged[k] = v
    saved = save_platform_settings(merged)
    return {"ok": True, "settings": saved}


@app.post("/api/admin/telegram/setup-webhook")
def admin_setup_tg_webhook(request: Request, admin: dict[str, Any] = Depends(require_admin)):
    if not TELEGRAM_BOT_TOKEN:
        raise HTTPException(status_code=400, detail="Serverda TELEGRAM_BOT_TOKEN sozlanmagan.")
    webhook_url = f"{public_base_url(request)}/api/telegram/webhook"
    res = _tg_call(
        "setWebhook",
        json_body={
            "url": webhook_url,
            "secret_token": telegram_webhook_secret(),
            "allowed_updates": ["callback_query"],
        },
    )
    if not res.get("ok"):
        raise HTTPException(status_code=502, detail=f"Telegram xatosi: {res.get('description', 'noma’lum')}")
    return {"ok": True, "webhook_url": webhook_url, "result": res}


@app.post("/api/admin/telegram/test")
def admin_test_tg_alert(admin: dict[str, Any] = Depends(require_admin)):
    settings = get_platform_settings(force_refresh=True)
    chat_id = str(settings.get("admin_telegram_chat_id") or ENV_ADMIN_TG_CHAT_ID or "").strip()
    if not TELEGRAM_BOT_TOKEN:
        raise HTTPException(status_code=400, detail="TELEGRAM_BOT_TOKEN sozlanmagan.")
    if not chat_id:
        raise HTTPException(status_code=400, detail="Avval Admin Telegram Chat ID ni kiriting va saqlang.")
    res = _tg_call(
        "sendMessage",
        json_body={
            "chat_id": chat_id,
            "text": "✅ <b>Yasa AI</b> to‘lov bildirishnomalari muvaffaqiyatli ulandi!",
            "parse_mode": "HTML",
        },
    )
    if not res.get("ok"):
        raise HTTPException(status_code=502, detail=f"Telegram xatosi: {res.get('description', 'noma’lum')}")
    return {"ok": True}


# ---------------- AI STREAMING CHAT (LOVABLE ENGINE) ---------------- #


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _build_files_context(
    files: dict[str, str],
    active_page: str,
    selected_element: dict[str, Any] | None,
    runtime_error: dict[str, Any] | None,
) -> str:
    if not files:
        return "MAVJUD FAYLLAR: Hali yaratilmagan (yangi loyiha)."
    manifest = [f"- {p} ({len(c.splitlines())} qator, {len(c)} belgi)" for p, c in sorted(files.items())]
    priority: list[str] = []
    if active_page in files:
        priority.append(active_page)
    for k in ("index.html", "css/style.css", "js/data.js", "js/app.js"):
        if k in files and k not in priority:
            priority.append(k)
    for k in sorted(files.keys()):
        if k not in priority:
            priority.append(k)
    blocks = ["MAVJUD FAYLLAR RO‘YXATI:\n" + "\n".join(manifest)]
    used_chars = 0
    for path in priority:
        content = files[path]
        if used_chars + len(content) > MAX_TOTAL_CONTEXT_CHARS and used_chars > 0:
            blocks.append(f"\n[Fayl juda katta, qisqartirildi: {path}]")
            continue
        blocks.append(f'\n<current_file path="{path}">\n{content}\n</current_file>')
        used_chars += len(content)
    return "\n".join(blocks)


def _decode_images(images: list[ImageIn]) -> list[types.Part]:
    parts: list[types.Part] = []
    for img in images[:MAX_IMAGES]:
        raw = img.data_b64.strip()
        mime = (img.mime_type or "image/png").strip().lower()
        if "," in raw and raw.startswith("data:"):
            head, raw = raw.split(",", 1)
            m = re.match(r"^data:([^;]+);base64", head, flags=re.I)
            if m:
                mime = m.group(1).strip().lower()
        if mime == "image/jpg":
            mime = "image/jpeg"
        if mime not in VALID_CHAT_IMAGE_MIMES:
            continue
        try:
            data = base64.b64decode(raw, validate=True)
        except Exception:
            continue
        if len(data) == 0 or len(data) > MAX_IMAGE_BYTES:
            continue
        if not _validate_image_magic(data, mime):
            continue
        parts.append(types.Part.from_bytes(data=data, mime_type=mime))
    return parts


@app.post("/api/projects/{slug}/chat")
def studio_chat_stream(
    slug: str,
    body: ChatIn,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),
):
    project = require_project_access(slug, user)
    if not GEMINI_API_KEY:
        raise HTTPException(status_code=500, detail="Serverda GEMINI_API_KEY sozlanmagan.")

    uid = user.get("id")
    is_admin = bool(user.get("is_admin"))
    lock_acquired = False

    def _release_lock():
        nonlocal lock_acquired
        if lock_acquired and uid:
            with _GUARD_LOCK:
                _ACTIVE_CHAT_USERS.discard(uid)
            lock_acquired = False

    # Parallel tablar orqali limitni aylanib o‘tishni to‘xtatamiz
    if uid and not is_admin:
        with _GUARD_LOCK:
            if uid in _ACTIVE_CHAT_USERS:
                raise HTTPException(
                    status_code=429,
                    detail="Oldingi AI so‘rovingiz hali bajarilmoqda. Tugashini kuting.",
                )
            _ACTIVE_CHAT_USERS.add(uid)
            lock_acquired = True

    try:
        use_credit = False
        if not is_admin and uid:
            used_today = count_user_ai_today(uid)
            daily_lim = int(user.get("daily_ai_limit") or 0)
            credits = int(user.get("ai_credits") or 0)
            if used_today >= daily_lim:
                if credits > 0:
                    use_credit = True
                else:
                    raise HTTPException(
                        status_code=429,
                        detail=f"Bugungi AI limitingiz tugadi ({used_today}/{daily_lim}). Davom etish uchun tarifni yangilang yoki paket oling.",
                    )

        user_msg = (body.message or "").strip()
        if not user_msg and body.runtime_error:
            user_msg = f"Preview oynasida xato chiqdi, shuni topib tuzat: {body.runtime_error.get('message', '')}"
        if not user_msg and body.images:
            user_msg = "Mana shu skrinshot/rasmdagi uslub va tuzilish asosida zamonaviy sayt yarat."
        if not user_msg and body.force_build:
            user_msg = "Tayyor, kelishilgan reja asosida barcha fayllarni hozir qurib ber."
        if not user_msg:
            raise HTTPException(status_code=400, detail="Xabar bo‘sh bo‘lishi mumkin emas.")

        lead_url = lead_url_for_request(request, slug)
        base_url = public_base_url(request)
        raw_models = GEMINI_MODEL or "gemini-2.5-flash"
        model_candidates = [m.strip() for m in raw_models.split(",") if m.strip()]

        files, migrated = load_effective_files(slug, project)
        had_existing_files = bool(files)
        old_versions = list_versions_meta(slug, limit=1)
        live_brief = project.get("live_brief") or {}
        history_rows = list_messages(slug, limit=16)

        stored_user_text = user_msg
        if body.selected_element:
            sel = body.selected_element.get("selector") or body.selected_element.get("tag") or "element"
            stored_user_text = f"[Tanlangan element: `{sel}`]\n{user_msg}"
        if body.images:
            stored_user_text = f"[+{len(body.images)} ta rasm biriktirildi]\n{stored_user_text}"
        save_message(slug, "user", stored_user_text, [])

        history_text = "\n\n".join(
            f"{'Foydalanuvchi' if r.get('role') == 'user' else 'Yasa AI'}: {str(r.get('content') or '')[:1500]}"
            for r in history_rows[-14:]
        )
        extra_ctx = []
        if body.selected_element:
            el = body.selected_element
            extra_ctx.append(
                "FOYDALANUVCHI PREVIEW’DAN ANIQ ELEMENTNI TANLADI (Click-to-Edit):\n"
                f"- Sahifa: {el.get('page', body.active_page)}\n"
                f"- Teg / selector: {el.get('tag', '')} | {el.get('selector', '')}\n"
                f"- Matn: {str(el.get('text', ''))[:200]}\n"
                f"- HTML qismi: {str(el.get('html', ''))[:460]}\n"
                "Faqat shu element va uning uslubini `<file_patch>` orqali aniq o‘zgartir!"
            )
        if body.runtime_error:
            re_err = body.runtime_error
            extra_ctx.append(
                "AVTO-TUZATISH (PREVIEW RUNTIME XATOSI):\n"
                f"- Xato: {str(re_err.get('message', ''))[:400]}\n"
                f"- Manba: {re_err.get('source', '')} (qator {re_err.get('line', 0)})\n"
                "Sababini qisqa tushuntirib `<file_patch>` bilan darhol tuzat."
            )
        if body.force_build:
            extra_ctx.append("MUHIM: Foydalanuvchi qurishni tasdiqladi! Savol bermasdan barcha fayllarni DARHOL <file_write> bilan yarat.")

        prompt_text = (
            f"LOYIHA: {project.get('name', slug)} (slug: {slug})\n"
            f"LEAD_API_URL: {lead_url}\n"
            f"FAOL SAHIFA PREVIEW: {body.active_page}\n\n"
            f"JORIY JONLI BRIF:\n{json.dumps(live_brief, ensure_ascii=False)}\n\n"
            f"{_build_files_context(files, body.active_page, body.selected_element, body.runtime_error)}\n\n"
            + ("\n\n".join(extra_ctx) + "\n\n" if extra_ctx else "")
            + f"SO‘NGGI SUHBAT TARIXI:\n{history_text or '(yangi suhbat)'}\n\n"
            + f"FOYDALANUVCHINING YANGI XABARI:\n{user_msg}"
        )

        image_parts = _decode_images(body.images)
        contents: Any = image_parts + [prompt_text] if image_parts else prompt_text
    except Exception:
        _release_lock()
        raise

    def event_stream():
        try:
            prose_parts: list[str] = []
            changed_files: list[str] = []
            deleted_files: list[str] = []
            pending_warnings: list[str] = []
            quick_options: list[str] = []
            new_name: str | None = None
            updated_brief = dict(live_brief)
            emitted_events: list[str] = []
            working_files = dict(files)
            created_any_file = False
            unfinished_tag = ""
            hit_max_tokens = False

            def _on_prose(delta: str):
                prose_parts.append(delta)
                emitted_events.append(_sse("prose", {"delta": delta}))

            def _on_tag_start(tag: str, attrs: dict[str, str]):
                if tag in ("file_write", "file_patch"):
                    p = attrs.get("path", "")
                    emitted_events.append(_sse("file_start", {"path": p, "mode": "patch" if tag == "file_patch" else "write"}))
                elif tag == "file_delete":
                    emitted_events.append(_sse("file_start", {"path": attrs.get("path", ""), "mode": "delete"}))

            def _on_tag_progress(tag: str, attrs: dict[str, str], char_len: int):
                if tag in ("file_write", "file_patch"):
                    emitted_events.append(_sse("file_progress", {"path": attrs.get("path", ""), "chars": char_len}))

            def _on_tag_end(tag: str, attrs: dict[str, str], content: str):
                nonlocal updated_brief, quick_options, new_name, created_any_file
                if tag == "live_brief":
                    try:
                        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", content.strip(), flags=re.I)
                        updated_brief = eng.merge_live_brief(updated_brief, json.loads(raw))
                    except Exception:
                        pass
                    return
                if tag == "project_meta":
                    try:
                        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", content.strip(), flags=re.I)
                        nm = str(json.loads(raw).get("name") or "").strip()
                        if nm:
                            new_name = nm
                    except Exception:
                        pass
                    return
                if tag == "quick_options":
                    try:
                        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", content.strip(), flags=re.I)
                        parsed = json.loads(raw)
                        if isinstance(parsed, list):
                            quick_options = [str(x).strip() for x in parsed if str(x).strip()][:3]
                    except Exception:
                        pass
                    return

                raw_path = attrs.get("path", "")
                try:
                    safe_path = eng.sanitize_file_path(raw_path)
                except ValueError as exc:
                    pending_warnings.append(str(exc))
                    emitted_events.append(_sse("file_warning", {"path": raw_path, "message": str(exc)}))
                    return

                if tag == "file_write":
                    clean_code = eng._strip_code_fences(content)
                    if len(clean_code.encode("utf-8")) > MAX_FILE_BYTES:
                        msg = f"{safe_path} hajmi 500 KB dan oshib ketdi."
                        pending_warnings.append(msg)
                        emitted_events.append(_sse("file_warning", {"path": safe_path, "message": msg}))
                        return
                    if safe_path not in working_files and len(working_files) >= MAX_PROJECT_FILES:
                        msg = f"Loyiha fayllari limiti ({MAX_PROJECT_FILES}) to‘ldi."
                        pending_warnings.append(msg)
                        emitted_events.append(_sse("file_warning", {"path": safe_path, "message": msg}))
                        return
                    working_files[safe_path] = clean_code
                    created_any_file = True
                    if safe_path not in changed_files:
                        changed_files.append(safe_path)
                    emitted_events.append(_sse("file_applied", {"path": safe_path, "mode": "write", "ok": True, "info": f"{len(clean_code.splitlines())} qator"}))
                elif tag == "file_patch":
                    if safe_path not in working_files:
                        msg = f"{safe_path} fayli topilmadi, patch qo‘llanmadi."
                        pending_warnings.append(msg)
                        emitted_events.append(_sse("file_warning", {"path": safe_path, "message": msg}))
                        return
                    new_code, applied_cnt, errs = eng.apply_file_patches(working_files[safe_path], content)
                    if applied_cnt > 0:
                        working_files[safe_path] = new_code
                        created_any_file = True
                        if safe_path not in changed_files:
                            changed_files.append(safe_path)
                        emitted_events.append(_sse("file_applied", {"path": safe_path, "mode": "patch", "ok": True, "info": f"{applied_cnt} ta nuqtali o‘zgarish"}))
                    for err in errs:
                        w = f"{safe_path}: {err}"
                        pending_warnings.append(w)
                        emitted_events.append(_sse("file_warning", {"path": safe_path, "message": w}))
                elif tag == "file_delete":
                    if safe_path != "index.html" and safe_path in working_files:
                        del working_files[safe_path]
                        deleted_files.append(safe_path)
                        emitted_events.append(_sse("file_applied", {"path": safe_path, "mode": "delete", "ok": True, "info": "O‘chirildi"}))

            client = genai.Client(api_key=GEMINI_API_KEY)
            config = types.GenerateContentConfig(system_instruction=eng.STUDIO_SYSTEM_PROMPT, temperature=0.45)

            last_err = None
            succeeded = False
            used_model = model_candidates[0]

            for model_name in model_candidates:
                used_model = model_name
                move_to_next_model = False
                retry_reason = "vaqtinchalik band"
                max_attempts = 1 + len(RETRY_DELAYS_503)

                for attempt in range(max_attempts):
                    if attempt == 0:
                        yield _sse("status", {"text": f"AI ({model_name}) o‘ylamoqda..."})
                    else:
                        delay = RETRY_DELAYS_503[attempt - 1]
                        yield _sse("status", {"text": f"{model_name} band ({retry_reason}), {delay} soniyadan keyin qayta urinib ko‘rilmoqda ({attempt}/{len(RETRY_DELAYS_503)})..."})
                        time.sleep(delay)

                    hit_max_tokens = False
                    unfinished_tag = ""
                    emitted_events.clear()
                    filt = eng.VisibleProseFilter(
                        on_prose=_on_prose,
                        on_tag_start=_on_tag_start,
                        on_tag_progress=_on_tag_progress,
                        on_tag_end=_on_tag_end,
                    )
                    try:
                        stream = client.models.generate_content_stream(model=model_name, contents=contents, config=config)
                        for chunk in stream:
                            cands = getattr(chunk, "candidates", None) or []
                            for c in cands:
                                if "MAX_TOKENS" in str(getattr(c, "finish_reason", "") or "").upper():
                                    hit_max_tokens = True
                            try:
                                chunk_text = chunk.text or ""
                            except Exception:
                                chunk_text = ""
                            if chunk_text:
                                filt.feed(chunk_text)
                                while emitted_events:
                                    yield emitted_events.pop(0)
                        was_cut, cut_tag = filt.flush()
                        if was_cut:
                            unfinished_tag = cut_tag
                        while emitted_events:
                            yield emitted_events.pop(0)
                        succeeded = True
                        break
                    except Exception as exc:
                        last_err = exc
                        err_upper = str(exc).upper()
                        is_missing = any(k in err_upper for k in ("404", "NOT_FOUND"))
                        is_rate_limit = any(k in err_upper for k in ("429", "RESOURCE_EXHAUSTED"))
                        is_overload = any(k in err_upper for k in ("503", "504", "500", "UNAVAILABLE", "DEADLINE_EXCEEDED", "INTERNAL", "HIGH DEMAND", "OVERLOADED"))
                        if not prose_parts and not created_any_file:
                            if is_missing:
                                yield _sse("status", {"text": f"{model_name} topilmadi (404), zaxira modelga o‘tilmoqda..."})
                                move_to_next_model = True
                                break
                            if is_overload and attempt < len(RETRY_DELAYS_503):
                                retry_reason = "503 yuklama" if ("503" in err_upper or "UNAVAILABLE" in err_upper or "HIGH DEMAND" in err_upper) else "taym-aut" if ("504" in err_upper or "DEADLINE_EXCEEDED" in err_upper) else "server xatosi"
                                continue
                            if is_rate_limit and attempt == 0 and len(RETRY_DELAYS_503) > 0:
                                retry_reason = "429 limit"
                                continue
                            if (is_overload or is_rate_limit) and model_name != model_candidates[-1]:
                                yield _sse("status", {"text": f"{model_name} hali ham band, zaxira modelga o‘tilmoqda..."})
                                move_to_next_model = True
                                break
                        break

                if succeeded:
                    break
                if move_to_next_model:
                    continue
                break

            if not succeeded:
                print(f"[Gemini ERROR] {used_model}: {last_err}")
                yield _sse("error", {"message": f"AI modelidan javob olinmadi ({used_model}). Birozdan so‘ng qayta urinib ko‘ring."})
                return

            # Faqat muvaffaqiyatli javob bo‘lganda limit/kredit hisoblanadi
            if uid and not is_admin:
                if use_credit:
                    consume_one_ai_credit(uid)
                log_ai_usage(uid, slug, used_model)

            if hit_max_tokens or unfinished_tag:
                warn_msg = f"Javob maksimal uzunlikka yetib to‘xtadi ({unfinished_tag or 'MAX_TOKENS'}). «Davom ettir» deb yozing."
                pending_warnings.append(warn_msg)
                yield _sse("file_warning", {"path": unfinished_tag or "stream", "message": warn_msg})

            new_version = None
            if changed_files or deleted_files:
                try:
                    if (had_existing_files and not old_versions) or migrated:
                        save_version_snapshot(slug, "Boshlang‘ich holat", files)
                    if changed_files:
                        to_save = {p: working_files[p] for p in changed_files if p in working_files}
                        if migrated and "index.html" in files and "index.html" not in to_save:
                            to_save["index.html"] = working_files["index.html"]
                        upsert_project_files(slug, to_save)
                    for dp in deleted_files:
                        delete_project_file_db(slug, dp)
                    label = user_msg[:60] + ("..." if len(user_msg) > 60 else "")
                    new_version = save_version_snapshot(slug, label, working_files)
                except Exception as db_exc:
                    print(f"[DB Save ERROR] {slug}: {db_exc}")
                    yield _sse("error", {"message": "Fayllarni bazaga saqlashda xato yuz berdi."})
                    return

            sync_project_record(
                slug,
                name=new_name,
                live_brief=updated_brief,
                files=working_files if (changed_files or deleted_files) else None,
            )

            final_prose = "".join(prose_parts).strip()
            if not final_prose:
                final_prose = f"Tayyor! O‘zgartirilgan fayllar: {', '.join(changed_files)}." if changed_files else "Tushundim. Yana qanday tafsilot qo‘shamiz?"
            save_message(slug, "assistant", final_prose, changed_files + deleted_files)

            validation = eng.validate_project_files(working_files) if working_files else {"ok": False, "warnings": [], "html_pages": []}
            preview_page = body.active_page if body.active_page in working_files else "index.html"
            preview_html = eng.bundle_preview_html(working_files, preview_page, lead_url) if working_files else ""

            yield _sse(
                "done",
                {
                    "ok": True,
                    "reply": final_prose,
                    "model": used_model,
                    "project_name": new_name or project.get("name", slug),
                    "live_brief": updated_brief,
                    "quick_options": quick_options,
                    "changed_files": changed_files,
                    "deleted_files": deleted_files,
                    "warnings": pending_warnings,
                    "files": working_files,
                    "versions": list_versions_meta(slug),
                    "new_version_id": new_version.get("id") if new_version else None,
                    "validation": validation,
                    "preview_html": preview_html,
                    "site_url": f"{base_url}/sites/{slug}",
                    "lead_endpoint": lead_url,
                },
            )
        finally:
            _release_lock()

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )
