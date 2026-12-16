"""Run the normal application locally, using API generation and configured retrieval devices.

Requires the configured PostgreSQL (pgvector) service. Starting does not call a
generation API; actual questions and PPT operations may incur provider usage.
"""
import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description='启动本地 API 后端及已构建前端')
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', default=8080, type=int)
    args = parser.parse_args()
    local_dependencies = ROOT / 'run' / 'python-pg-deps'
    if local_dependencies.is_dir():
        sys.path.insert(0, str(local_dependencies))
    sys.path.insert(0, str(ROOT / 'backend'))
    from core import platform_boot  # noqa: F401 — 必须在导入 SQLAlchemy 之前
    from llm.llm_api_config import get_api_config
    get_api_config().deepseek.api_key()
    import uvicorn
    uvicorn.run('main:app', host=args.host, port=args.port)


if __name__ == '__main__':
    main()
