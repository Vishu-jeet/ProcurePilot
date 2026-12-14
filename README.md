# ProcurePilot
### Intelligent Procurement & Inventory Management System

ProcurePilot is a procurement and inventory management platform designed to simplify purchasing operations, supplier management, stock monitoring and purchase order tracking. It provides a centralized workspace for managing procurement activities, comparing supplier offers and making informed purchasing decisions.

---

## Overview

Managing procurement manually can make it difficult to track inventory requirements, compare supplier quotations, monitor purchase orders and maintain accurate stock records.

ProcurePilot brings these activities together in one platform. It helps organizations manage their suppliers, maintain product catalogues, identify inventory requirements and follow purchase orders from approval through delivery and receiving.

## Key Features

### 1. Dashboard
- Centralized procurement overview.
- Inventory and purchase order summaries.
- Quick access to important procurement activities.
- Workspace-level information.

### 2. Inventory Management
- Add and manage inventory products.
- Monitor available stock quantities.
- Track inventory requirements and shortages.
- Update stock when purchase orders are received.

### 3. Supplier Management
- Register and maintain supplier information.
- Store supplier contact details.
- Maintain supplier reliability and delivery information.
- Manage supplier-specific product catalogues.

### 4. Supplier Product Catalogue
- Associate products with registered suppliers.
- Maintain product specifications and unit prices.
- Track supplier availability and delivery timelines.
- Compare available supplier offers.

### 5. AI-Assisted Procurement
- AI-assisted supplier information entry.
- AI-assisted inventory product entry.
- AI-assisted supplier product entry.
- Procurement copilot for analysing purchasing requirements and available supplier offers.

### 6. Purchase Order Management
- Create and manage purchase orders.
- Review order details and total costs.
- Approve purchase orders.
- Record supplier confirmation.
- Maintain delivery status and estimated arrival dates.
- Receive goods and update inventory.

### 7. Purchase Order Communication
- Prepare purchase order email content.
- Generate purchase order PDF documents.
- Integrate Gmail authorization for procurement communication.
- Prepare supplier communication through WhatsApp.

### 8. Activity Log
- Maintain a record of important procurement activities.
- Review operational updates and actions.

### 9. Administration
- Administrator and staff access.
- Workspace management.
- Centralized access to procurement operations.

---

## Technology Stack

| Layer | Technology |
|---|---|
| Backend | Python, FastAPI |
| Frontend | HTML, CSS, JavaScript |
| Database | SQLite / PostgreSQL |
| API Documentation | FastAPI / Swagger UI |
| Authentication | Application authentication and Google OAuth for Gmail |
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
│   └── static/
│       ├── app.js
│       ├── style.css
│       └── index.html
│
├── credentials/
│
├── .env.example
├── .gitignore
├── README.md
├── requirements.txt
├── render.yaml
│
└── procurepilot.db
```

*Note: Local database and credential files are excluded from the public repository. The structure above represents the main project components.*

---

## Installation and Setup

### Prerequisites

Make sure the following are installed:

- Python 3.10 or later
- pip
- Git

### 1. Clone the Repository

```bash
git clone https://github.com/YOUR_USERNAME/ProcurePilot.git
```

### 2. Navigate to the Project

```bash
cd ProcurePilot
```

### 3. Create a Virtual Environment

```bash
python3 -m venv .venv
```

Activate it on macOS or Linux:

```bash
source .venv/bin/activate
```

On Windows:

```bash
.venv\Scripts\activate
```

### 4. Install Dependencies

```bash
pip install -r requirements.txt
```

### 5. Configure Environment Variables

Create a local `.env` file using `.env.example` as a reference.

Configure the required database, application, administrator and security settings.

Never commit actual credentials, passwords, OAuth secrets or tokens to the repository.

### 6. Run the Application

```bash
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

### 7. Open ProcurePilot

Visit:

```text
http://127.0.0.1:8000
```

API documentation:

```text
http://127.0.0.1:8000/docs
```

---

## Gmail Integration

ProcurePilot supports Gmail-based purchase order communication through Google OAuth.

To configure Gmail integration:

1. Create a Google Cloud project.
2. Enable the Gmail API.
3. Configure the OAuth consent screen.
4. Create a Web application OAuth client.
5. Configure the redirect URI according to the application's environment.
6. Store the OAuth client credentials securely in the local credentials directory.
7. Authorize an eligible Gmail account.

The integration is intended to prepare purchase order communication and associated PDF documents for review before sending.

Production deployments must use HTTPS and securely configured OAuth credentials.

---

## Deployment

ProcurePilot can be deployed using Render.

The deployment process includes:

1. Push the project source code to GitHub.
2. Connect the GitHub repository to Render.
3. Configure the Python build command.
4. Configure the application start command.
5. Set production environment variables.
6. Configure a persistent database.
7. Deploy and verify the application.

Production configuration should use secure environment variables and a persistent database rather than relying on local development files.

---

## Security Considerations

- Keep `.env` files out of version control.
- Do not commit Google OAuth credentials or access tokens.
- Do not expose administrator passwords or session secrets.
- Use HTTPS in production.
- Store production database credentials securely.
- Use appropriate access permissions for administrator and staff accounts.

---

## Future Scope

Potential improvements include:

- Automated supplier quotation collection.
- External delivery and shipment tracking integrations.
- Advanced procurement analytics.
- Supplier performance reporting.
- Enhanced inventory forecasting.
- Additional communication integrations.

---

## Project Information

**Project Name:** ProcurePilot  
**Category:** Procurement and Inventory Management  
**Backend:** FastAPI  
**Frontend:** HTML, CSS and JavaScript  
**Database:** SQLite / PostgreSQL  
**Deployment Platform:** Render

---

*ProcurePilot — Intelligent Procurement. Better Decisions. Smarter Operations.*
