from datetime import datetime, timezone
import os, hashlib, hmac, secrets, re
from dotenv import load_dotenv
from pathlib import Path
import csv, io, json, unicodedata
from contextvars import ContextVar
from sqlalchemy import event
from sqlalchemy.orm import with_loader_criteria, Session as SASession
from fastapi import FastAPI, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, StreamingResponse, Response, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware
from sqlalchemy.orm import Session, joinedload
from sqlalchemy import func
from .database import Base, engine, get_db, SessionLocal
from . import models, schemas
from .services import log

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR.parent / ".env")
app = FastAPI(title="ProcurePilot API", description="Procurement, supplier intelligence and inventory operations", version="1.0.0")
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")

# Tenant context is set from the authenticated session for each request.
_current_company_id: ContextVar[int | None] = ContextVar("current_company_id", default=None)
_TENANT_MODELS = (models.Product, models.Supplier, models.SupplierOffer, models.PurchaseOrder, models.PurchaseOrderItem, models.Activity, models.User)

@event.listens_for(SASession, "do_orm_execute")
def _apply_company_scope(execute_state):
    company_id = _current_company_id.get()
    if company_id is not None and execute_state.is_select:
        for model in _TENANT_MODELS:
            execute_state.statement = execute_state.statement.options(
                with_loader_criteria(model, lambda cls: cls.company_id == company_id, include_aliases=True)
            )

@event.listens_for(SASession, "before_flush")
def _assign_company_scope(session, flush_context, instances):
    company_id = _current_company_id.get()
    if company_id is None:
        return
    for obj in session.new:
        if isinstance(obj, _TENANT_MODELS) and not getattr(obj, "company_id", None):
            obj.company_id = company_id

SESSION_SECRET = os.getenv("SESSION_SECRET", "dev-only-change-this-secret-before-deployment-32chars")

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 310000)
    return salt.hex() + "$" + digest.hex()

def verify_password(password: str, stored: str) -> bool:
    try:
        salt_hex, digest_hex = stored.split("$", 1)
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), 310000)
        return hmac.compare_digest(digest.hex(), digest_hex)
    except (ValueError, TypeError):
        return False

@app.middleware("http")
async def protect_api(request: Request, call_next):
    path = request.url.path
    token = None
    if path.startswith("/api/") and path not in ("/api/auth/login", "/api/auth/logout", "/api/auth/me", "/api/auth/register"):
        user_id = request.session.get("user_id")
        if not user_id:
            return JSONResponse({"detail": "Authentication required"}, status_code=401)
        db = SessionLocal()
        try:
            user = db.get(models.User, user_id)
            if not user or not user.is_active or not user.company_id:
                request.session.clear()
                return JSONResponse({"detail": "Session is no longer valid"}, status_code=401)
            if path.startswith("/api/admin/") and user.role != "admin":
                return JSONResponse({"detail": "Administrator access required"}, status_code=403)
            token = _current_company_id.set(user.company_id)
        finally:
            db.close()
    try:
        return await call_next(request)
    finally:
        if token is not None:
            _current_company_id.reset(token)

# Register session middleware after the auth middleware so the signed session is
# available to the API access-control layer.
IS_PRODUCTION = os.getenv("RENDER", "").lower() == "true" or os.getenv("APP_ENV", "").lower() == "production"
if IS_PRODUCTION and len(SESSION_SECRET) < 32:
    raise RuntimeError("SESSION_SECRET must be at least 32 characters in production.")
app.add_middleware(
    SessionMiddleware,
    secret_key=SESSION_SECRET,
    same_site="lax",
    https_only=IS_PRODUCTION,
    max_age=60 * 60 * 10,
)

def user_payload(user):
    return {"id": user.id, "username": user.username, "full_name": user.full_name,
            "email": user.email, "role": user.role, "is_active": user.is_active, "company_id": user.company_id}

def require_admin(request: Request, db: Session):
    user = db.get(models.User, request.session.get("user_id"))
    if not user or not user.is_active or user.role != "admin":
        raise HTTPException(403, "Administrator access required")
    return user


@app.on_event("startup")
def startup():
    Base.metadata.create_all(bind=engine)
    from sqlalchemy import inspect, text
    additions = {"products": {"brand":"VARCHAR(80) DEFAULT ''", "model":"VARCHAR(120) DEFAULT ''", "processor":"VARCHAR(100) DEFAULT ''", "ram_gb":"INTEGER DEFAULT 0", "storage_gb":"INTEGER DEFAULT 0", "storage_type":"VARCHAR(30) DEFAULT ''", "warranty_months":"INTEGER DEFAULT 0"}, "supplier_offers": {"supplier_sku":"VARCHAR(80) DEFAULT ''", "warranty_months":"INTEGER DEFAULT 0", "quote_notes":"TEXT DEFAULT ''"}, "purchase_orders": {"email_status":"VARCHAR(30) DEFAULT 'not_sent'", "email_sent_at":"TIMESTAMP", "supplier_confirmation":"VARCHAR(30) DEFAULT 'not_requested'", "supplier_confirmation_note":"TEXT DEFAULT ''", "tracking_status":"VARCHAR(30) DEFAULT 'not_dispatched'", "tracking_number":"VARCHAR(120) DEFAULT ''", "expected_delivery_date":"VARCHAR(40) DEFAULT ''", "dispatch_date":"VARCHAR(40) DEFAULT ''", "delivered_at":"TIMESTAMP"}}
    with engine.begin() as conn:
        for table, columns in additions.items():
            existing={c['name'] for c in inspect(engine).get_columns(table)}
            for name, ddl in columns.items():
                if name not in existing: conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))
        conn.execute(text("UPDATE products SET brand='HP', model='ProBook 440', processor='Intel Core i5', ram_gb=16, storage_gb=512, storage_type='SSD', warranty_months=12 WHERE sku='HP-440' AND COALESCE(ram_gb,0)=0"))
        conn.execute(text("UPDATE products SET brand='Lenovo', model='ThinkPad E14', processor='Intel Core i5', ram_gb=8, storage_gb=512, storage_type='SSD', warranty_months=12 WHERE sku='LEN-E14' AND COALESCE(ram_gb,0)=0"))
        conn.execute(text("UPDATE products SET brand='Dell', model='Latitude 5450', processor='Intel Core i5', ram_gb=16, storage_gb=512, storage_type='SSD', warranty_months=12 WHERE sku='DELL-5450' AND COALESCE(ram_gb,0)=0"))
        conn.execute(text("UPDATE supplier_offers SET warranty_months=12 WHERE COALESCE(warranty_months,0)=0 AND product_id IN (SELECT id FROM products WHERE category='Laptops')"))
    # Additive multi-tenant migration. Existing records are assigned to the legacy workspace.
    tenant_tables = ["products", "suppliers", "supplier_offers", "purchase_orders", "purchase_order_items", "activities", "users"]
    with engine.begin() as conn:
        for table in tenant_tables:
            existing = {c["name"] for c in inspect(engine).get_columns(table)}
            if "company_id" not in existing:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN company_id INTEGER REFERENCES companies(id)"))
    bootstrap_admin()
    seed_demo_data()
    # Keep the original tenant assignment for all legacy records.
    with engine.begin() as conn:
        legacy_id = conn.execute(text("SELECT id FROM companies WHERE slug='legacy-workspace'")).scalar()
        if legacy_id:
            for table in tenant_tables:
                conn.execute(text(f"UPDATE {table} SET company_id=:cid WHERE company_id IS NULL"), {"cid": legacy_id})
    # Apply demo laptop attributes after first-time seeding as well as on later boots.
    with engine.begin() as conn:
        conn.execute(text("UPDATE products SET brand='HP', model='ProBook 440', processor='Intel Core i5', ram_gb=16, storage_gb=512, storage_type='SSD', warranty_months=12 WHERE sku='HP-440' AND COALESCE(ram_gb,0)=0"))
        conn.execute(text("UPDATE products SET brand='Lenovo', model='ThinkPad E14', processor='Intel Core i5', ram_gb=8, storage_gb=512, storage_type='SSD', warranty_months=12 WHERE sku='LEN-E14' AND COALESCE(ram_gb,0)=0"))
        conn.execute(text("UPDATE products SET brand='Dell', model='Latitude 5450', processor='Intel Core i5', ram_gb=16, storage_gb=512, storage_type='SSD', warranty_months=12 WHERE sku='DELL-5450' AND COALESCE(ram_gb,0)=0"))
        conn.execute(text("UPDATE supplier_offers SET warranty_months=12 WHERE COALESCE(warranty_months,0)=0 AND product_id IN (SELECT id FROM products WHERE category='Laptops')"))


def bootstrap_admin():
    db = SessionLocal()
    try:
        company = db.query(models.Company).filter_by(slug="legacy-workspace").first()
        if not company:
            company = models.Company(name=os.getenv("COMPANY_NAME", "ProcurePilot Legacy Workspace"), slug="legacy-workspace")
            db.add(company); db.commit(); db.refresh(company)
        username = os.getenv("ADMIN_USERNAME", "admin").strip()
        user = db.query(models.User).filter_by(username=username).first()
        if not user:
            password = os.getenv("ADMIN_PASSWORD", "ChangeMe-2026!")
            user = models.User(username=username, full_name=os.getenv("ADMIN_FULL_NAME", "Workspace Owner"),
                               email="", password_hash=hash_password(password), role="admin", is_active=True, company_id=company.id)
            db.add(user)
        # Existing admin and all pre-migration business data belong to the legacy workspace.
        for model in (models.User, models.Product, models.Supplier, models.SupplierOffer, models.PurchaseOrder, models.PurchaseOrderItem, models.Activity):
            for row in db.query(model).filter(model.company_id.is_(None)).all():
                row.company_id = company.id
        db.commit()
    finally:
        db.close()

