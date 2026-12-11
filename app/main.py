"""REST API МурСтанції та віддача мобільного вебінтерфейсу."""
import os
import threading

from fastapi import Depends, FastAPI, Header, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app import services as svc
from app.db import DEFAULT_DB, connect, init_db

STATIC = os.path.join(os.path.dirname(os.path.dirname(__file__)), "static")


def create_app(db_path: str = DEFAULT_DB) -> FastAPI:
    app = FastAPI(title="МурСтанція API", version="1.0.0")
    conn = connect(db_path)
    init_db(conn)
    lock = threading.Lock()  # одне з'єднання SQLite на процес: серіалізуємо доступ
    app.state.conn = conn

    def db():
        with lock:
            yield conn

    def current_user(authorization: str = Header(default=""), c=Depends(db)):
        token = authorization.removeprefix("Bearer ").strip()
        user = svc.user_by_token(c, token)
        if not user:
            raise svc.DomainError("unauthorized", "Потрібно увійти в систему", 401)
        return user

    @app.exception_handler(svc.DomainError)
    async def domain_error(_: Request, e: svc.DomainError):
        return JSONResponse(status_code=e.status, content={"error": e.code, "message": e.message})

    class RegisterIn(BaseModel):
        email: str
        password: str
        name: str

    class LoginIn(BaseModel):
        email: str
        password: str

    class TopUpIn(BaseModel):
        amount_uah: int

    class FeedIn(BaseModel):
        portions: int = 1

    class RefillIn(BaseModel):
        comment: str = ""

    @app.post("/api/auth/register", status_code=201)
    def register(body: RegisterIn, c=Depends(db)):
        user = svc.register(c, body.email, body.password, body.name)
        return {"user": user, "token": svc.login(c, body.email, body.password)}

    @app.post("/api/auth/login")
    def login(body: LoginIn, c=Depends(db)):
        token = svc.login(c, body.email, body.password)
        return {"token": token, "user": svc.user_by_token(c, token)}

    @app.post("/api/auth/logout")
    def logout(authorization: str = Header(default=""), c=Depends(db)):
        svc.logout(c, authorization.removeprefix("Bearer ").strip())
        return {"ok": True}

    @app.get("/api/me")
    def me(user=Depends(current_user)):
        return user

    @app.get("/api/stations")
    def stations(sort: str = "hungry", c=Depends(db), user=Depends(current_user)):
        return svc.list_stations(c, sort)

    @app.get("/api/stations/{station_id}")
    def station(station_id: int, c=Depends(db), user=Depends(current_user)):
        return svc.get_station(c, station_id)

    @app.post("/api/stations/{station_id}/feed")
    def feed(station_id: int, body: FeedIn, c=Depends(db), user=Depends(current_user)):
        return svc.feed(c, user["id"], station_id, body.portions)

    @app.post("/api/wallet/top-up")
    def top_up(body: TopUpIn, c=Depends(db), user=Depends(current_user)):
        return svc.top_up(c, user["id"], body.amount_uah * 100)

    @app.get("/api/history")
    def history(c=Depends(db), user=Depends(current_user)):
        return svc.history(c, user["id"])

    @app.get("/api/volunteer/notifications")
    def notifications(c=Depends(db), user=Depends(current_user)):
        return svc.notifications(c, user)

    @app.get("/api/volunteer/maintenance")
    def maintenance(c=Depends(db), user=Depends(current_user)):
        return svc.maintenance_log(c, user)

    @app.post("/api/volunteer/stations/{station_id}/refill")
    def refill(station_id: int, body: RefillIn, c=Depends(db), user=Depends(current_user)):
        return svc.refill(c, user, station_id, body.comment)

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/")
    def index():
        return FileResponse(os.path.join(STATIC, "index.html"))

    @app.get("/manifest.webmanifest")
    def manifest():
        return FileResponse(os.path.join(STATIC, "manifest.webmanifest"), media_type="application/manifest+json")

    return app


app = create_app()
