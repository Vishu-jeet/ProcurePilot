from datetime import datetime, timezone
from .models import Activity

def log(db, action: str, detail: str):
    db.add(Activity(action=action, detail=detail, created_at=datetime.now(timezone.utc)))