def seed_demo_data():
    db = SessionLocal()
    try:
        if db.query(models.Product).count():
            return
        company = db.query(models.Company).filter_by(slug="legacy-workspace").first()
        if not company:
            return
        cid = company.id
        products = [
            models.Product(name="Dell Latitude 5450", sku="DELL-5450", category="Laptops", stock_quantity=5, minimum_stock=15, unit="pcs", unit_cost=62500),
            models.Product(name="HP ProBook 440", sku="HP-440", category="Laptops", stock_quantity=22, minimum_stock=10, unit="pcs", unit_cost=58900),
            models.Product(name="Lenovo ThinkPad E14", sku="LEN-E14", category="Laptops", stock_quantity=3, minimum_stock=12, unit="pcs", unit_cost=55200),
            models.Product(name="Wireless Mouse", sku="ACC-MOUSE", category="Accessories", stock_quantity=50, minimum_stock=20, unit="pcs", unit_cost=450),
            models.Product(name="USB-C Dock", sku="ACC-DOCK", category="Accessories", stock_quantity=8, minimum_stock=10, unit="pcs", unit_cost=7200),
            models.Product(name="27-inch Monitor", sku="MON-27", category="Displays", stock_quantity=18, minimum_stock=8, unit="pcs", unit_cost=14500),
        ]
        suppliers = [
            models.Supplier(name="TechSource India", email="sales@techsource.example", phone="+91 98765 10001", location="Delhi", reliability_score=4.8, delivery_days=3),
            models.Supplier(name="Prime Components", email="orders@primecomponents.example", phone="+91 98765 10002", location="Noida", reliability_score=4.5, delivery_days=5),
            models.Supplier(name="Vertex Wholesale", email="hello@vertex.example", phone="+91 98765 10003", location="Gurugram", reliability_score=4.2, delivery_days=2),
        ]
        for row in products + suppliers:
            row.company_id = cid
        db.add_all(products + suppliers); db.flush()
        offers = [
            (1,1,61200,20),(2,1,59800,12),(3,1,62500,30),
            (1,3,54800,15),(2,3,53900,8),(3,3,55200,25),
            (1,5,7100,20),(2,5,6950,15),(3,5,7350,30),
            (1,2,57500,12),(2,2,58100,30),(3,2,56800,10),
        ]
        db.add_all([models.SupplierOffer(supplier_id=s, product_id=p, unit_price=price, available_quantity=qty, company_id=cid) for s,p,price,qty in offers])
        log(db, "Workspace initialized", "Demo inventory, suppliers and supplier offers were loaded.", company_id=cid)
        db.commit()
    finally:
        db.close()

def _pick(pattern, text, cast=str, default=None, flags=re.I):
    m=re.search(pattern, text, flags)
    if not m: return default
    try: return cast(m.group(1).replace(',', '').strip())
    except (ValueError, TypeError): return default

@app.post("/api/ai/data-entry-draft")
def ai_data_entry_draft(payload: dict, db: Session = Depends(get_db)):
    kind=str(payload.get("kind", "")).strip().lower()
    prompt=str(payload.get("prompt", "")).strip()
    if kind not in ("product", "supplier", "offer"):
        raise HTTPException(422, "Choose product, supplier or supplier product.")
    if len(prompt)<5 or len(prompt)>3000:
        raise HTTPException(422, "Please enter a description between 5 and 3000 characters.")
    # Prefer a real OpenAI model when configured. Keep local extraction as a
    # safe fallback so the app remains usable without an API key.
    openai_key = os.getenv("OPENAI_API_KEY", "").strip()
    if openai_key:
        try:
            from openai import OpenAI
            model_name = os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini"
            if kind == "product":
                fields = {"name":"string", "sku":"string", "category":"string", "stock_quantity":"integer", "minimum_stock":"integer", "unit":"string", "unit_cost":"number", "brand":"string", "model":"string", "processor":"string", "ram_gb":"integer", "storage_gb":"integer", "storage_type":"string", "warranty_months":"integer"}
                context = "Create a company inventory product draft. Do not invent stock, price, warranty, or technical specifications. If absent, use empty strings or zero and list them as missing. You may suggest a SKU from the product name, but mark it as suggested in message."
            elif kind == "supplier":
                fields = {"name":"string", "email":"string", "phone":"string", "location":"string", "reliability_score":"number", "delivery_days":"integer"}
                context = "Create a supplier profile draft. Never invent contact details, location, reliability or delivery promise. Unknown text fields must be empty; unknown numeric fields must be zero and included in missing."
            else:
                fields = {"supplier_name":"string", "product_name":"string", "supplier_sku":"string", "unit_price":"number", "available_quantity":"integer", "warranty_months":"integer", "quote_notes":"string"}
                context = "Create a supplier offer draft. Extract supplier and product names, but do not invent price, quantity, warranty or supplier SKU. Unknown numeric fields must be zero and included in missing."
            instructions = ("You are ProcurePilot's data-entry assistant. Return ONLY a valid JSON object with keys draft, missing, message. "
                "draft must contain every field in this schema and correct primitive types. missing must be an array of field names that are not explicitly provided. "
                + context + " Field schema: " + json.dumps(fields) + " Do not treat examples or assumptions as facts.")
            response = OpenAI(api_key=openai_key).responses.create(
                model=model_name,
                instructions=instructions,
                input=prompt,
                text={"format":{"type":"json_object"}},
                max_output_tokens=700,
            )
            parsed = json.loads(response.output_text)
            draft = parsed.get("draft") or {}
            missing = parsed.get("missing") or []
            if kind == "offer":
                supplier_name = str(draft.pop("supplier_name", "") or "").strip()
                product_name = str(draft.pop("product_name", "") or "").strip()
                supplier = db.query(models.Supplier).filter(func.lower(models.Supplier.name)==supplier_name.lower()).first() if supplier_name else None
                product = db.query(models.Product).filter(func.lower(models.Product.name)==product_name.lower()).first() if product_name else None
                draft["supplier_id"] = supplier.id if supplier else None
                draft["product_id"] = product.id if product else None
                if not supplier and "supplier_id" not in missing: missing.append("supplier_id")
                if not product and "product_id" not in missing: missing.append("product_id")
            allowed = {
                "product": {"name","sku","category","stock_quantity","minimum_stock","unit","unit_cost","brand","model","processor","ram_gb","storage_gb","storage_type","warranty_months"},
                "supplier": {"name","email","phone","location","reliability_score","delivery_days"},
                "offer": {"supplier_id","product_id","supplier_sku","unit_price","available_quantity","warranty_months","quote_notes"},
            }[kind]
            draft = {k:v for k,v in draft.items() if k in allowed}
            for key, default in ({"product":{"name":"","sku":"","category":"General","stock_quantity":0,"minimum_stock":10,"unit":"pcs","unit_cost":0,"brand":"","model":"","processor":"","ram_gb":0,"storage_gb":0,"storage_type":"","warranty_months":0},"supplier":{"name":"","email":"","phone":"","location":"","reliability_score":0,"delivery_days":0},"offer":{"supplier_id":None,"product_id":None,"supplier_sku":"","unit_price":0,"available_quantity":0,"warranty_months":0,"quote_notes":""}}[kind]).items():
                draft.setdefault(key, default)
            return {"kind":kind,"draft":draft,"missing":missing,"review_required":True,"method":"OpenAI "+model_name,"message":str(parsed.get("message") or "AI prepared a draft. Review all fields before saving.")}
        except Exception as exc:
            # Do not leak API credentials or raw provider errors to the browser.
            raise HTTPException(502, "OpenAI could not prepare this draft. Check your API key, model setting, and API account, then try again.") from exc
    draft={}
    if kind=="product":
        draft={"name":"", "sku":"", "category":"General", "stock_quantity":0, "minimum_stock":10, "unit":"pcs", "unit_cost":0, "brand":"", "model":"", "processor":"", "ram_gb":0, "storage_gb":0, "storage_type":"", "warranty_months":0}
        # Accept natural descriptions such as "Dell Latitude 5450, Intel Core i5..."
        explicit_name=_pick(r"(?:product|item|product name|item name|add|create)\s*(?:name)?\s*[:=-]\s*([^,;\n]+)",prompt)
        leading_phrase=re.split(r"[,;\n]",prompt,1)[0].strip()
        if not explicit_name and not re.search(r"\b(?:sku|brand|model|ram|stock|minimum|price|cost|email|phone)\s*[:=]",leading_phrase,re.I):
            explicit_name=leading_phrase
        draft["name"]=(explicit_name or "").strip()
        draft["sku"]=_pick(r"\bSKU\s*[:=#-]?\s*([A-Za-z0-9_-]+)",prompt) or ""
        draft["brand"]=_pick(r"\bbrand\s*[:=-]?\s*([^,;\n]+)",prompt) or ""
        draft["model"]=_pick(r"\bmodel\s*[:=-]?\s*([^,;\n]+)",prompt) or ""
        if draft["name"]:
            parts=draft["name"].split(maxsplit=1)
            if not draft["brand"] and parts: draft["brand"]=parts[0]
            if not draft["model"] and len(parts)>1: draft["model"]=parts[1]
        sku_suggested=False
        if not draft["sku"] and draft["name"]:
            base=re.sub(r"[^A-Za-z0-9]+","-",draft["name"]).strip("-").upper()[:40] or "NEW-PRODUCT"
            candidate=base; suffix=2
            while db.query(models.Product).filter(func.lower(models.Product.sku)==candidate.lower()).first():
                candidate=f"{base[:36]}-{suffix}"; suffix+=1
            draft["sku"]=candidate; sku_suggested=True
        draft["processor"]=_pick(r"\b((?:Intel\s+Core\s+i[3579]\s*[-A-Za-z0-9]*|AMD\s+Ryzen\s+[3579][A-Za-z0-9 ]*))",prompt) or _pick(r"\bprocessor\s*[:=-]?\s*([^,;\n]+)",prompt) or ""
        draft["ram_gb"]=_pick(r"(\d+)\s*GB\s*RAM",prompt,int,0)
        draft["storage_gb"]=_pick(r"(\d+)\s*GB\s*(?:SSD|HDD|storage)",prompt,int,0)
        draft["storage_type"]=_pick(r"\b(SSD|HDD)\b",prompt) or ""
        draft["stock_quantity"]=_pick(r"(?:opening\s+)?stock\s*[:=]?\s*(\d+)",prompt,int,0)
        draft["minimum_stock"]=_pick(r"(?:minimum|min|reorder)\s+stock\s*[:=]?\s*(\d+)",prompt,int,10)
        draft["unit_cost"]=_pick(r"(?:unit\s+)?(?:cost|price)\s*[:=₹]?\s*([\d,]+(?:\.\d+)?)",prompt,float,0)
        draft["warranty_months"]=_pick(r"(\d+)\s*months?\s+warranty",prompt,int,0)
        draft["category"]=_pick(r"\bcategory\s*[:=-]?\s*([^,;\n]+)",prompt) or ("Laptops" if any(x in prompt.lower() for x in ("laptop","notebook")) else "General")
        missing=[x for x in ("name",) if not draft[x]]
    elif kind=="supplier":
        draft={"name":_pick(r"(?:supplier|company|name)\s*[:=-]?\s*([^,;\n]+)",prompt) or "", "email":_pick(r"([A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,})",prompt) or "", "phone":_pick(r"(\+?[0-9][0-9 ()-]{7,18}[0-9])",prompt) or "", "location":_pick(r"(?:location|city|based in)\s*[:=-]?\s*([^,;\n]+)",prompt) or "", "reliability_score":4.5, "delivery_days":_pick(r"(\d+)\s*days?\s*(?:delivery|lead time)",prompt,int,7)}
        missing=["name"] if not draft["name"] else []
    else:
        draft={"supplier_id":None,"product_id":None,"supplier_sku":_pick(r"(?:supplier\s+)?SKU\s*[:=#-]?\s*([A-Za-z0-9_-]+)",prompt) or "", "unit_price":_pick(r"(?:price|cost)\s*[:=₹]?\s*([\d,]+(?:\.\d+)?)",prompt,float,None), "available_quantity":_pick(r"(?:available\s+)?(?:quantity|stock)\s*[:=]?\s*(\d+)",prompt,int,0), "warranty_months":_pick(r"(\d+)\s*months?\s+warranty",prompt,int,0), "quote_notes":""}
        supplier_name=_pick(r"supplier\s*[:=-]?\s*([^,;\n]+)",prompt) or ""
        product_name=_pick(r"product\s*[:=-]?\s*([^,;\n]+)",prompt) or ""
        if supplier_name:
            match=db.query(models.Supplier).filter(func.lower(models.Supplier.name)==supplier_name.lower()).first()
            if match: draft["supplier_id"]=match.id
        if product_name:
            match=db.query(models.Product).filter(func.lower(models.Product.name)==product_name.lower()).first()
            if match: draft["product_id"]=match.id
        missing=[x for x in ("supplier_id","product_id","unit_price") if not draft[x]]
    message="I extracted the details from your description. Review every field before saving."
    if kind=="product" and sku_suggested:
        message += " I suggested an internal SKU from the product name; you can edit it."
    if missing:
        message += " Missing required details: " + ", ".join(missing) + "."
    return {"kind":kind,"draft":draft,"missing":missing,"review_required":True,"method":"local structured extraction (OpenAI not configured)","message":message}





