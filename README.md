# ProcurePilot — Render Deployment Edition

ProcurePilot is a full-stack procurement management demonstration application. This package includes the complete source code, Render Blueprint, PostgreSQL connection support, seeded demo data, login, role-based admin portal, inventory, suppliers, AI-style procurement recommendations, purchase orders, PDF export and activity logs.

## Important: what persists on Render Free?

This version uses **Render PostgreSQL**, not the web service's local SQLite file, when deployed through the included `render.yaml`. Products, suppliers, offers, purchase orders, user accounts and activity records are stored in PostgreSQL and survive web-service restarts and redeployments.

**Free-plan limitation:** Render Free PostgreSQL expires 30 days after creation, has 1 GB storage, and does not include backups. After expiry, there is a 14-day grace period to upgrade before Render deletes the database and its data. Free web services can spin down after 15 minutes of inactivity. See https://render.com/docs/free.

This is suitable for a short company demo, not long-term production data. If the evaluation must remain accessible beyond the free database's 30-day lifetime, upgrade the database before it expires or migrate it and back up your data.

## 1. Deploy to Render using the Blueprint

### A. Put this project on GitHub

1. Extract `ProcurePilot_Render_Deployment_Final.zip`.
2. Create a new GitHub repository, for example `procurepilot`.
3. Upload the contents of the extracted `ProcurePilot` folder to the repository root. Ensure `render.yaml` is at the repository root.
4. Do **not** upload `.env`, database files, passwords, or API secrets.

### B. Create the Render services

1. Sign in at https://dashboard.render.com/.
2. Choose **New → Blueprint**.
3. Connect your GitHub account and select the `procurepilot` repository.
4. Render reads `render.yaml` and previews one Free Web Service and one Free PostgreSQL database.
5. When prompted for `ADMIN_PASSWORD`, enter a strong unique password (at least 12 characters recommended). Store it safely.
6. Apply the Blueprint and wait until both the database and web service show as available/live.
7. Open the `onrender.com` URL shown on the ProcurePilot Web Service page.

The Blueprint automatically wires the database's internal connection string into `DATABASE_URL`, generates `SESSION_SECRET`, configures the health check, and sets the initial admin username and display name.

Keep the Web Service and PostgreSQL database in the same Render region. The Blueprint creates them together.

## 2. First login

- Username: `admin`
- Password: the `ADMIN_PASSWORD` value you entered during Blueprint setup
- Display name: Vishvajit

The first startup creates the administrator account if it does not already exist. Change the password after signing in if you want a separate day-to-day credential.

## 3. Demo data

On first startup, ProcurePilot seeds sample products, suppliers and supplier offers if the products table is empty. This data is illustrative and is stored in PostgreSQL on Render. The seed routine does not overwrite an existing populated product catalog.

Suggested demo flow:
1. Sign in as admin.
2. Show the dashboard and stock-health indicators.
3. Open Inventory and add or edit a product.
4. Open Suppliers and compare registered offers.
5. Open AI Copilot and request a replenishment recommendation with a budget and delivery limit.
6. Create a draft purchase order.
7. Open Purchase Orders, approve the draft, and download its PDF.
8. Mark the approved order as received and show the inventory quantity update.
9. Open Admin Portal and create a Staff user to demonstrate role-based access.

## 4. Run locally

Requires Python 3.10+.

macOS / Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload
```

Windows PowerShell:

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
uvicorn app.main:app --reload
```

Local default URL: http://127.0.0.1:8000

Local API docs: http://127.0.0.1:8000/docs

Local development uses SQLite by default. Render injects PostgreSQL `DATABASE_URL` automatically.

## 5. Features

- Responsive procurement dashboard
- Vishvajit-branded administrator profile
- Login, logout and password change
- Admin and Staff roles
- Admin user creation, enable/disable and password reset
- Product and inventory management
- Supplier directory and supplier offers
- Low-stock analysis and supplier ranking
- Budget and delivery constraints
- Purchase-order creation, approval, rejection and receiving
- PDF purchase-order downloads
- Inventory CSV export
- Activity history
- PostgreSQL persistence on Render

## 6. AI and external-system boundaries

