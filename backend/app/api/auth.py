from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth import authenticate, create_token, current_user

router = APIRouter()


class LoginIn(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=200)


def _public(user: dict) -> dict:
    return {"id": user["id"], "email": user["email"], "role": user["role"]}


@router.post("/auth/login")
def login(body: LoginIn) -> dict:
    user = authenticate(body.email, body.password)
    if user is None:
        raise HTTPException(status_code=401, detail="wrong email or password")
    return {"access_token": create_token(user), "token_type": "bearer", "user": _public(user)}


@router.get("/me")
def me(user: dict = Depends(current_user)) -> dict:
    return _public(user)
