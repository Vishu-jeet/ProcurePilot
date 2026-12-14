# ProcurePilot
### Intelligent Procurement & Inventory Management System

ProcurePilot is a web-based procurement and inventory management platform designed to simplify purchasing operations, supplier management, stock monitoring and purchase order tracking.

It provides a centralized system for managing suppliers, comparing product offers, monitoring inventory and managing purchase orders from creation to delivery.

---

## Key Features

### 1. Dashboard
- Centralized procurement overview.
- Inventory and purchase order summaries.
- Quick access to procurement activities.
- Workspace-level operational information.

### 2. Inventory Management
- Add and manage inventory products.
- Monitor available stock quantities.
- Identify inventory shortages.
- Update stock when purchase orders are received.

### 3. Supplier Management
- Register and maintain supplier information.
- Store supplier contact details.
- Maintain supplier reliability information.
- Manage supplier-specific product catalogues.

### 4. Supplier Product Catalogue
- Associate products with suppliers.
- Maintain product specifications and unit prices.
- Track supplier availability and delivery timelines.
- Compare supplier offers.

### 5. AI-Assisted Procurement
- Assist with supplier information entry.
- Assist with inventory product entry.
- Assist with supplier product entry.
- Procurement copilot for analysing purchasing requirements and available supplier offers.

### 6. Purchase Order Management
- Create and manage purchase orders.
- Review order details and total costs.
- Approve purchase orders.
- Record supplier confirmations.
- Track delivery status and estimated arrival dates.
- Receive goods and update inventory.

### 7. Purchase Order Communication
- Prepare purchase order email content.
- Generate purchase order PDF documents.
- Gmail OAuth integration for procurement communication.
- Prepare supplier communication through WhatsApp.

### 8. Activity Log
- Record important procurement activities.
- Review operational updates and actions.

### 9. Administration
- Administrator and staff accounts.
- User access management.
- Workspace administration.

### 10. Multi-Company SaaS Development
The project is being extended to support public company registration and independent company workspaces.

The intended functionality includes:
- Public company registration.
- Automatic workspace creation.
- First registering user becomes the company Owner/Admin.
- Company-specific suppliers, products, inventory and purchase orders.
- Owner-managed staff accounts.
- Separation of company data.

**Deployment status:** Multi-company security, database migration and tenant-isolation testing must be completed before enabling public production registration.

---

## Technology Stack

| Layer | Technology |
|---|---|
| Backend | Python, FastAPI |
| Frontend | HTML, CSS, JavaScript |
| Database | SQLite / PostgreSQL |
| API Documentation | Swagger UI |
| Authentication | Application authentication |
| Gmail Integration | Google OAuth |
| PDF Generation | Python PDF generation |
| Version Control | Git and GitHub |
| Deployment | Render |

---

## Project Structure

```text
ProcurePilot/
│
├── app/
│   ├── main.py
│   ├── database.py
│   ├── models.py
│   ├── schemas.py
│   ├── services.py
│   └── static/
│       ├── app.js
│       ├── styles.css
│       └── index.html
│
├── .env.example
├── .gitignore
├── README.md
├── requirements.txt
├── upgrade_features.py
│
└── render.yaml
```

Local databases, environment files and private credentials should remain outside the public repository.

---

## Installation and Setup

### Prerequisites

- Python 3.10 or later
- pip
- Git

### 1. Clone the Repository

```bash
git clone https://github.com/Vishu-jeet/ProcurePilot.git
```

### 2. Navigate to the Project

```bash
cd ProcurePilot
```

### 3. Create a Virtual Environment

```bash
python3 -m venv .venv
```

Activate on macOS or Linux:

```bash
source .venv/bin/activate
```

Activate on Windows:

```bash
.venv\Scripts\activate