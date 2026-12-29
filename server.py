import base64
import hmac
import io
import json
import os
import re
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, Response, StreamingResponse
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
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "").strip()
ADMIN_API_KEY = os.getenv("ADMIN_API_KEY", "").strip()
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()

MAX_IMAGE_BYTES = 4 * 1024 * 1024
MAX_IMAGES = 3
MAX_TOTAL_CONTEXT_CHARS = 180_000
VALID_LEAD_STATUSES = {"yangi", "bog'lanildi", "yakunlandi", "bekor qilindi"}
# 503 / vaqtinchalik yuklama paytida kutib qayta urinish oraliqlari (soniya)
RETRY_DELAYS_503 = (3, 6)

app = FastAPI(title="AI Web Studio v2")

# iframe (srcdoc -> Origin: null) va tashqi sahifalardan ariza qabul qilish uchun
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

# ---------------- AUTH ---------------- #


def verify_admin_key(x_admin_key: str | None = Header(default=None)):
    if not ADMIN_API_KEY:
        return True
    provided = (x_admin_key or "").strip()
    if not provided or not hmac.compare_digest(provided, ADMIN_API_KEY):
        raise HTTPException(
            status_code=401,
            detail="Studiyaga kirish kaliti (ADMIN_API_KEY) noto‘g‘ri yoki kiritilmagan.",
        )
    return True


# ---------------- SUPABASE REST HELPERS ---------------- #


