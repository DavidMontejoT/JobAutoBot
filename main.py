from fastapi import FastAPI, Depends, UploadFile, File, Form, BackgroundTasks
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy.orm import Session
from datetime import datetime
import asyncio
import os
import shutil
import json

from database import init_db, get_db, UserConfig, JobOffer
from scrapers.linkedin import scrape_linkedin_jobs
from scrapers.indeed import scrape_indeed_jobs
from scrapers.computrabajo import scrape_computrabajo_jobs
from automation.apply import apply_linkedin_easy_apply, batch_auto_apply
from automation.email_verifier import test_imap_connection, detect_imap_server

CREDENTIALS_FILE = "./data/credentials.json"

app = FastAPI(title="Job AutoBot")
app.mount("/static", StaticFiles(directory="static"), name="static")

CV_UPLOAD_DIR = "./data/cv"
os.makedirs(CV_UPLOAD_DIR, exist_ok=True)
os.makedirs("./data", exist_ok=True)

init_db()

# ─── CONFIG ───────────────────────────────────────────────────────────────────

@app.get("/")
def root():
    return FileResponse("static/index.html")

@app.post("/api/config")
async def save_config(
    country: str = Form(...),
    role: str = Form(...),
    keywords: str = Form(...),
    modality: str = Form("all"),
    experience: str = Form("any"),
    cover_letter: str = Form(""),
    db: Session = Depends(get_db),
):
    config = db.query(UserConfig).first()
    if not config:
        config = UserConfig()
        db.add(config)

    config.country = country
    config.role = role
    config.keywords = keywords
    config.modality = modality
    config.experience = experience
    config.cover_letter = cover_letter
    db.commit()

    return {"status": "ok", "message": "Configuración guardada"}


@app.get("/api/config")
def get_config(db: Session = Depends(get_db)):
    config = db.query(UserConfig).first()
    if not config:
        return {}
    return {
        "country": config.country,
        "role": config.role,
        "keywords": config.keywords,
        "modality": config.modality,
        "experience": config.experience,
        "cover_letter": config.cover_letter,
        "cv_filename": config.cv_filename,
    }


@app.get("/api/cvs")
def list_cvs(db: Session = Depends(get_db)):
    """List all uploaded CVs with active status."""
    config = db.query(UserConfig).first()
    active_cv = config.cv_filename if config else None

    files = []
    if os.path.exists(CV_UPLOAD_DIR):
        for fname in sorted(os.listdir(CV_UPLOAD_DIR), reverse=True):
            fpath = os.path.join(CV_UPLOAD_DIR, fname)
            stat = os.stat(fpath)
            # Strip timestamp prefix to get original name
            parts = fname.split("_", 3)
            display_name = parts[3] if len(parts) == 4 else fname
            files.append({
                "filename": fname,
                "display_name": display_name,
                "size_kb": round(stat.st_size / 1024, 1),
                "uploaded_at": datetime.fromtimestamp(stat.st_mtime).strftime("%d/%m/%Y %H:%M"),
                "active": fname == active_cv,
            })
    return files