@app.get("/", response_class=HTMLResponse)
def home():
    return (BASE_DIR / "static" / "index.html").read_text(encoding="utf-8")


@app.post("/api/auth/register", status_code=201)
def register(payload: dict, request: Request, db: Session = Depends(get_db)):
    company_name = str(payload.get("company_name", "")).strip()
    full_name = str(payload.get("full_name", "")).strip()
    email = str(payload.get("email", "")).strip().lower()
    username = str(payload.get("username", "")).strip()
    password = str(payload.get("password", ""))
    confirm = str(payload.get("confirm_password", ""))
    if len(company_name) < 2 or len(full_name) < 2 or len(username) < 3:
        raise HTTPException(422, "Enter a company name, full name and username (at least 3 characters).")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise HTTPException(422, "Enter a valid email address.")
    if len(password) < 12:
        raise HTTPException(422, "Password must be at least 12 characters.")
    if password != confirm:
        raise HTTPException(422, "Passwords do not match.")
    if db.query(models.User).filter(func.lower(models.User.username) == username.lower()).first():
        raise HTTPException(409, "That username is already registered. Please choose another.")
    if db.query(models.User).filter(func.lower(models.User.email) == email).first():
        raise HTTPException(409, "An account with this email already exists. Please sign in instead.")
    slug_base = re.sub(r"[^a-z0-9]+", "-", unicodedata.normalize("NFKD", company_name).encode("ascii", "ignore").decode().lower()).strip("-") or "company"
    slug = slug_base
    while db.query(models.Company).filter_by(slug=slug).first():
        slug = f"{slug_base}-{secrets.token_hex(3)}"
    company = models.Company(name=company_name, slug=slug)
    db.add(company); db.flush()
    user = models.User(username=username, full_name=full_name, email=email, password_hash=hash_password(password), role="admin", is_active=True, company_id=company.id)
    db.add(user); db.commit(); db.refresh(user)
    request.session.clear(); request.session["user_id"] = user.id
    return {"message": "Company workspace created successfully", "user": user_payload(user), "company": {"id": company.id, "name": company.name, "slug": company.slug}}

@app.post("/api/auth/login")
def login(payload: dict, request: Request, db: Session = Depends(get_db)):
    username = str(payload.get("username", "")).strip()
    password = str(payload.get("password", ""))
    user = db.query(models.User).filter_by(username=username).first()
    if not user or not user.is_active or not verify_password(password, user.password_hash):
        raise HTTPException(401, "Invalid username or password")
    request.session.clear()
    request.session["user_id"] = user.id
    company = db.get(models.Company, user.company_id) if user.company_id else None
    return {"message": "Signed in successfully", "user": user_payload(user), "company": {"id": company.id, "name": company.name} if company else None}

@app.post("/api/auth/logout")
def logout(request: Request):
    request.session.clear()
    return {"message": "Signed out"}

@app.get("/api/auth/me")
def auth_me(request: Request, db: Session = Depends(get_db)):
    user_id = request.session.get("user_id")
    user = db.get(models.User, user_id) if user_id else None
    if not user or not user.is_active:
        raise HTTPException(401, "Not signed in")
    company = db.get(models.Company, user.company_id) if user.company_id else None
    return {**user_payload(user), "company_name": company.name if company else "ProcurePilot"}

@app.post("/api/auth/change-password")
def change_password(payload: dict, request: Request, db: Session = Depends(get_db)):
    user = db.get(models.User, request.session.get("user_id"))
    if not user or not verify_password(str(payload.get("current_password", "")), user.password_hash):
        raise HTTPException(400, "Current password is incorrect")
    new_password = str(payload.get("new_password", ""))
    if len(new_password) < 10:
        raise HTTPException(400, "New password must be at least 10 characters")
    user.password_hash = hash_password(new_password)
    db.commit()
    return {"message": "Password changed successfully"}

@app.get("/api/admin/users")
def admin_users(request: Request, db: Session = Depends(get_db)):
    require_admin(request, db)
    return [{**user_payload(u), "created_at": u.created_at.isoformat() if u.created_at else ""}
            for u in db.query(models.User).order_by(models.User.id).all()]

@app.post("/api/admin/users", status_code=201)
def admin_create_user(payload: dict, request: Request, db: Session = Depends(get_db)):
    require_admin(request, db)
    username = str(payload.get("username", "")).strip()
    password = str(payload.get("password", ""))
    full_name = str(payload.get("full_name", "")).strip()
    role = str(payload.get("role", "staff"))
    if len(username) < 3 or len(full_name) < 2:
        raise HTTPException(422, "Username must be 3+ characters and name 2+ characters")
    if len(password) < 10:
        raise HTTPException(422, "Password must be at least 10 characters")
    if role not in ("admin", "staff"):
        raise HTTPException(422, "Role must be admin or staff")
    if db.query(models.User).filter_by(username=username).first():
        raise HTTPException(409, "Username already exists")
    user = models.User(username=username, full_name=full_name, email=str(payload.get("email", "")),
                       password_hash=hash_password(password), role=role, is_active=True, company_id=require_admin(request, db).company_id)
    db.add(user)
    log(db, "User account created", f"{username} added with {role} access.")
    db.commit()
    db.refresh(user)
    return user_payload(user)

