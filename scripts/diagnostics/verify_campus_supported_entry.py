"""Offline: one supported app; no unconfigured fallback into the retired web stack."""
import asyncio
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
ORIGIN = 'https://127.0.0.1:19752'
runtime = Path(sys.executable).parent.parent
sys.path[:0] = [str(ROOT/'backend'), str(runtime/'rag-deps')]
os.environ.update(DATABASE_URL='sqlite:///:memory:', ALLOWED_ORIGINS=json.dumps([ORIGIN]),
                  LLM_API_CONFIG_PATH='fixture-unconfigured', REDIS_URL='',
                  REGULATIONS_SNAPSHOT_PATH='', REGULATIONS_VECTORS_PATH='',
                  HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
from pydantic_settings import BaseSettings
original_init = BaseSettings.__init__
def settings_without_dotenv(self, *args, **kwargs):
    return original_init(self, *args, **{**kwargs, '_env_file':None})
with patch.object(BaseSettings, '__init__', settings_without_dotenv):
    from application import desktop_full
    try:
        from application.app import app
    except RuntimeError as exc:
        assert 'campus_full_local.py' in str(exc), str(exc)
    else:
        raise AssertionError('Unconfigured process launched another application')
    assert 'presentations.routes' not in sys.modules and 'knowledge.routes.catalog' not in sys.modules
    desktop_full.activate(ORIGIN, ROOT, synthetic=True)
    from application.app import app
    from httpx import ASGITransport, AsyncClient
    async def check():
        async with AsyncClient(transport=ASGITransport(app),base_url=ORIGIN,headers={'Origin':ORIGIN}) as client:
            health = await client.get('/api/desktop/health')
            assert health.status_code == 200 and health.json()['service']==desktop_full.VERSION, (health.status_code,health.text)
            for path in ('/api/admin','/api/ppt','/api/ppt/jobs','/index.html'):
                assert (await client.get(path)).status_code == 404, path
            result = await client.get('/api/auth/me')
            assert result.status_code == 401, result.status_code
            assert app.state.desktop_full is desktop_full.current()
    asyncio.run(check())
print('PASS: unconfigured fails closed; configured campus health; retired routes absent; no synthetic login')
