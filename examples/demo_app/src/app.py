"""A small users API."""

import sqlite3

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import db

app = FastAPI()


@app.exception_handler(RequestValidationError)
def invalid(request: Request, error: RequestValidationError) -> JSONResponse:
    """Explain what is wrong without repeating the input, which may hold private data."""
    detail = [{key: e[key] for key in ("type", "loc", "msg")} for e in error.errors()]
    return JSONResponse({"detail": detail}, status_code=422)


class NewUser(BaseModel):
    name: str
    email: str
    password: str


class Login(BaseModel):
    user_id: int
    password: str


def _view(user: sqlite3.Row, admin: bool) -> dict[str, object]:
    view = {"id": user["id"], "name": user["name"]}
    return {**view, "email": user["email"]} if admin else view


@app.post("/users", status_code=201)
def create(user: NewUser) -> dict[str, object]:
    """Create a normal user."""
    return {"id": db.create_user(user.name, user.email, user.password), "name": user.name}


@app.post("/login")
def login(body: Login) -> dict[str, str]:
    """Return a session token. Send it as the X-Session header."""
    token = db.log_in(body.user_id, body.password)
    if token is None:
        raise HTTPException(401, "Wrong user or password")
    return {"token": token}


@app.get("/users/{user_id}")
def read(user_id: int, x_session: str = Header("")) -> dict[str, object]:
    """Return one user."""
    user = db.get_user(user_id)
    if user is None:
        raise HTTPException(404, "User not found")
    return _view(user, db.is_admin_session(x_session))


@app.get("/users")
def search(search: str = "", x_session: str = Header("")) -> list[dict[str, object]]:
    """Find users by name."""
    admin = db.is_admin_session(x_session)
    return [_view(user, admin) for user in db.search_users(search)]