@app.patch("/api/admin/users/{user_id}")
def admin_update_user(user_id: int, payload: dict, request: Request, db: Session = Depends(get_db)):
    admin = require_admin(request, db)
    user = db.get(models.User, user_id)
    if not user:
        raise HTTPException(404, "User not found")
    if user.id == admin.id and payload.get("is_active") is False:
        raise HTTPException(400, "You cannot deactivate your own account")
    if "is_active" in payload:
        user.is_active = bool(payload["is_active"])
    if payload.get("role") in ("admin", "staff"):
        user.role = payload["role"]
    if payload.get("password"):
        password = str(payload["password"])
        if len(password) < 10:
            raise HTTPException(422, "Password must be at least 10 characters")
        user.password_hash = hash_password(password)
    log(db, "User access updated", f"Access settings updated for {user.username}.")
    db.commit()
    db.refresh(user)
    return user_payload(user)

@app.get("/api/orders/{order_id}/pdf")
def purchase_order_pdf(order_id: int, db: Session = Depends(get_db)):
    order = (db.query(models.PurchaseOrder)
             .options(joinedload(models.PurchaseOrder.supplier),
                      joinedload(models.PurchaseOrder.items).joinedload(models.PurchaseOrderItem.product))
             .filter_by(id=order_id).first())
    if not order:
        raise HTTPException(404, "Purchase order not found")
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib import colors
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.units import mm
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    except ImportError:
        raise HTTPException(500, "PDF dependency missing. Run pip install -r requirements.txt")
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=18*mm, leftMargin=18*mm, topMargin=18*mm, bottomMargin=18*mm)
    styles = getSampleStyleSheet()
    story = [Paragraph("PROCUREPILOT", styles["Title"]),
             Paragraph("PURCHASE ORDER", styles["Heading2"]),
             Spacer(1, 6*mm)]
    details = [
        ["PO Number", order.po_number, "Status", order.status.replace("_", " ").title()],
        ["Supplier", order.supplier.name, "Expected delivery", order.expected_delivery or "As quoted"],
        ["Supplier email", order.supplier.email or "—", "Created", order.created_at.strftime("%d %b %Y") if order.created_at else "—"],
    ]
    t = Table(details, colWidths=[28*mm, 62*mm, 32*mm, 48*mm])
    t.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,-1),colors.HexColor("#f3f2ff")),
                           ("GRID",(0,0),(-1,-1),.4,colors.HexColor("#dedcf2")),
                           ("FONTNAME",(0,0),(-1,-1),"Helvetica"),("FONTSIZE",(0,0),(-1,-1),8),
                           ("PADDING",(0,0),(-1,-1),7)]))
    story += [t, Spacer(1, 9*mm)]
    rows = [["Item", "SKU", "Quantity", "Unit price", "Line total"]]
    for item in order.items:
        rows.append([item.product.name, item.product.sku, str(item.quantity),
                     f"INR {item.unit_price:,.2f}", f"INR {item.quantity*item.unit_price:,.2f}"])
    rows.append(["", "", "", "TOTAL", f"INR {order.total_amount:,.2f}"])
    table = Table(rows, colWidths=[55*mm, 35*mm, 22*mm, 35*mm, 38*mm], repeatRows=1)
    table.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,0),colors.HexColor("#6657df")),
                               ("TEXTCOLOR",(0,0),(-1,0),colors.white),
                               ("GRID",(0,0),(-1,-1),.4,colors.HexColor("#e3e6ed")),
                               ("FONTSIZE",(0,0),(-1,-1),8),("PADDING",(0,0),(-1,-1),7),
                               ("ALIGN",(2,1),(-1,-1),"RIGHT"),
                               ("BACKGROUND",(0,-1),(-1,-1),colors.HexColor("#f3f2ff"))]))
    story += [table, Spacer(1, 8*mm), Paragraph("Notes: " + (order.notes or "—"), styles["BodyText"]),
              Spacer(1, 5*mm), Paragraph("This document is generated by ProcurePilot. Supplier offers in demo mode are illustrative.", styles["Italic"])]
    doc.build(story)
    filename = f"{order.po_number}.pdf"
    return Response(buffer.getvalue(), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})

@app.get("/health")
def health():
    return {"status":"healthy","service":"ProcurePilot"}

@app.get("/api/dashboard")
def dashboard(db: Session = Depends(get_db)):
    products = db.query(models.Product).all()
    orders = db.query(models.PurchaseOrder).all()
    spend = sum(o.total_amount for o in orders if o.status in ("approved","received"))
    return {
        "total_products": len(products),
        "low_stock": sum(1 for p in products if p.stock_quantity <= p.minimum_stock),
        "suppliers": db.query(models.Supplier).filter(models.Supplier.status=="active").count(),
        "open_orders": sum(1 for o in orders if o.status in ("pending_approval","approved")),
        "total_spend": round(spend,2),
        "inventory_value": round(sum(p.stock_quantity*p.unit_cost for p in products),2),
        "recent_activity": [activity_dict(a) for a in db.query(models.Activity).order_by(models.Activity.created_at.desc()).limit(6)]
    }

def product_dict(p):
    return {"id":p.id,"name":p.name,"sku":p.sku,"category":p.category,"stock_quantity":p.stock_quantity,"minimum_stock":p.minimum_stock,"unit":p.unit,"unit_cost":p.unit_cost,"brand":p.brand,"model":p.model,"processor":p.processor,"ram_gb":p.ram_gb,"storage_gb":p.storage_gb,"storage_type":p.storage_type,"warranty_months":p.warranty_months,"stock_status":"Low stock" if p.stock_quantity<=p.minimum_stock else "In stock"}

def supplier_dict(s):
    return {"id":s.id,"name":s.name,"email":s.email,"phone":s.phone,"location":s.location,"reliability_score":s.reliability_score,"delivery_days":s.delivery_days,"status":s.status}

def activity_dict(a):
    return {"id":a.id,"action":a.action,"detail":a.detail,"created_at":a.created_at.isoformat() if a.created_at else ""}

@app.get("/api/products")
def list_products(search: str = "", low_stock: bool = False, db: Session = Depends(get_db)):
    q=db.query(models.Product)
    if search:
        term=f"%{search}%"; q=q.filter((models.Product.name.ilike(term))|(models.Product.sku.ilike(term))|(models.Product.category.ilike(term)))
    if low_stock: q=q.filter(models.Product.stock_quantity<=models.Product.minimum_stock)
    return [product_dict(p) for p in q.order_by(models.Product.id.desc()).all()]

@app.get("/api/products/{pid}")
def get_product(pid: int, db: Session = Depends(get_db)):
    p=db.get(models.Product,pid)
    if not p: raise HTTPException(404,"Product not found")
    return product_dict(p)

@app.post("/api/products", status_code=201)
def create_product(data: schemas.ProductIn, db: Session = Depends(get_db)):
    if db.query(models.Product).filter_by(sku=data.sku).first(): raise HTTPException(409,"SKU already exists")
    p=models.Product(**data.model_dump()); db.add(p); log(db,"Product created",f"{p.name} ({p.sku}) added to inventory."); db.commit(); db.refresh(p); return product_dict(p)

@app.put("/api/products/{pid}")
def update_product(pid: int, data: schemas.ProductIn, db: Session = Depends(get_db)):
    p=db.get(models.Product,pid)
    if not p: raise HTTPException(404,"Product not found")
    duplicate=db.query(models.Product).filter(models.Product.sku==data.sku,models.Product.id!=pid).first()
    if duplicate: raise HTTPException(409,"SKU already exists")
    for k,v in data.model_dump().items(): setattr(p,k,v)
    log(db,"Product updated",f"{p.name} inventory details updated."); db.commit(); db.refresh(p); return product_dict(p)

@app.delete("/api/products/{pid}")
def delete_product(pid: int, db: Session = Depends(get_db)):
    p=db.get(models.Product,pid)
    if not p: raise HTTPException(404,"Product not found")
    if db.query(models.PurchaseOrderItem).filter_by(product_id=pid).first(): raise HTTPException(409,"Product is referenced by a purchase order and cannot be deleted")
    name=p.name; db.delete(p); log(db,"Product deleted",f"{name} removed from inventory."); db.commit(); return {"message":"Product deleted"}

@app.get("/api/suppliers")
def list_suppliers(db: Session = Depends(get_db)):
    return [supplier_dict(s) for s in db.query(models.Supplier).order_by(models.Supplier.id.desc()).all()]

@app.post("/api/suppliers", status_code=201)
def create_supplier(data: schemas.SupplierIn, db: Session = Depends(get_db)):
    s=models.Supplier(**data.model_dump()); db.add(s); log(db,"Supplier registered",f"{s.name} added to supplier directory."); db.commit(); db.refresh(s); return supplier_dict(s)

@app.put("/api/suppliers/{sid}")
def update_supplier(sid: int, data: schemas.SupplierIn, db: Session = Depends(get_db)):
    s=db.get(models.Supplier,sid)
    if not s: raise HTTPException(404,"Supplier not found")
    for k,v in data.model_dump().items(): setattr(s,k,v)
    log(db,"Supplier updated",f"{s.name} details updated."); db.commit(); db.refresh(s); return supplier_dict(s)

