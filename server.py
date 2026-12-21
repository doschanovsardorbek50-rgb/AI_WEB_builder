import os
import re
import secrets
from pathlib import Path
from typing import Optional

import httpx
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

load_dotenv(Path(__file__).resolve().parent / ".env", override=True)

SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
if SUPABASE_URL.endswith("/rest/v1"):
    SUPABASE_URL = SUPABASE_URL[: -len("/rest/v1")].rstrip("/")

SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
ADMIN_API_KEY = os.getenv("ADMIN_API_KEY", "").strip()

app = FastAPI(title="AI Veb-Ilova Backend")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
    allow_headers=["*"],
)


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


@app.get("/health")
def health_check():
    return {"status": "ok"}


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

