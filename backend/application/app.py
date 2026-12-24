"""Single supported campus service assembly for the desktop and its API host."""

from core import platform_boot  # noqa: F401 — initialize before importing SQLAlchemy
from application.desktop_full import current

profile = current()
if profile is None:
    raise RuntimeError(
        "校园服务配置未初始化。请使用正式桌面启动器，或通过 "
        "scripts/runtime/campus_full_local.py --pg-config <配置路径> 初始化同一校园服务。"
    )

from application.campus_real_local import create_app
from conversations import routes as chat_router

app = create_app(profile.origin, synthetic=profile.synthetic, challenge_seconds=profile.challenge_seconds,
                 audit=profile.record_request if profile.audit else None, full_profile=profile)
app.include_router(chat_router.router, prefix="/api", tags=["chat"])