@app.get("/api/offers")
def list_offers(product_id: int | None = None, db: Session = Depends(get_db)):
    q=db.query(models.SupplierOffer).options(joinedload(models.SupplierOffer.supplier),joinedload(models.SupplierOffer.product))
    if product_id: q=q.filter(models.SupplierOffer.product_id==product_id)
    return [{"id":o.id,"supplier_id":o.supplier_id,"supplier":o.supplier.name,"product_id":o.product_id,"product":o.product.name,"unit_price":o.unit_price,"available_quantity":o.available_quantity,"delivery_days":o.supplier.delivery_days,"reliability_score":o.supplier.reliability_score,"supplier_sku":o.supplier_sku,"warranty_months":o.warranty_months,"quote_notes":o.quote_notes,"brand":o.product.brand,"model":o.product.model,"processor":o.product.processor,"ram_gb":o.product.ram_gb,"storage_gb":o.product.storage_gb,"storage_type":o.product.storage_type} for o in q.all()]

@app.post("/api/offers", status_code=201)
def create_offer(data: schemas.OfferIn, db: Session = Depends(get_db)):
    if not db.get(models.Supplier,data.supplier_id): raise HTTPException(404,"Supplier not found in this company workspace")
    if not db.get(models.Product,data.product_id): raise HTTPException(404,"Product not found in this company workspace")
    o=models.SupplierOffer(**data.model_dump()); db.add(o); log(db,"Supplier offer added",f"Offer recorded for product #{data.product_id}."); db.commit(); db.refresh(o); return {"id":o.id,"message":"Offer created"}



def _load_purchase_order(order_id: int, db: Session):
    return (
        db.query(models.PurchaseOrder)
        .options(
            joinedload(models.PurchaseOrder.supplier),
            joinedload(models.PurchaseOrder.items).joinedload(models.PurchaseOrderItem.product),
        )
        .filter(models.PurchaseOrder.id == order_id)
        .first()
    )


def _build_purchase_order_pdf(order) -> bytes:
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib import colors
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.lib.units import mm
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    except ImportError as exc:
        raise HTTPException(500, "PDF dependency missing. Run pip install -r requirements.txt") from exc

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=18*mm, leftMargin=18*mm,
                            topMargin=18*mm, bottomMargin=18*mm)
    styles = getSampleStyleSheet()
    story = [Paragraph("PROCUREPILOT", styles["Title"]),
             Paragraph("PURCHASE ORDER", styles["Heading2"]), Spacer(1, 6*mm)]
    details = [
        ["PO Number", order.po_number, "Status", order.status.replace("_", " ").title()],
        ["Supplier", order.supplier.name, "Expected delivery", order.expected_delivery or "As quoted"],
        ["Supplier email", order.supplier.email or "—", "Created",
         order.created_at.strftime("%d %b %Y") if order.created_at else "—"],
    ]
    info = Table(details, colWidths=[28*mm, 62*mm, 32*mm, 48*mm])
    info.setStyle(TableStyle([
        ("BACKGROUND",(0,0),(-1,-1),colors.HexColor("#f3f2ff")),
        ("GRID",(0,0),(-1,-1),.4,colors.HexColor("#dedcf2")),
        ("FONTNAME",(0,0),(-1,-1),"Helvetica"),("FONTSIZE",(0,0),(-1,-1),8),
        ("PADDING",(0,0),(-1,-1),7)]))
    story += [info, Spacer(1, 9*mm)]
    rows = [["Item","SKU","Quantity","Unit price","Line total"]]
    for item in order.items:
        rows.append([item.product.name,item.product.sku,str(item.quantity),
                     f"INR {item.unit_price:,.2f}",f"INR {item.quantity*item.unit_price:,.2f}"])
    rows.append(["","","","TOTAL",f"INR {order.total_amount:,.2f}"])
    table = Table(rows,colWidths=[55*mm,35*mm,22*mm,35*mm,38*mm],repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND",(0,0),(-1,0),colors.HexColor("#6657df")),
        ("TEXTCOLOR",(0,0),(-1,0),colors.white),
        ("GRID",(0,0),(-1,-1),.4,colors.HexColor("#e3e6ed")),
        ("FONTSIZE",(0,0),(-1,-1),8),("PADDING",(0,0),(-1,-1),7),
        ("ALIGN",(2,1),(-1,-1),"RIGHT"),
        ("BACKGROUND",(0,-1),(-1,-1),colors.HexColor("#f3f2ff"))]))
    story += [table,Spacer(1,8*mm),Paragraph("Notes: "+(order.notes or "—"),styles["BodyText"]),
              Spacer(1,5*mm),
              Paragraph("This document is generated by ProcurePilot. Supplier offers in demo mode are illustrative.",
                        styles["Italic"])]
    doc.build(story)
    return buffer.getvalue()


@app.get("/api/orders/{oid}/communication-preview")
def order_communication_preview(oid: int, db: Session = Depends(get_db)):
    order = _load_purchase_order(oid, db)
    if not order:
        raise HTTPException(404, "Purchase order not found")
    supplier = order.supplier
    subject = f"Purchase Order {order.po_number} | {os.getenv('COMPANY_NAME','ProcurePilot')}"
    company = os.getenv("COMPANY_NAME", "ProcurePilot")
    body = (f"Dear {supplier.name},\n\nPlease find attached Purchase Order {order.po_number} "
            f"for INR {order.total_amount:,.2f}. Kindly review the order and confirm acceptance "
            f"and expected delivery schedule.\n\nRegards,\n{company}")
    import urllib.parse
    phone = re.sub(r"\D", "", supplier.phone or "")
    if len(phone) == 10:
        phone = "91" + phone
    whatsapp_text = f"Hello {supplier.name}, please review Purchase Order {order.po_number} for INR {order.total_amount:,.2f} and confirm acceptance and expected delivery."
    whatsapp_url = f"https://wa.me/{phone}?text={urllib.parse.quote(whatsapp_text)}" if phone else f"https://wa.me/?text={urllib.parse.quote(whatsapp_text)}"
    return {"to": supplier.email or "", "subject": subject, "body": body, "whatsapp_url": whatsapp_url}



GMAIL_SCOPES = ["https://www.googleapis.com/auth/gmail.compose"]
GMAIL_CLIENT_FILE = Path(os.getenv("GOOGLE_OAUTH_CLIENT_FILE", str(BASE_DIR.parent / "credentials" / "google_oauth_client.json")))
GMAIL_TOKEN_FILE = Path(os.getenv("GOOGLE_GMAIL_TOKEN_FILE", str(BASE_DIR.parent / ".gmail_token.json")))

def _company_gmail_token_file():
    company_id = _current_company_id.get()
    if company_id is None:
        return GMAIL_TOKEN_FILE
    # Preserve the old token only for the original legacy workspace.
    legacy_db = SessionLocal()
    try:
        legacy_company = legacy_db.query(models.Company).filter_by(slug="legacy-workspace").first()
        if legacy_company and legacy_company.id == company_id and GMAIL_TOKEN_FILE.exists():
            return GMAIL_TOKEN_FILE
    finally:
        legacy_db.close()
    token_dir = BASE_DIR.parent / "gmail_tokens"
    token_dir.mkdir(parents=True, exist_ok=True)
    return token_dir / f"company_{company_id}.json"


def _gmail_oauth_flow(request: Request, state=None):
    try:
        from google_auth_oauthlib.flow import Flow
    except ImportError as exc:
        raise HTTPException(500, "Gmail dependencies are missing. Run pip install -r requirements.txt.") from exc
    if not GMAIL_CLIENT_FILE.exists():
        raise HTTPException(
            503,
            "Google OAuth client file is missing. Add credentials/google_oauth_client.json from your Google Cloud OAuth Web application."
        )
    redirect_uri = str(request.base_url).rstrip("/") + "/api/gmail/oauth/callback"
    flow = Flow.from_client_secrets_file(
        str(GMAIL_CLIENT_FILE),
        scopes=GMAIL_SCOPES,
        state=state,
        autogenerate_code_verifier=True,
    )
    flow.redirect_uri = redirect_uri
    return flow


def _gmail_credentials():
    try:
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request as GoogleAuthRequest
    except ImportError as exc:
        raise HTTPException(500, "Gmail dependencies are missing. Run pip install -r requirements.txt.") from exc
    token_file = _company_gmail_token_file()
    if not token_file.exists():
        return None
    try:
        creds = Credentials.from_authorized_user_file(str(token_file), GMAIL_SCOPES)
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(GoogleAuthRequest())
            token_file.write_text(creds.to_json(), encoding="utf-8")
        return creds if creds and creds.valid else None
    except Exception:
        return None


@app.get("/api/gmail/connect")
def gmail_connect(request: Request):
    flow = _gmail_oauth_flow(request)
    authorization_url, state = flow.authorization_url(
        access_type="offline", include_granted_scopes="true", prompt="consent"
    )
    request.session["gmail_oauth_state"] = state
    request.session["gmail_oauth_code_verifier"] = flow.code_verifier
    return RedirectResponse(authorization_url)