def _sb_headers(prefer: str = "") -> dict[str, str]:
    if not SUPABASE_URL or not SUPABASE_SERVICE_ROLE_KEY:
        raise HTTPException(
            status_code=500,
            detail="Serverda SUPABASE_URL yoki SUPABASE_SERVICE_ROLE_KEY sozlanmagan.",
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
        raise HTTPException(
            status_code=502,
            detail=f"Supabase xatosi ({resp.status_code}): {resp.text[:400]}",
        )
    if not resp.text.strip():
        return None
    return resp.json()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_project_row(slug: str) -> dict[str, Any] | None:
    rows = _sb_req(
        "GET",
        f"projects?slug=eq.{quote(slug, safe='')}&select=*&limit=1",
    )
    if isinstance(rows, list) and rows:
        return rows[0]
    return None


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
        {
            "project_slug": slug,
            "file_path": path,
            "content": content,
            "updated_at": stamp,
        }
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
    if isinstance(rows, list) and rows:
        return rows[0]
    return None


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


def save_message(
    slug: str, role: str, content: str, changed_files: list[str] | None = None
):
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
        patch["telegram_chat_id"] = telegram_chat_id.strip() or None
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
    """
    Loyiha fayllarini oladi. Agar eski (v1) bir faylli sayt bo'lsa,
    html_code ni avtomatik index.html sifatida ochadi.
    Qaytaradi: (files_dict, migrated_from_legacy)
    """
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


def lead_url_for_request(request: Request, slug: str) -> str:
    base = str(request.base_url).rstrip("/")
    return f"{base}/api/leads/{slug}"


def send_telegram_lead_alert(
    chat_id: str, project_name: str, slug: str, customer: str, phone: str, note: str
):
    if not TELEGRAM_BOT_TOKEN or not chat_id:
        return
    esc = lambda s: str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    text = (
        f"📩 <b>Yangi ariza — {esc(project_name)}</b>\n"
        f"🌐 Sayt: <code>{esc(slug)}</code>\n\n"
        f"👤 Ism: <b>{esc(customer)}</b>\n"
        f"📞 Telefon: <code>{esc(phone)}</code>\n"
    )
    if note.strip():
        text += f"📝 Izoh:\n{esc(note.strip()[:2000])}\n"

    try:
        with httpx.Client(timeout=10.0) as client:
            client.post(
                f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
                json={
                    "chat_id": chat_id,
                    "text": text,
                    "parse_mode": "HTML",
                    "disable_web_page_preview": True,
                },
            )
    except Exception:
        pass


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


# ---------------- PUBLIC ROUTES ---------------- #


@app.get("/api/health")
def health():
    return {
        "ok": True,
        "service": "AI Web Studio v2",
        "supabase_configured": bool(SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY),
        "gemini_configured": bool(GEMINI_API_KEY),
        "model": GEMINI_MODEL or "not-set",
        "auth_required": bool(ADMIN_API_KEY),
    }


@app.get("/")
def serve_studio():
    index_file = STATIC_DIR / "index.html"
    if not index_file.exists():
        return HTMLResponse(
            "<h2>AI Web Studio v2 backend ishlayapti!</h2>"
            "<p>Endi <code>static/index.html</code> faylini joylang.</p>",
            status_code=200,
        )
    return FileResponse(str(index_file), media_type="text/html; charset=utf-8")


@app.get("/sites/{slug}")
def serve_published_site_root(slug: str, request: Request):
    project = get_project_row(slug)
    if not project:
        return HTMLResponse("<h2>Sayt topilmadi</h2>", status_code=404)

    files, migrated = load_effective_files(slug, project)
    lead_url = lead_url_for_request(request, slug)

    if migrated or ("index.html" in files and len(files) == 1):
        raw_html = files.get("index.html", "")
        if not raw_html.strip():
            return HTMLResponse("<h2>Bu loyiha hali yaratilmagan.</h2>", status_code=404)
        out = eng.render_published_page({"index.html": raw_html}, slug, "index.html", lead_url)
        return HTMLResponse(out)

    if "index.html" not in files:
        return HTMLResponse("<h2>index.html topilmadi.</h2>", status_code=404)

    out = eng.render_published_page(files, slug, "index.html", lead_url)
    return HTMLResponse(out)


@app.get("/sites/{slug}/{subpath:path}")
def serve_published_site_file(slug: str, subpath: str, request: Request):
    if not subpath or subpath.endswith("/"):
        return serve_published_site_root(slug, request)

    project = get_project_row(slug)
    if not project:
        return HTMLResponse("<h2>Sayt topilmadi</h2>", status_code=404)

    try:
        safe_path = eng.sanitize_file_path(subpath)
    except ValueError:
        return Response("Noto‘g‘ri yo‘l", status_code=400)

    files, _ = load_effective_files(slug, project)
    if safe_path not in files:
        return Response("Fayl topilmadi", status_code=404)

    if safe_path.endswith(".html"):
        lead_url = lead_url_for_request(request, slug)
        out = eng.render_published_page(files, slug, safe_path, lead_url)
        return HTMLResponse(out)

    return Response(content=files[safe_path], media_type=eng.guess_mime_type(safe_path))


@app.post("/api/leads/{slug}")
def submit_lead(slug: str, body: LeadIn):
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
        send_telegram_lead_alert(
            tg_id, str(project.get("name") or slug), slug, name, phone, note
        )

    lead_id = rows[0].get("id") if isinstance(rows, list) and rows else None
    return {"ok": True, "id": lead_id}


# ---------------- STUDIO / ADMIN API ---------------- #


@app.post("/api/auth/verify", dependencies=[Depends(verify_admin_key)])
def verify_key_endpoint():
    return {"ok": True, "auth_required": bool(ADMIN_API_KEY)}


@app.get("/api/projects", dependencies=[Depends(verify_admin_key)])
def list_projects(request: Request):
    rows = _sb_req(
        "GET",
        "projects?select=slug,name,telegram_chat_id,is_multifile,live_brief,created_at,updated_at&order=updated_at.desc.nullslast,created_at.desc",
    )
    projects = rows if isinstance(rows, list) else []
    base = str(request.base_url).rstrip("/")
    for p in projects:
        s = p.get("slug", "")
        p["site_url"] = f"{base}/sites/{s}"
        p["lead_endpoint"] = f"{base}/api/leads/{s}"
    return {"projects": projects}


@app.post("/api/projects", dependencies=[Depends(verify_admin_key)])
def create_project(body: CreateProjectIn, request: Request):
    slug = make_unique_slug(body.slug or body.name)
    record = {
        "slug": slug,
        "name": body.name.strip()[:120],
        "telegram_chat_id": (body.telegram_chat_id or "").strip() or None,
        "html_code": "",
        "live_brief": {},
        "is_multifile": True,
        "updated_at": now_iso(),
    }
    _sb_req("POST", "projects", json_body=record, prefer="return=representation")
    welcome = (
        f"Salom! **{body.name.strip()}** loyihasi uchun **AI Web Studio v2** tayyor.\n\n"
        "Qanday sayt qurmoqchisiz? G‘oyangizni yozing yoki namuna skrinshot tashlang — "
        "men loyihani toza fayllarga (`index.html`, `css/style.css`, `js/data.js`, `js/app.js`) bo‘lib yaratib beraman."
    )
    save_message(slug, "assistant", welcome, [])
    base = str(request.base_url).rstrip("/")
    return {
        "ok": True,
        "slug": slug,
        "name": record["name"],
        "site_url": f"{base}/sites/{slug}",
        "lead_endpoint": f"{base}/api/leads/{slug}",
    }


@app.get("/api/projects/{slug}", dependencies=[Depends(verify_admin_key)])
def get_project_workspace(slug: str, request: Request):
    project = get_project_row(slug)
    if not project:
        raise HTTPException(status_code=404, detail="Loyiha topilmadi.")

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
            msg_text = (
                f"**{project.get('name', slug)}** loyihasi bo‘sh. Qanday sayt yaratamiz?"
            )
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
    base = str(request.base_url).rstrip("/")
    validation = eng.validate_project_files(files) if files else {"ok": False, "file_count": 0, "warnings": [], "html_pages": []}
    preview_html = eng.bundle_preview_html(files, "index.html", lead_url) if files else ""

    return {
        "project": {
            "slug": project.get("slug"),
            "name": project.get("name"),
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


@app.patch("/api/projects/{slug}", dependencies=[Depends(verify_admin_key)])
def update_project_meta(slug: str, body: UpdateProjectIn):
    if not get_project_row(slug):
        raise HTTPException(status_code=404, detail="Loyiha topilmadi.")
    sync_project_record(
        slug,
        name=body.name,
        telegram_chat_id=body.telegram_chat_id,
        live_brief=body.live_brief,
    )
    return {"ok": True}


@app.delete("/api/projects/{slug}", dependencies=[Depends(verify_admin_key)])
def delete_project(slug: str):
    if not get_project_row(slug):
        raise HTTPException(status_code=404, detail="Loyiha topilmadi.")
    q = quote(slug, safe="")
    _sb_req("DELETE", f"project_files?project_slug=eq.{q}")
    _sb_req("DELETE", f"project_versions?project_slug=eq.{q}")
    _sb_req("DELETE", f"studio_messages?project_slug=eq.{q}")
    _sb_req("DELETE", f"projects?slug=eq.{q}")
    return {"ok": True}


@app.put("/api/projects/{slug}/files", dependencies=[Depends(verify_admin_key)])
def save_single_file(slug: str, body: SaveFileIn, request: Request):
    project = get_project_row(slug)
    if not project:
        raise HTTPException(status_code=404, detail="Loyiha topilmadi.")
    try:
        safe_path = eng.sanitize_file_path(body.file_path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    files, migrated = load_effective_files(slug, project)
    if migrated:
        upsert_project_files(slug, files)
    files[safe_path] = body.content
    upsert_project_files(slug, {safe_path: body.content})
    sync_project_record(slug, files=files)

    version_row = None
    if body.create_snapshot:
        version_row = save_version_snapshot(slug, f"Qo‘lda tahrir: {safe_path}", files)

    lead_url = lead_url_for_request(request, slug)
    return {
        "ok": True,
        "file_path": safe_path,
        "validation": eng.validate_project_files(files),
        "preview_html": eng.bundle_preview_html(files, "index.html", lead_url),
        "version": version_row,
        "versions": list_versions_meta(slug),
    }


@app.post("/api/projects/{slug}/files/delete", dependencies=[Depends(verify_admin_key)])
def delete_single_file(slug: str, body: DeleteFileIn, request: Request):
    project = get_project_row(slug)
    if not project:
        raise HTTPException(status_code=404, detail="Loyiha topilmadi.")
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


@app.post("/api/projects/{slug}/preview", dependencies=[Depends(verify_admin_key)])
def render_preview(slug: str, body: PreviewIn, request: Request):
    project = get_project_row(slug)
    if not project:
        raise HTTPException(status_code=404, detail="Loyiha topilmadi.")
    files, _ = load_effective_files(slug, project)
    if body.draft_files:
        for k, v in body.draft_files.items():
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


@app.get("/api/projects/{slug}/export", dependencies=[Depends(verify_admin_key)])
def export_project_zip(slug: str):
    project = get_project_row(slug)
    if not project:
        raise HTTPException(status_code=404, detail="Loyiha topilmadi.")
    files, _ = load_effective_files(slug, project)
    if not files:
        raise HTTPException(status_code=400, detail="Yuklab olish uchun fayllar yo‘q.")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path, content in sorted(files.items()):
            zf.writestr(path, content.encode("utf-8"))
        zf.writestr(
            "README.txt",
            f"{project.get('name', slug)} — AI Web Studio v2 bilan yaratilgan.\n"
            "index.html faylini brauzerda ochishingiz yoki istalgan hostingga joylashingiz mumkin.\n",
        )
    buf.seek(0)
    return Response(
        content=buf.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{slug}.zip"'},
    )


@app.post(
    "/api/projects/{slug}/versions/{version_id}/restore",
    dependencies=[Depends(verify_admin_key)],
)
def restore_version(slug: str, version_id: str, request: Request):
    project = get_project_row(slug)
    if not project:
        raise HTTPException(status_code=404, detail="Loyiha topilmadi.")
    rows = _sb_req(
        "GET",
        f"project_versions?id=eq.{quote(version_id, safe='')}&project_slug=eq.{quote(slug, safe='')}&select=*&limit=1",
    )
    if not isinstance(rows, list) or not rows:
        raise HTTPException(status_code=404, detail="Versiya topilmadi.")

    snap = rows[0].get("files_snapshot") or {}
    if not isinstance(snap, dict) or not snap:
        raise HTTPException(status_code=400, detail="Versiya snapshot bo‘sh.")

    # Eski fayllarni tozalab snapshot bilan almashtiramiz
    _sb_req("DELETE", f"project_files?project_slug=eq.{quote(slug, safe='')}")
    upsert_project_files(slug, snap)
    sync_project_record(slug, files=snap)
    label = str(rows[0].get("label") or "oldingi versiya")
    save_message(slug, "assistant", f"↩️ Loyiha **«{label}»** versiyasiga qaytarildi.", sorted(snap.keys()))

    lead_url = lead_url_for_request(request, slug)
    return {
        "ok": True,
        "files": snap,
        "messages": list_messages(slug, limit=100),
        "versions": list_versions_meta(slug),
        "validation": eng.validate_project_files(snap),
        "preview_html": eng.bundle_preview_html(snap, "index.html", lead_url),
    }


# ---------------- LEADS ADMIN API ---------------- #


@app.get("/api/leads", dependencies=[Depends(verify_admin_key)])
def list_leads(project_slug: str | None = Query(default=None)):
    query = "leads?select=*&order=created_at.desc&limit=200"
    if project_slug:
        query += f"&project_slug=eq.{quote(project_slug, safe='')}"
    rows = _sb_req("GET", query)
    return {"leads": rows if isinstance(rows, list) else []}


@app.patch("/api/leads/{lead_id}", dependencies=[Depends(verify_admin_key)])
def update_lead_status(lead_id: str, body: LeadStatusIn):
    status_val = body.status.strip().lower()
    if status_val not in VALID_LEAD_STATUSES:
        raise HTTPException(status_code=400, detail="Noto‘g‘ri ariza holati.")
    _sb_req(
        "PATCH",
        f"leads?id=eq.{quote(lead_id, safe='')}",
        json_body={"status": status_val},
        prefer="return=minimal",
    )
    return {"ok": True, "status": status_val}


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

    # Muhim fayllarni birinchi navbatda kiritamiz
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
        mime = (img.mime_type or "image/png").strip()
        if "," in raw and raw.startswith("data:"):
            head, raw = raw.split(",", 1)
            m = re.match(r"^data:([^;]+);base64", head)
            if m:
                mime = m.group(1)
        try:
            data = base64.b64decode(raw, validate=False)
        except Exception:
            continue
        if len(data) == 0 or len(data) > MAX_IMAGE_BYTES:
            continue
        parts.append(types.Part.from_bytes(data=data, mime_type=mime))
    return parts


@app.post("/api/projects/{slug}/chat", dependencies=[Depends(verify_admin_key)])
def studio_chat_stream(slug: str, body: ChatIn, request: Request):
    project = get_project_row(slug)
    if not project:
        raise HTTPException(status_code=404, detail="Loyiha topilmadi.")
    if not GEMINI_API_KEY:
        raise HTTPException(status_code=500, detail="Serverda GEMINI_API_KEY sozlanmagan.")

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
    base_url = str(request.base_url).rstrip("/")
    raw_models = GEMINI_MODEL or "gemini-2.5-flash"
    model_candidates = [m.strip() for m in raw_models.split(",") if m.strip()]

    files, migrated = load_effective_files(slug, project)
    had_existing_files = bool(files)
    old_versions = list_versions_meta(slug, limit=1)
    live_brief = project.get("live_brief") or {}
    history_rows = list_messages(slug, limit=16)

    # Foydalanuvchi xabarini DB ga saqlaymiz
    stored_user_text = user_msg
    if body.selected_element:
        sel = body.selected_element.get("selector") or body.selected_element.get("tag") or "element"
        stored_user_text = f"[Tanlangan element: `{sel}`]\n{user_msg}"
    if body.images:
        stored_user_text = f"[+{len(body.images)} ta rasm biriktirildi]\n{stored_user_text}"
    save_message(slug, "user", stored_user_text, [])

    # Tarix va kontekstni tayyorlash
    history_text = "\n\n".join(
        f"{'Foydalanuvchi' if r.get('role') == 'user' else 'AI Studiya'}: {str(r.get('content') or '')[:1500]}"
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

    def event_stream():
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
                mode = "patch" if tag == "file_patch" else "write"
                emitted_events.append(_sse("file_start", {"path": p, "mode": mode}))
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
                    parsed = json.loads(raw)
                    updated_brief = eng.merge_live_brief(updated_brief, parsed)
                except Exception:
                    pass
                return

            if tag == "project_meta":
                try:
                    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", content.strip(), flags=re.I)
                    parsed = json.loads(raw)
                    nm = str(parsed.get("name") or "").strip()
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
                msg = str(exc)
                pending_warnings.append(msg)
                emitted_events.append(_sse("file_warning", {"path": raw_path, "message": msg}))
                return

            if tag == "file_write":
                clean_code = eng._strip_code_fences(content)
                working_files[safe_path] = clean_code
                created_any_file = True
                if safe_path not in changed_files:
                    changed_files.append(safe_path)
                emitted_events.append(
                    _sse(
                        "file_applied",
                        {
                            "path": safe_path,
                            "mode": "write",
                            "ok": True,
                            "info": f"{len(clean_code.splitlines())} qator",
                        },
                    )
                )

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
                    emitted_events.append(
                        _sse(
                            "file_applied",
                            {
                                "path": safe_path,
                                "mode": "patch",
                                "ok": True,
                                "info": f"{applied_cnt} ta nuqtali o‘zgarish",
                            },
                        )
                    )
                for err in errs:
                    w = f"{safe_path}: {err}"
                    pending_warnings.append(w)
                    emitted_events.append(_sse("file_warning", {"path": safe_path, "message": w}))

            elif tag == "file_delete":
                if safe_path == "index.html":
                    return
                if safe_path in working_files:
                    del working_files[safe_path]
                    deleted_files.append(safe_path)
                    emitted_events.append(
                        _sse(
                            "file_applied",
                            {"path": safe_path, "mode": "delete", "ok": True, "info": "O‘chirildi"},
                        )
                    )

        client = genai.Client(api_key=GEMINI_API_KEY)
        config = types.GenerateContentConfig(
            system_instruction=eng.STUDIO_SYSTEM_PROMPT,
            temperature=0.45,
        )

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
                    yield _sse(
                        "status",
                        {
                            "text": (
                                f"{model_name} band ({retry_reason}), "
                                f"{delay} soniyadan keyin qayta urinib ko‘rilmoqda "
                                f"({attempt}/{len(RETRY_DELAYS_503)})..."
                            )
                        },
                    )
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
                    stream = client.models.generate_content_stream(
                        model=model_name,
                        contents=contents,
                        config=config,
                    )
                    for chunk in stream:
                        cands = getattr(chunk, "candidates", None) or []
                        for c in cands:
                            fr = str(getattr(c, "finish_reason", "") or "").upper()
                            if "MAX_TOKENS" in fr:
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
                    is_overload = any(
                        k in err_upper
                        for k in (
                            "503",
                            "504",
                            "500",
                            "UNAVAILABLE",
                            "DEADLINE_EXCEEDED",
                            "INTERNAL",
                            "HIGH DEMAND",
                            "OVERLOADED",
                        )
                    )

                    if not prose_parts and not created_any_file:
                        if is_missing:
                            yield _sse(
                                "status",
                                {"text": f"{model_name} topilmadi (404), zaxira modelga o‘tilmoqda..."},
                            )
                            move_to_next_model = True
                            break

                        if is_overload and attempt < len(RETRY_DELAYS_503):
                            if "503" in err_upper or "UNAVAILABLE" in err_upper or "HIGH DEMAND" in err_upper:
                                retry_reason = "503 yuklama"
                            elif "504" in err_upper or "DEADLINE_EXCEEDED" in err_upper:
                                retry_reason = "taym-aut"
                            else:
                                retry_reason = "server xatosi"
                            continue

                        if is_rate_limit and attempt == 0 and len(RETRY_DELAYS_503) > 0:
                            retry_reason = "429 limit"
                            continue

                        if (is_overload or is_rate_limit) and model_name != model_candidates[-1]:
                            yield _sse(
                                "status",
                                {"text": f"{model_name} hali ham band, zaxira modelga o‘tilmoqda..."},
                            )
                            move_to_next_model = True
                            break
                    break

            if succeeded:
                break
            if move_to_next_model:
                continue
            break

        if not succeeded:
            yield _sse("error", {"message": f"Gemini API xatosi ({used_model}): {last_err}"})
            return

        if hit_max_tokens or unfinished_tag:
            warn_msg = (
                f"Javob maksimal uzunlikka yetib to‘xtadi ({unfinished_tag or 'MAX_TOKENS'}). "
                "«Davom ettir» deb yozing yoki katta faylni qismlarga bo‘lishni so‘rang."
            )
            pending_warnings.append(warn_msg)
            yield _sse("file_warning", {"path": unfinished_tag or "stream", "message": warn_msg})

        # Baza va versiyalarni yangilash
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
                label = user_msg[:60]
                if len(user_msg) > 60:
                    label += "..."
                new_version = save_version_snapshot(slug, label, working_files)
            except Exception as db_exc:
                yield _sse("error", {"message": f"Fayllarni bazaga saqlashda xato: {db_exc}"})
                return

        sync_project_record(
            slug,
            name=new_name,
            live_brief=updated_brief,
            files=working_files if (changed_files or deleted_files) else None,
        )

        final_prose = "".join(prose_parts).strip()
        if not final_prose:
            if changed_files:
                final_prose = f"Tayyor! O‘zgartirilgan fayllar: {', '.join(changed_files)}."
            else:
                final_prose = "Tushundim. Yana qanday tafsilot qo‘shamiz?"
        save_message(slug, "assistant", final_prose, changed_files + deleted_files)

        validation = eng.validate_project_files(working_files) if working_files else {"ok": False, "warnings": [], "html_pages": []}
        preview_page = body.active_page if body.active_page in working_files else "index.html"
        preview_html = (
            eng.bundle_preview_html(working_files, preview_page, lead_url)
            if working_files
            else ""
        )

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

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )

