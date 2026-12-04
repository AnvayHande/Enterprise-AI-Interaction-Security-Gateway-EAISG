from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.middleware.errors import (
    global_exception_handler,
    http_exception_handler,
    validation_exception_handler,
)
from backend.middleware.metrics import MetricsMiddleware, metrics_endpoint
from backend.routes import analyze, auth, dashboard, policies, reviews, settings
from database.config import settings as app_settings
from database.models import Base
from database.session import engine


@asynccontextmanager
async def lifespan(app: FastAPI):
    if app_settings.auto_create_tables:
        # Development convenience. In production, prefer `alembic upgrade head`.
        Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(
    title="EAISG Gateway API",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=app_settings.cors_origin_list,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

app.add_exception_handler(StarletteHTTPException, http_exception_handler)
app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.add_exception_handler(Exception, global_exception_handler)

app.add_middleware(MetricsMiddleware)


@app.middleware("http")
async def add_security_headers(request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    return response


app.include_router(auth.router, prefix="/api/v1/auth", tags=["auth"])
app.include_router(analyze.router, prefix="/api/v1/analyze", tags=["analyze"])
app.include_router(dashboard.router, prefix="/api/v1/dashboard", tags=["dashboard"])
app.include_router(policies.router, prefix="/api/v1/policies", tags=["policies"])
app.include_router(settings.router, prefix="/api/v1/settings", tags=["settings"])
app.include_router(reviews.router, prefix="/api/v1/reviews", tags=["reviews"])


@app.get("/api/v1/metrics", tags=["metrics"])
def get_metrics():
    return metrics_endpoint()


@app.get("/health")
def health_check():
    from sqlalchemy import text

    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception:
        return {"status": "error", "database": "unavailable"}
    return {"status": "ok"}
