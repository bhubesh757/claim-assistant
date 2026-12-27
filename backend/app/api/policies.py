from __future__ import annotations

from fastapi import APIRouter, Depends

from app.auth import current_user
from app.db import connection

router = APIRouter(dependencies=[Depends(current_user)])


@router.get("/policies")
def list_policies() -> list[dict]:
    with connection() as conn:
        return conn.execute("SELECT policy_no, policy_version, holder_name, vehicle FROM policies "
                            "ORDER BY policy_no").fetchall()