@app.get("/api/gmail/oauth/callback")
def gmail_oauth_callback(request: Request):
    expected_state = request.session.pop("gmail_oauth_state", None)
    code_verifier = request.session.pop("gmail_oauth_code_verifier", None)
    received_state = request.query_params.get("state")
    if not expected_state or not received_state or not secrets.compare_digest(expected_state, received_state):
        raise HTTPException(400, "Google authorization state did not match. Please connect Gmail again.")
    if request.query_params.get("error"):
        raise HTTPException(400, "Google Gmail authorization was cancelled or denied.")
    flow = _gmail_oauth_flow(request, state=expected_state)
    if not code_verifier:
        raise HTTPException(400, "OAuth PKCE verifier is missing from the session. Please click Connect Gmail and authorize again.")
    flow.code_verifier = code_verifier
    try:
        flow.fetch_token(authorization_response=str(request.url))
        credentials = flow.credentials
        token_file = _company_gmail_token_file()
        token_file.write_text(credentials.to_json(), encoding="utf-8")
        try:
            os.chmod(token_file, 0o600)
        except OSError:
            pass
    except Exception as exc:
        raise HTTPException(502, f"Could not complete Google authorization: {type(exc).__name__}: {exc}") from exc
    return RedirectResponse("/?gmail=connected#orders")


@app.get("/api/gmail/status")
def gmail_status():
    creds = _gmail_credentials()
    return {"connected": bool(creds)}


@app.post("/api/orders/{oid}/gmail-draft")
def create_gmail_purchase_order_draft(oid: int, db: Session = Depends(get_db)):
    order = _load_purchase_order(oid, db)
    if not order:
        raise HTTPException(404, "Purchase order not found")
    if order.status != "approved":
        raise HTTPException(409, "Only approved purchase orders can be prepared as an email draft.")
    if not order.supplier.email:
        raise HTTPException(422, "Supplier email address is missing. Edit supplier details first.")
    credentials = _gmail_credentials()
    if not credentials:
        raise HTTPException(401, "Gmail is not connected. Click Connect Gmail first.")
    try:
        import base64
        from email.message import EmailMessage
        from googleapiclient.discovery import build
        from googleapiclient.errors import HttpError

        company = os.getenv("COMPANY_NAME", "ProcurePilot")
        message = EmailMessage()
        message["To"] = order.supplier.email
        message["Subject"] = f"Purchase Order {order.po_number} | {company}"
        message.set_content(
            f"Dear {order.supplier.name},\n\n"
            f"Please review the attached purchase order {order.po_number} for "
            f"INR {order.total_amount:,.2f}. Kindly confirm acceptance, item availability "
            f"and the expected delivery schedule.\n\nRegards,\n{company}"
        )
        pdf_bytes = _build_purchase_order_pdf(order)
        message.add_attachment(
            pdf_bytes, maintype="application", subtype="pdf",
            filename=f"{order.po_number}.pdf"
        )
        encoded = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")
        service = build("gmail", "v1", credentials=credentials, cache_discovery=False)
        draft = service.users().drafts().create(
            userId="me", body={"message": {"raw": encoded}}
        ).execute()
        draft_id = draft.get("id")
        if not draft_id:
            raise RuntimeError("Gmail did not return a draft ID.")
        return {
            "message": "Gmail draft created with the purchase-order PDF attached.",
            "draft_id": draft_id,
            "gmail_url": f"https://mail.google.com/mail/u/0/#drafts/{draft_id}",
            "to": order.supplier.email,
        }
    except HTTPException:
        raise
    except Exception as exc:
        detail = str(exc)
        if "HttpError" in type(exc).__name__:
            detail = getattr(exc, "content", b"").decode("utf-8", "replace") or detail
        raise HTTPException(502, f"Could not create Gmail draft: {type(exc).__name__}: {detail}") from exc



@app.post("/api/orders/{oid}/send-email")
def send_purchase_order_email(oid: int, db: Session = Depends(get_db)):
    order = _load_purchase_order(oid, db)
    if not order:
        raise HTTPException(404, "Purchase order not found")
    if order.status != "approved":
        raise HTTPException(409, "Only approved purchase orders can be emailed")
    if not order.supplier.email:
        raise HTTPException(422, "Supplier email address is missing")
    host = os.getenv("SMTP_HOST", "").strip()
    username = os.getenv("SMTP_USERNAME", "").strip()
    password = os.getenv("SMTP_PASSWORD", "")
    sender = os.getenv("SMTP_FROM", username).strip()
    if not host or not sender or not password:
        raise HTTPException(503, "Email is not configured. Add SMTP_HOST, SMTP_USERNAME, SMTP_PASSWORD and SMTP_FROM to your .env file.")
    import smtplib, ssl
    from email.message import EmailMessage
    from email.utils import formataddr
    company = os.getenv("COMPANY_NAME", "ProcurePilot")
    subject = f"Purchase Order {order.po_number} | {company}"
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = formataddr((company, sender))
    msg["To"] = order.supplier.email
    msg.set_content(
        f"Dear {order.supplier.name},\n\nPlease find attached Purchase Order {order.po_number} "
        f"for INR {order.total_amount:,.2f}. Kindly review the order and confirm acceptance "
        f"and expected delivery schedule.\n\nRegards,\n{company}"
    )
    from html import escape as html_escape
    items_html = "".join(
        f"<tr><td style='padding:10px;border-bottom:1px solid #e8edf5'>{html_escape(str(item.product.name))}</td>"
        f"<td style='padding:10px;text-align:center;border-bottom:1px solid #e8edf5'>{item.quantity}</td>"
        f"<td style='padding:10px;text-align:right;border-bottom:1px solid #e8edf5'>₹{item.unit_price:,.2f}</td>"
        f"<td style='padding:10px;text-align:right;border-bottom:1px solid #e8edf5'>₹{item.quantity*item.unit_price:,.2f}</td></tr>"
        for item in order.items
    )
    html = f"""<!doctype html><html><body style="margin:0;background:#f3f5fb;font-family:Arial,sans-serif;color:#172033">
    <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background:#f3f5fb;padding:28px 10px"><tr><td align="center">
    <table role="presentation" width="620" cellspacing="0" cellpadding="0" style="max-width:620px;background:#fff;border-radius:14px;overflow:hidden">
    <tr><td style="background:#172554;padding:26px 32px;color:#fff"><div style="font-size:22px;font-weight:700">{html_escape(company)}</div><div style="font-size:11px;letter-spacing:1.5px;color:#c7d2fe;margin-top:5px">PURCHASE ORDER</div></td></tr>
    <tr><td style="padding:30px 32px"><p style="font-size:16px">Dear {html_escape(str(order.supplier.name))},</p>
    <p style="color:#475569;line-height:1.6">Please review the attached purchase order and confirm acceptance, item availability and the expected delivery schedule.</p>
    <div style="background:#f5f7ff;border:1px solid #e3e8ff;border-radius:10px;padding:18px;margin:22px 0">
    <div style="font-size:11px;color:#64748b">PURCHASE ORDER</div><div style="font-size:18px;font-weight:700;color:#172554;margin:5px 0">{order.po_number}</div>
    <div style="font-size:12px;color:#64748b">Order value</div><div style="font-size:24px;font-weight:700;color:#172554">₹{order.total_amount:,.2f}</div></div>
    <table width="100%" cellspacing="0" cellpadding="0" style="border-collapse:collapse;font-size:13px"><thead><tr style="background:#172554;color:#fff"><th align="left" style="padding:10px">Item</th><th>Qty</th><th align="right">Unit price</th><th align="right">Total</th></tr></thead><tbody>{items_html}</tbody></table>
    <p style="margin-top:24px;color:#475569;line-height:1.6">The complete purchase order is attached as a PDF. Please reply to this email with your confirmation.</p>
    <p style="color:#172554;font-weight:700;margin-top:26px">Regards,<br>{html_escape(company)}</p></td></tr>
    <tr><td style="background:#f8fafc;padding:16px 32px;color:#94a3b8;font-size:11px">This is an operational purchase order communication generated by {html_escape(company)}.</td></tr>
    </table></td></tr></table></body></html>"""
    msg.add_alternative(html, subtype="html")
    pdf_bytes = _build_purchase_order_pdf(order)
    msg.add_attachment(pdf_bytes, maintype="application", subtype="pdf", filename=f"{order.po_number}.pdf")
    try:
        port = int(os.getenv("SMTP_PORT", "587"))
        if port == 465:
            with smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(), timeout=25) as server:
                if username: server.login(username, password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=25) as server:
                server.ehlo()
                server.starttls(context=ssl.create_default_context())
                server.ehlo()
                if username: server.login(username, password)
                server.send_message(msg)
    except Exception as exc:
        order.email_status = "failed"
        db.commit()
        raise HTTPException(502, f"Email could not be sent: {type(exc).__name__}: {exc}")
    order.email_status = "sent"
    order.email_sent_at = datetime.now(timezone.utc)
    log(db, "Purchase order emailed", f"{order.po_number} emailed to {order.supplier.email}.")
    db.commit()
    return {"message": "Purchase order email accepted by the mail server", "email_status": order.email_status}




@app.get("/api/orders")
def list_orders(db: Session = Depends(get_db)):
    orders=db.query(models.PurchaseOrder).options(joinedload(models.PurchaseOrder.supplier),joinedload(models.PurchaseOrder.items).joinedload(models.PurchaseOrderItem.product)).order_by(models.PurchaseOrder.id.desc()).all()
    return [order_dict(o) for o in orders]