@app.post("/api/upload-cv")
async def upload_cv(
    cv: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    filename = f"cv_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{cv.filename}"
    filepath = os.path.join(CV_UPLOAD_DIR, filename)

    with open(filepath, "wb") as f:
        shutil.copyfileobj(cv.file, f)

    config = db.query(UserConfig).first()
    if not config:
        config = UserConfig()
        db.add(config)
    config.cv_filename = filename
    db.commit()

    return {"status": "ok", "filename": filename}


@app.post("/api/cvs/select")
def select_cv(payload: dict, db: Session = Depends(get_db)):
    """Set a previously uploaded CV as active."""
    filename = payload.get("filename")
    filepath = os.path.join(CV_UPLOAD_DIR, filename)
    if not os.path.exists(filepath):
        return JSONResponse(status_code=404, content={"error": "CV not found"})

    config = db.query(UserConfig).first()
    if not config:
        config = UserConfig()
        db.add(config)
    config.cv_filename = filename
    db.commit()
    return {"status": "ok"}


@app.delete("/api/cvs/{filename}")
def delete_cv(filename: str, db: Session = Depends(get_db)):
    """Delete an uploaded CV."""
    filepath = os.path.join(CV_UPLOAD_DIR, filename)
    if os.path.exists(filepath):
        os.remove(filepath)

    config = db.query(UserConfig).first()
    if config and config.cv_filename == filename:
        # Switch to another CV if available, else clear
        remaining = [f for f in os.listdir(CV_UPLOAD_DIR) if f != filename]
        config.cv_filename = remaining[0] if remaining else None
        db.commit()

    return {"status": "ok"}

# ─── JOBS ─────────────────────────────────────────────────────────────────────

@app.get("/api/jobs")
def get_jobs(
    status: str = "all",
    source: str = "all",
    db: Session = Depends(get_db)
):
    query = db.query(JobOffer)
    if status != "all":
        query = query.filter(JobOffer.status == status)
    if source != "all":
        query = query.filter(JobOffer.source == source)

    jobs = query.order_by(JobOffer.found_at.desc()).limit(100).all()
    return [
        {
            "id": j.id,
            "title": j.title,
            "company": j.company,
            "location": j.location,
            "url": j.url,
            "source": j.source,
            "salary": j.salary,
            "status": j.status,
            "match_score": j.match_score,
            "found_at": j.found_at.isoformat() if j.found_at else None,
            "applied_at": j.applied_at.isoformat() if j.applied_at else None,
            "notes": j.notes,
        }
        for j in jobs
    ]


@app.get("/api/stats")
def get_stats(db: Session = Depends(get_db)):
    total = db.query(JobOffer).count()
    applied = db.query(JobOffer).filter(JobOffer.status == "applied").count()
    new = db.query(JobOffer).filter(JobOffer.status == "new").count()
    interview = db.query(JobOffer).filter(JobOffer.status == "interview").count()
    ignored = db.query(JobOffer).filter(JobOffer.status == "ignored").count()
    return {
        "total": total,
        "applied": applied,
        "new": new,
        "interview": interview,
        "ignored": ignored,
    }


@app.post("/api/jobs/{job_id}/status")
def update_job_status(
    job_id: int,
    payload: dict,
    db: Session = Depends(get_db)
):
    job = db.query(JobOffer).filter(JobOffer.id == job_id).first()
    if not job:
        return JSONResponse(status_code=404, content={"error": "Job not found"})

    job.status = payload.get("status", job.status)
    job.notes = payload.get("notes", job.notes)
    if payload.get("status") == "applied":
        job.applied_at = datetime.utcnow()
    db.commit()
    return {"status": "ok"}


# ─── SCAN ─────────────────────────────────────────────────────────────────────

scanning_state = {"running": False, "progress": [], "found": 0}


async def run_scan(config: UserConfig, db_session):
    global scanning_state
    scanning_state["running"] = True
    scanning_state["progress"] = []
    scanning_state["found"] = 0

    # Support comma-separated countries and roles
    countries = [c.strip() for c in (config.country or "colombia").split(",") if c.strip()]
    roles = [r.strip() for r in (config.keywords or config.role or "").split(",") if r.strip()]

    if not roles:
        scanning_state["progress"].append("✗ No hay roles configurados")
        scanning_state["running"] = False
        return

    sources = [
        ("LinkedIn", scrape_linkedin_jobs),
        ("Indeed", scrape_indeed_jobs),
        ("Computrabajo", scrape_computrabajo_jobs),
    ]

    existing_urls = {j.url for j in db_session.query(JobOffer.url).all()}
    new_count = 0

    scanning_state["progress"].append(
        f"Buscando: {len(roles)} rol(es) en {len(countries)} país(es)..."
    )

    for country in countries:
        for role in roles:
            for name, scraper in sources:
                scanning_state["progress"].append(f"🔍 {name} · {role} · {country}...")
                try:
                    jobs = await scraper(role, country)
                    added = 0
                    for j in jobs:
                        if j["url"] and j["url"] not in existing_urls:
                            score = sum(1 for kw in role.lower().split() if kw in j["title"].lower()) * 20
                            offer = JobOffer(
                                title=j["title"],
                                company=j["company"],
                                location=j["location"],
                                url=j["url"],
                                source=j["source"],
                                salary=j["salary"],
                                description=j.get("description", ""),
                                status="new",
                                match_score=min(score, 100),
                            )
                            db_session.add(offer)
                            existing_urls.add(j["url"])
                            added += 1
                            new_count += 1

                    db_session.commit()
                    scanning_state["progress"].append(f"✓ {name}: {added} nuevas")
                except Exception as e:
                    scanning_state["progress"].append(f"✗ {name}: {str(e)[:60]}")

    scanning_state["found"] = new_count
    scanning_state["progress"].append(f"✅ Escaneo completo — {new_count} nuevas ofertas encontradas.")
    scanning_state["running"] = False


@app.post("/api/scan")
async def start_scan(background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    global scanning_state
    if scanning_state["running"]:
        return {"status": "already_running"}

    config = db.query(UserConfig).first()
    if not config or not config.keywords:
        return JSONResponse(status_code=400, content={"error": "Configura el bot primero"})

    # Pass a new db session for background task
    from database import SessionLocal
    bg_db = SessionLocal()
    bg_config = bg_db.query(UserConfig).first()

    background_tasks.add_task(run_scan, bg_config, bg_db)
    return {"status": "started"}


@app.get("/api/scan/status")
def scan_status():
    return scanning_state


# ─── CREDENTIALS ──────────────────────────────────────────────────────────────

def load_credentials() -> dict:
    if os.path.exists(CREDENTIALS_FILE):
        with open(CREDENTIALS_FILE) as f:
            return json.load(f)
    return {}


def save_credentials(data: dict):
    os.makedirs("./data", exist_ok=True)
    with open(CREDENTIALS_FILE, "w") as f:
        json.dump(data, f)


@app.get("/api/credentials")
def get_credentials():
    creds = load_credentials()
    # Never send password back — just confirm it's set
    # Auto-detect IMAP server for display
    email_addr = creds.get("linkedin_email", "")
    auto_host, auto_port = detect_imap_server(email_addr) if email_addr else ("", 993)

    return {
        "linkedin_email": email_addr,
        "has_password": bool(creds.get("linkedin_password")),
        "has_imap_pass": bool(creds.get("email_imap_pass")),
        "imap_host": creds.get("imap_host", auto_host),
        "imap_port": creds.get("imap_port", auto_port),
        "name": creds.get("name", ""),
        "phone": creds.get("phone", ""),
        "city": creds.get("city", ""),
        "years_experience": creds.get("years_experience", ""),
        "salary_expectation": creds.get("salary_expectation", ""),
        "linkedin_url": creds.get("linkedin_url", ""),
        "auto_apply_limit": creds.get("auto_apply_limit", 10),
    }


@app.post("/api/credentials")
async def update_credentials(payload: dict):
    creds = load_credentials()
    if payload.get("linkedin_password"):
        creds["linkedin_password"] = payload["linkedin_password"]
    if payload.get("email_imap_pass"):
        creds["email_imap_pass"] = payload["email_imap_pass"]
    for field in ["linkedin_email", "name", "phone", "city",
                  "years_experience", "salary_expectation", "linkedin_url",
                  "auto_apply_limit", "imap_host", "imap_port"]:
        if field in payload:
            creds[field] = payload[field]
    save_credentials(creds)
    return {"status": "ok"}


@app.post("/api/credentials/test-imap")
async def test_imap(payload: dict):
    """Test IMAP connection with provided credentials."""
    email_addr = payload.get("email", "")
    imap_pass = payload.get("imap_pass", "")
    imap_host = payload.get("imap_host", "")
    imap_port = int(payload.get("imap_port", 993))

    if not email_addr or not imap_pass:
        return JSONResponse(status_code=400, content={"error": "Faltan email o contraseña"})

    result = test_imap_connection(email_addr, imap_pass, imap_host, imap_port)
    return result


# ─── APPLY ────────────────────────────────────────────────────────────────────

auto_apply_state = {"running": False, "progress": [], "success": 0, "failed": 0, "total": 0}


@app.post("/api/jobs/{job_id}/apply")
async def apply_to_job(
    job_id: int,
    payload: dict = {},
    db: Session = Depends(get_db),
):
    job = db.query(JobOffer).filter(JobOffer.id == job_id).first()
    if not job:
        return JSONResponse(status_code=404, content={"error": "Job not found"})

    config = db.query(UserConfig).first()
    cv_path = os.path.join(CV_UPLOAD_DIR, config.cv_filename) if config and config.cv_filename else None

    if not cv_path or not os.path.exists(cv_path):
        return JSONResponse(status_code=400, content={"error": "No hay CV cargado. Ve al paso 3 del wizard."})

    creds = load_credentials()
    if not creds.get("linkedin_email") or not creds.get("linkedin_password"):
        return JSONResponse(status_code=400, content={
            "error": "Configura tus credenciales de LinkedIn en Configuración → Credenciales"
        })

    # Mark as applying
    job.status = "applying"
    db.commit()

    result = await apply_linkedin_easy_apply(
        job_url=job.url,
        cv_path=cv_path,
        cover_letter=config.cover_letter or "",
        linkedin_email=creds["linkedin_email"],
        linkedin_password=creds["linkedin_password"],
        user_profile=creds,
        headless=False,
    )

    job.status = "applied" if result["success"] else "new"
    if result["success"]:
        job.applied_at = datetime.utcnow()
        job.notes = result["message"]
    db.commit()

    return {"status": "ok" if result["success"] else "error", **result}


async def run_auto_apply(jobs: list, config, creds: dict, cv_path: str):
    global auto_apply_state
    auto_apply_state["running"] = True
    auto_apply_state["progress"] = []
    auto_apply_state["success"] = 0
    auto_apply_state["failed"] = 0
    auto_apply_state["total"] = len(jobs)

    from database import SessionLocal
    db = SessionLocal()

    def on_progress(msg: str):
        auto_apply_state["progress"].append(msg)

    results = await batch_auto_apply(
        jobs=[{"id": j.id, "title": j.title, "company": j.company, "url": j.url} for j in jobs],
        cv_path=cv_path,
        cover_letter=config.cover_letter or "",
        linkedin_email=creds["linkedin_email"],
        linkedin_password=creds["linkedin_password"],
        user_profile=creds,
        on_progress=on_progress,
        delay_between=45.0,
    )

    for r in results:
        job_id = r["job"]["id"]
        job = db.query(JobOffer).filter(JobOffer.id == job_id).first()
        if job:
            if r["success"]:
                job.status = "applied"
                job.applied_at = datetime.utcnow()
                job.notes = r["message"]
                auto_apply_state["success"] += 1
            else:
                job.status = "new"
                job.notes = r["message"]
                auto_apply_state["failed"] += 1
        db.commit()

    db.close()
    auto_apply_state["running"] = False
    auto_apply_state["progress"].append(
        f"✅ Completado: {auto_apply_state['success']} enviadas, {auto_apply_state['failed']} fallidas"
    )


@app.post("/api/auto-apply")
async def start_auto_apply(
    payload: dict,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    global auto_apply_state
    if auto_apply_state["running"]:
        return {"status": "already_running"}

    config = db.query(UserConfig).first()
    creds = load_credentials()

    if not creds.get("linkedin_email") or not creds.get("linkedin_password"):
        return JSONResponse(status_code=400, content={"error": "Configura tus credenciales primero"})

    cv_path = os.path.join(CV_UPLOAD_DIR, config.cv_filename) if config and config.cv_filename else None
    if not cv_path or not os.path.exists(cv_path):
        return JSONResponse(status_code=400, content={"error": "No hay CV cargado"})

    limit = int(payload.get("limit", creds.get("auto_apply_limit", 10)))
    from database import SessionLocal
    bg_db = SessionLocal()
    jobs = bg_db.query(JobOffer).filter(
        JobOffer.status == "new",
        JobOffer.source == "linkedin",
    ).order_by(JobOffer.match_score.desc()).limit(limit).all()

    if not jobs:
        return JSONResponse(status_code=400, content={"error": "No hay ofertas nuevas de LinkedIn para aplicar"})

    bg_config = bg_db.query(UserConfig).first()
    background_tasks.add_task(run_auto_apply, jobs, bg_config, creds, cv_path)
    return {"status": "started", "total": len(jobs)}


@app.get("/api/auto-apply/status")
def auto_apply_status():
    return auto_apply_state
