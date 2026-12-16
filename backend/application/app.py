"""API-only FastAPI assembly; the embedded desktop selects a restricted profile."""

from core import platform_boot  # noqa: F401 — 必须在任何 SQLAlchemy 导入之前

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from core.errors import ApiError
from core.config import settings
from application.desktop_full import current as desktop_profile

_profile = desktop_profile()
if _profile is not None:
    from application.campus_real_local import create_app as create_loopback_app
    app = create_loopback_app(_profile.origin, synthetic=_profile.synthetic,
                              challenge_seconds=_profile.challenge_seconds,
                              audit=_profile.record_request if _profile.audit else None,
                              full_profile=_profile)
else:
    from application.lifespan import lifespan
    from artifacts import routes as files_router
    from campus import classrooms as campus_query_router, schedule as campus_schedule_router, task_routes
    from campus.portal import routes as portal_router
    from knowledge.routes import catalog as admin_router, review as admin_review
    from memory import routes as memories_router
    from notifications import routes as email_notifications
    from presentations import routes as ppt_router
    from security import routes as auth_router


    app = FastAPI(title="校园知识库助手 API", version="3.0.0", lifespan=lifespan)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "X-CSRF-Token"],
    )


    @app.exception_handler(ApiError)
    async def api_error_handler(request: Request, exc: ApiError):
        return JSONResponse(status_code=exc.status_code, content={"error": exc.message})


    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: RequestValidationError):
        return JSONResponse(status_code=422, content={"error": "请求参数不合法"})


    @app.get("/api/health")
    def health():
        return {"status": "ok"}


    # 路由挂载
    app.include_router(auth_router.router, prefix="/api/auth", tags=["auth"])
    app.include_router(ppt_router.router, prefix="/api", tags=["ppt"])
    app.include_router(files_router.router, prefix="/api", tags=["files"])
    app.include_router(task_routes.router, prefix="/api", tags=["files"])
    app.include_router(campus_query_router.router, prefix="/api", tags=["campus"])
    app.include_router(campus_schedule_router.router, prefix="/api", tags=["campus"])
    app.include_router(memories_router.router, prefix="/api", tags=["memories"])
    app.include_router(portal_router.router, prefix="/api", tags=["portal"])
    app.include_router(email_notifications.router, prefix="/api", tags=["email-notifications"])
    app.include_router(admin_router.router, prefix="/api/admin", tags=["admin"])
    app.include_router(admin_review.router, prefix="/api/admin/review", tags=["review"])


# Same handlers and SSE contract in standalone-backend and embedded desktop launch.
from conversations import routes as chat_router

app.include_router(chat_router.router, prefix="/api", tags=["chat"])