The procurement copilot uses a deterministic, explainable recommendation engine that ranks the registered illustrative supplier offers using price, reliability and delivery criteria. It is not a live external LLM integration. Supplier data is sample data. The application does not contact real suppliers, transmit purchase orders externally, send emails, or make payments. Purchase orders are internal demo records and require human approval.

## 7. Security and production notes

This is a demonstration deployment. Before using real company data or production purchasing:
- Upgrade to a paid database plan with backups and an appropriate retention policy.
- Use a strong, unique admin password and keep it private.
- Keep `SESSION_SECRET` secret; Render generates it through the Blueprint.
- Use HTTPS (the production session cookie is configured as secure).
- Add CSRF protection and login rate limiting before public production use.
- Review authorization and audit requirements with the organization.
- Never commit `.env` or credentials to GitHub.

## 8. Free-plan operational notes

- Free web services may sleep after 15 minutes without inbound requests, so the first company visit after inactivity can take around a minute to wake.
- Free Postgres has 1 GB storage and expires after 30 days.
- Free Postgres does not include backups.
- Keep a reminder to upgrade or migrate the database before its expiration if you need to preserve the demo records.
- Render docs: https://render.com/docs/free
- Render Blueprint docs: https://render.com/docs/blueprint-spec

## 9. Project structure

```text
ProcurePilot/
├── app/
│   ├── static/
│   │   ├── index.html
│   │   ├── styles.css
│   │   └── app.js
│   ├── __init__.py
│   ├── database.py
│   ├── main.py
│   ├── models.py
│   ├── schemas.py
│   └── services.py
├── .env.example
├── .gitignore
├── README.md
├── render.yaml
└── requirements.txt
```

## Product specifications and supplier catalogue workflow

ProcurePilot now stores structured product attributes in the company catalogue: brand, model, processor, RAM (GB), storage capacity/type and warranty months. Product records with unknown specifications are not treated as compliant matches.

To register what a supplier can sell:
1. Open **Suppliers** and add the supplier profile.
2. Add the requested item to **Inventory** as a company catalogue product. Enter its exact specifications. Set company stock to `0` if the company does not currently own it.
3. In **Suppliers → Supplier product catalogue**, choose **Add supplier product**.
4. Select the supplier and link the supplier's catalogue line to the matching company product. Enter supplier SKU, quoted price, available quantity, warranty and quote notes. Supplier delivery days and reliability are stored on the supplier profile.
5. Ask the AI Copilot to analyze the demand. It only evaluates products in the requested category whose recorded specifications meet the request. It will report no matching product or a specification mismatch instead of recommending an unrelated item.

The AI analysis is deterministic and uses registered workspace data; it is not a live external supplier marketplace. Supplier price, stock, lead time and warranty must be entered or imported by your team. All generated orders remain drafts until a human approves them.

## Supplier communication and delivery tracking

After a purchase order is approved, the Purchase Orders page provides:
- **Preview / send email**: previews the supplier email and sends the approved PO PDF as an attachment when SMTP is configured.
- **WhatsApp**: opens a pre-filled WhatsApp chat using the supplier phone number. A user must review and press Send in WhatsApp; this is not an automatic WhatsApp API send.
- **Supplier reply**: manually records confirmed, declined, or awaiting confirmation and notes. This is a manual record of a response received by phone/email/WhatsApp, not an automatic inbox integration.
- **Update delivery**: records confirmed, dispatched, in-transit, delayed or delivered status, courier/tracking reference, dispatch date and ETA.
- **Mark received**: records receipt and updates inventory. Use this only after the goods physically arrive.

### Configure real email sending

Email sending is disabled until you configure SMTP. Copy `.env.example` to `.env` (if you do not already have `.env`) and set real values for `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, and `SMTP_FROM`. For Gmail, use an App Password where supported, not your normal account password. Restart the server after changing `.env`. The email status becomes `sent` only after the configured SMTP server accepts the message; this does not prove the supplier read it.

WhatsApp opens a prefilled chat using the supplier's saved phone number in international format (for India, include country code 91). You still press Send in WhatsApp. Automated WhatsApp delivery requires an approved WhatsApp Business Platform account and API credentials, which are not included in this local demo.