def order_dict(o):
    return {"id":o.id,"po_number":o.po_number,"supplier":o.supplier.name,"supplier_id":o.supplier_id,"supplier_email":o.supplier.email,"supplier_phone":o.supplier.phone,"status":o.status,"total_amount":o.total_amount,"expected_delivery":o.expected_delivery,"notes":o.notes,"email_status":o.email_status,"email_sent_at":o.email_sent_at.isoformat() if o.email_sent_at else "","supplier_confirmation":o.supplier_confirmation,"supplier_confirmation_note":o.supplier_confirmation_note,"tracking_status":o.tracking_status,"tracking_number":o.tracking_number,"expected_delivery_date":o.expected_delivery_date,"dispatch_date":o.dispatch_date,"delivered_at":o.delivered_at.isoformat() if o.delivered_at else "","created_at":o.created_at.isoformat() if o.created_at else "","items":[{"product":i.product.name,"product_id":i.product_id,"quantity":i.quantity,"unit_price":i.unit_price,"line_total":i.quantity*i.unit_price} for i in o.items]}

@app.post("/api/orders", status_code=201)
def create_order(data: schemas.OrderIn, db: Session = Depends(get_db)):
    supplier=db.get(models.Supplier,data.supplier_id)
    if not supplier: raise HTTPException(404,"Supplier not found in this company workspace")
    total=0
    for item in data.items:
        if not db.get(models.Product,item.product_id): raise HTTPException(404,f"Product {item.product_id} not found in this company workspace")
        total += item.quantity*item.unit_price
    po=models.PurchaseOrder(po_number=f"PP-{datetime.now().strftime('%y%m%d%H%M%S%f')}",supplier_id=data.supplier_id,total_amount=round(total,2),expected_delivery=data.expected_delivery,notes=data.notes,status="pending_approval")
    db.add(po); db.flush()
    for item in data.items: db.add(models.PurchaseOrderItem(order_id=po.id,**item.model_dump()))
    log(db,"Purchase order drafted",f"{po.po_number} for ₹{total:,.2f} awaits approval.")
    db.commit(); db.refresh(po); return {"id":po.id,"po_number":po.po_number,"status":po.status,"total_amount":po.total_amount}

@app.post("/api/orders/{oid}/approve")
def approve_order(oid: int, db: Session = Depends(get_db)):
    o=db.get(models.PurchaseOrder,oid)
    if not o: raise HTTPException(404,"Purchase order not found")
    if o.status!="pending_approval": raise HTTPException(409,"Only pending orders can be approved")
    o.status="approved"; log(db,"Purchase order approved",f"{o.po_number} approved. Receiving is still a separate step."); db.commit(); return {"message":"Purchase order approved","status":o.status}

@app.post("/api/orders/{oid}/reject")
def reject_order(oid: int, db: Session = Depends(get_db)):
    o=db.get(models.PurchaseOrder,oid)
    if not o: raise HTTPException(404,"Purchase order not found")
    if o.status!="pending_approval": raise HTTPException(409,"Only pending orders can be rejected")
    o.status="rejected"; log(db,"Purchase order rejected",f"{o.po_number} rejected."); db.commit(); return {"message":"Purchase order rejected","status":o.status}

@app.post("/api/orders/{oid}/receive")
def receive_order(oid: int, db: Session = Depends(get_db)):
    o=db.query(models.PurchaseOrder).options(joinedload(models.PurchaseOrder.items)).filter_by(id=oid).first()
    if not o: raise HTTPException(404,"Purchase order not found")
    if o.status!="approved": raise HTTPException(409,"Only approved orders can be marked received")
    if o.supplier_confirmation != "confirmed": raise HTTPException(409,"Supplier must confirm the order before receiving")
    if o.tracking_status != "delivered": raise HTTPException(409,"Mark delivery as delivered before receiving goods")
    for item in o.items:
        p=db.get(models.Product,item.product_id); p.stock_quantity += item.quantity
    o.status="received"; log(db,"Goods received",f"{o.po_number} received; inventory quantities updated."); db.commit(); return {"message":"Goods received and inventory updated","status":o.status}

@app.post("/api/orders/{oid}/confirmation")
def record_supplier_confirmation(oid: int, payload: dict, db: Session = Depends(get_db)):
    o = db.get(models.PurchaseOrder, oid)
    if not o:
        raise HTTPException(404, "Purchase order not found")
    if o.status != "approved":
        raise HTTPException(409, "Only approved purchase orders can record supplier responses")
    status = str(payload.get("status", "")).strip().lower()
    if status not in {"awaiting", "confirmed", "declined", "not_requested"}:
        raise HTTPException(422, "Invalid supplier response status")
    note = str(payload.get("note", "")).strip()
    o.supplier_confirmation = status
    o.supplier_confirmation_note = note
    if status != "confirmed":
        o.tracking_status = "not_dispatched"
    log(db, "Supplier response recorded", f"{o.po_number}: {status}. {note}".strip())
    db.commit()
    return {"message": "Supplier response saved", "supplier_confirmation": o.supplier_confirmation}

@app.post("/api/orders/{oid}/tracking")
def update_order_tracking(oid: int, payload: dict, db: Session = Depends(get_db)):
    o = db.get(models.PurchaseOrder, oid)
    if not o:
        raise HTTPException(404, "Purchase order not found")
    if o.status != "approved":
        raise HTTPException(409, "Only approved purchase orders can be tracked")
    if o.supplier_confirmation != "confirmed":
        raise HTTPException(409, "Record supplier confirmation before updating delivery tracking")
    status = str(payload.get("status", "")).strip().lower()
    allowed = {"confirmed", "dispatched", "in_transit", "delayed", "delivered"}
    if status not in allowed:
        raise HTTPException(422, "Invalid delivery status")
    o.tracking_status = status
    o.tracking_number = str(payload.get("tracking_number", "")).strip()
    o.expected_delivery_date = str(payload.get("expected_delivery_date", "")).strip()
    o.dispatch_date = str(payload.get("dispatch_date", "")).strip()
    if status == "delivered":
        o.delivered_at = datetime.now(timezone.utc)
    else:
        o.delivered_at = None
    log(db, "Delivery tracking updated", f"{o.po_number}: {status}; tracking {o.tracking_number or 'not provided'}")
    db.commit()
    return {"message": "Delivery tracking updated", "tracking_status": o.tracking_status}

@app.get("/api/activity")
def list_activity(db: Session = Depends(get_db)):
    return [activity_dict(a) for a in db.query(models.Activity).order_by(models.Activity.created_at.desc()).limit(100).all()]

@app.get("/api/export/products")
def export_products(db: Session = Depends(get_db)):
    output=io.StringIO(); writer=csv.writer(output); writer.writerow(["SKU","Product","Category","Stock","Minimum Stock","Unit","Unit Cost"])
    for p in db.query(models.Product).all(): writer.writerow([p.sku,p.name,p.category,p.stock_quantity,p.minimum_stock,p.unit,p.unit_cost])
    return StreamingResponse(iter([output.getvalue()]),media_type="text/csv",headers={"Content-Disposition":"attachment; filename=procurepilot_inventory.csv"})

