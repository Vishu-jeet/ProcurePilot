from datetime import datetime, timezone
from .models import Activity

def log(db, action: str, detail: str, company_id=None):
    db.add(Activity(action=action, detail=detail, company_id=company_id, created_at=datetime.now(timezone.utc)))