@app.post("/api/agent/analyze")
def analyze_procurement(payload: dict, db: Session = Depends(get_db)):
    """Exact, explainable procurement matching. Never substitute unrelated products."""
    import re
    prompt = str(payload.get("prompt", "")).strip()
    prompt_l = prompt.lower()
    budget = max(float(payload.get("budget", 0) or 0), 0)
    max_days = max(int(payload.get("max_delivery_days", 30) or 30), 0)
    ai_interpretation = None
    ai_model_used = None
    ai_intent = {}
    # Generative AI interprets the user's request; deterministic code below
    # still verifies actual inventory, supplier offers, stock, warranty and budget.
    openai_key = os.getenv("OPENAI_API_KEY", "").strip()
    if openai_key and prompt:
        try:
            from openai import OpenAI
            ai_model_used = os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini"
            response = OpenAI(api_key=openai_key).responses.create(
                model=ai_model_used,
                instructions=("Interpret this procurement request. Return JSON only with product_name, quantity, "
                    "processor, ram_gb, storage_gb, storage_type, warranty_months, max_delivery_days, budget, "
                    "clarifying_questions. Extract only explicit or unambiguous facts; use null for unknown numeric "
                    "values and empty strings for unknown text. Never recommend suppliers, invent prices, or "
                    "substitute products. Convert TB to GB and warranty years to months."),
                input=prompt, text={"format":{"type":"json_object"}}, max_output_tokens=400)
            ai_intent = json.loads(response.output_text or "{}")
            ai_interpretation = ai_intent
            if ai_intent.get("product_name"):
                prompt_l = (prompt_l + " " + str(ai_intent["product_name"]).lower()).strip()
        except Exception:
            ai_interpretation = {"status":"fallback", "message":"Generative AI unavailable; existing verified parser used."}
            ai_intent = {}

    # Extract quantity from natural phrasing such as "need exactly 10 Acer TravelMate P2 laptops".
    qty_match = re.search(r"\b(?:need|require|order|purchase|buy|demand(?:\s+for)?)\s+(?:exactly\s+)?(\d+)\b", prompt, re.I)
    if not qty_match:
        qty_match = re.search(r"\b(\d+)\s+(?:[A-Za-z0-9-]+\s+){0,5}(?:laptops?|notebooks?|pcs|units|monitors?|printers?)\b", prompt, re.I)
    requested_qty = int(qty_match.group(1)) if qty_match else None

    ram_match = re.search(r"\b(\d+)\s*gb\s*ram\b", prompt, re.I)
    storage_match = re.search(r"\b(\d+(?:\.\d+)?)\s*(tb|gb)\s*(?:ssd|storage)\b", prompt, re.I)
    requested_ram = int(ram_match.group(1)) if ram_match else None
    requested_storage = None
    if storage_match:
        amount = float(storage_match.group(1))
        requested_storage = int(amount * (1024 if storage_match.group(2).lower() == "tb" else 1))
    warranty_match = re.search(r"\b(\d+)\s*[- ]?\s*(year|month|yr|mo)s?\s+warranty\b|\b(\d+)\s*[- ]?\s*(year|month|yr|mo)s?\b", prompt, re.I)
    requested_warranty = None
    if warranty_match:
        n = int(warranty_match.group(1) or warranty_match.group(3))
        unit = (warranty_match.group(2) or warranty_match.group(4)).lower()
        requested_warranty = n * 12 if unit in ("year", "yr") else n
    else:
        # Also accept "24-month warranty" and "warranty of 24 months".
        wm = re.search(r"\bwarranty\s+(?:of\s+)?(\d+)\s*(months?|years?)\b|\b(\d+)\s*[- ]?(months?|years?)\s+warranty\b", prompt, re.I)
        if wm:
            n = int(wm.group(1) or wm.group(3)); unit = (wm.group(2) or wm.group(4)).lower()
            requested_warranty = n * 12 if unit.startswith("year") else n

    # Prefer explicitly extracted AI constraints when available.
    if ai_intent.get("quantity") is not None:
        try: requested_qty = max(1, int(ai_intent["quantity"]))
        except (TypeError, ValueError): pass
    if ai_intent.get("ram_gb") is not None:
        try: requested_ram = int(ai_intent["ram_gb"])
        except (TypeError, ValueError): pass
    if ai_intent.get("storage_gb") is not None:
        try: requested_storage = int(ai_intent["storage_gb"])
        except (TypeError, ValueError): pass
    if ai_intent.get("warranty_months") is not None:
        try: requested_warranty = int(ai_intent["warranty_months"])
        except (TypeError, ValueError): pass
    if ai_intent.get("max_delivery_days") is not None:
        try: max_days = max(0, int(ai_intent["max_delivery_days"]))
        except (TypeError, ValueError): pass
    if ai_intent.get("budget") is not None:
        try: budget = max(0.0, float(ai_intent["budget"]))
        except (TypeError, ValueError): pass

    wants_laptop = bool(re.search(r"\blaptop|notebook\b", prompt, re.I))
    wants_monitor = bool(re.search(r"\bmonitor\b", prompt, re.I))
    category = "Laptops" if wants_laptop else "Displays" if wants_monitor else ""
    products = db.query(models.Product).all()
    offers = db.query(models.SupplierOffer).options(joinedload(models.SupplierOffer.supplier), joinedload(models.SupplierOffer.product)).all()

    # If a specific product/model is named, match that first; do not choose another laptop variant.
    named = []
    for product in products:
        name = (product.name or "").strip().lower()
        brand_model = " ".join(x for x in [(product.brand or "").strip(), (product.model or "").strip()] if x).lower()
        if (name and name in prompt_l) or (brand_model and len(brand_model) > 3 and brand_model in prompt_l):
            named.append(product)
    if named:
        matching = named
    elif category:
        matching = [p for p in products if (p.category or "").strip().lower() in ("laptops", "laptop", "notebooks") if category == "Laptops"] if category == "Laptops" else [p for p in products if (p.category or "").strip().lower() in ("displays", "display", "monitors")]
    else:
        matching = [p for p in products if (p.name or "").strip().lower() in prompt_l]

    base = {"requested_quantity": requested_qty, "inventory_matches": [], "shortage": requested_qty,
            "recommendations": [], "unmatched_products": [], "total_estimated": 0, "budget": budget,
            "budget_remaining": budget, "analysis": {"products_reviewed": len(products), "offers_reviewed": len(offers)},
            "offer_checks": [], "ai_interpretation": ai_interpretation,
            "ai_model": ai_model_used, "analysis_mode": "generative+verified" if ai_model_used else "rule-based fallback"}
    if not matching:
        return {**base, "summary": "No matching product exists in your company product catalogue. I have not substituted another product.",
                "status": "no_internal_product", "message": "Add the requested product to the company catalogue, then register supplier offers for it."}

    def specs_match(p):
        if requested_ram is not None and (p.ram_gb or 0) < requested_ram: return False
        if requested_storage is not None and (p.storage_gb or 0) < requested_storage: return False
        if requested_warranty is not None and (p.warranty_months or 0) < requested_warranty: return False
        if re.search(r"\bi5\b", prompt_l) and "i5" not in (p.processor or "").lower(): return False
        if re.search(r"\bi7\b", prompt_l) and "i7" not in (p.processor or "").lower(): return False
        if "ssd" in prompt_l and (p.storage_type or "").lower() != "ssd": return False
        return True

    exact = [p for p in matching if specs_match(p)]
    if not exact:
        return {**base, "status": "specification_mismatch",
                "summary": "No matching product with the requested specifications is verified in company inventory. Other products are not substitutes, so none has been recommended.",
                "unmatched_products": [{"product": p.name, "reason": "Recorded specifications do not meet or fully verify the requested configuration."} for p in matching],
                "message": "Update the product specifications or add the exact requested model."}

    # A named product must remain the selected product. Otherwise choose the best stock match.
    p = exact[0] if named else sorted(exact, key=lambda item: item.stock_quantity, reverse=True)[0]
    qty = requested_qty if requested_qty is not None else max((p.minimum_stock * 2) - p.stock_quantity, 1)
    stock = int(p.stock_quantity or 0)
    shortage = max(qty - stock, 0)
    inventory = [{"product_id": p.id, "product": p.name, "sku": p.sku, "stock": stock,
                  "specifications": {"brand": p.brand, "model": p.model, "processor": p.processor,
                                     "ram_gb": p.ram_gb, "storage_gb": p.storage_gb,
                                     "storage_type": p.storage_type, "warranty_months": p.warranty_months}}]

    eligible = []
    offer_checks = []
    for o in offers:
        reasons = []
        if o.product_id != p.id: reasons.append("Offer is linked to a different company product")
        if (str(o.supplier.status or "").strip().lower() != "active"): reasons.append("Supplier is not active")
        if int(o.supplier.delivery_days or 0) > max_days: reasons.append(f"Delivery is {o.supplier.delivery_days} days; limit is {max_days}")
        if int(o.available_quantity or 0) <= 0: reasons.append("No supplier quantity available")
        if requested_warranty is not None and int(o.warranty_months or 0) < requested_warranty:
            reasons.append(f"Supplier warranty is {o.warranty_months} months; {requested_warranty} required")
        offer_checks.append({"supplier": o.supplier.name, "product": o.product.name, "available_quantity": o.available_quantity,
                             "delivery_days": o.supplier.delivery_days, "warranty_months": o.warranty_months,
                             "eligible": not reasons, "reasons": reasons})
        if not reasons: eligible.append(o)

    recommendations = []
    remaining = shortage
    for o in sorted(eligible, key=lambda x: (x.unit_price, -x.supplier.reliability_score, x.supplier.delivery_days)):
        if remaining <= 0: break
        take = min(remaining, int(o.available_quantity))
        cost = round(take * o.unit_price, 2)
        if budget > 0 and sum(x["estimated_total"] for x in recommendations) + cost > budget:
            continue
        recommendations.append({"supplier_id": o.supplier_id, "supplier": o.supplier.name, "product_id": p.id,
                                 "product": p.name, "quantity": take, "unit_price": o.unit_price,
                                 "delivery_days": o.supplier.delivery_days, "reliability_score": o.supplier.reliability_score,
                                 "available_quantity": o.available_quantity, "warranty_months": o.warranty_months,
                                 "estimated_total": cost, "score": round(o.supplier.reliability_score * 20, 1),
                                 "reason": "Exact linked product; quantity, delivery, available stock and warranty verified."})
        remaining -= take

    total = round(sum(x["estimated_total"] for x in recommendations), 2)
    if shortage == 0:
        status = "inventory_sufficient"; summary = f"You have {stock} matching units for a requirement of {qty}. No purchase is needed."
    elif remaining > 0:
        status = "supplier_shortage"; summary = f"You have {stock} matching units and need {qty}; shortage is {shortage}. Eligible registered suppliers leave {remaining} units uncovered. No unrelated product has been recommended."
    else:
        status = "purchase_recommended"; summary = f"You have {stock} matching units and need {qty}; shortage is {shortage}. Registered suppliers can cover the shortage for an estimated ₹{total:,.2f}."
    return {"summary": summary, "status": status, "requested_quantity": qty, "inventory_matches": inventory,
            "shortage": shortage, "uncovered_quantity": remaining, "recommendations": recommendations,
            "unmatched_products": ([{"product": p.name, "quantity": remaining,
                                      "reason": "No eligible registered supplier offer meets all constraints for this remaining quantity."}] if remaining else []),
            "total_estimated": total, "budget": budget,
            "budget_remaining": max(0, round(budget-total, 2)) if budget else None,
            "analysis": {"products_reviewed": len(products), "offers_reviewed": len(offers)},
            "offer_checks": offer_checks, "ai_interpretation": ai_interpretation,
            "ai_model": ai_model_used, "analysis_mode": "generative+verified" if ai_model_used else "rule-based fallback",
            "message": "Generative AI interpreted the request; application logic verified inventory and supplier offers. Human approval is required." if ai_model_used else "Exact product matching only. Human approval is required before ordering."}

