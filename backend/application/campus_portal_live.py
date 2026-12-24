"""Desktop adapter to the existing portal push channel. Events are dirty signals, not notifications."""
import asyncio
from fastapi import Depends,Request
from fastapi.responses import StreamingResponse
from campus.portal import hub
from core.errors import ApiError
from database.db import SessionLocal,User
from security.auth import require_auth


def register(app,portal,*,synthetic,school_token,overview):
    def active(request:Request):
        # Short transaction. Never keep a live ORM session for the lifetime of a stream.
        with SessionLocal() as db:
            return school_token(request,require_auth(request,db))

    @app.get('/api/portal/status')
    def status(request:Request,user:User=Depends(require_auth)):
        token=school_token(request,user)
        portal.session_cookies(token)
        return {'session_ready':True,'push':hub.state(token) if not synthetic else
                {'state':'simulation','connected':False,'subscribers':0}}

    @app.post('/api/portal/overview/refresh')
    def refresh(request:Request,user:User=Depends(require_auth)):
        token=school_token(request,user)
        result=overview(request,user)
        if not synthetic:
            from notifications import campus, mail, service
            if mail.configured():
                observed=mail.utcnow()
                source_states=result.get('sources') or {}
                data={}
                for name,key in [('notification','notifications'),('todo','todos')]:
                    s=source_states.get(name,'ok')
                    values=[{**row,'url':row.get('link')} for row in result[key]]
                    data[name]=(s, campus.portal_events(name,values,None,observed) if s=='ok' else [])
                service.record_collection(user.id,token,observed,data)
        return result

    @app.get('/api/portal/stream')
    async def stream(request:Request,token:str=Depends(active)):
        await asyncio.to_thread(portal.session_cookies,token)
        queue=asyncio.Queue() if synthetic else await hub.subscribe(token)
        if synthetic:
            queue.put_nowait({'kind':'resync','simulation':True})
        async def frames():
            try:
                yield 'retry: 3000\n\n'
                yield hub.payload('status',state='simulation' if synthetic else hub.state(token)['state'])
                while not await request.is_disconnected():
                    try:
                        message=await asyncio.wait_for(queue.get(),timeout=15)
                    except asyncio.TimeoutError:
                        message=None
                    try:
                        if await asyncio.to_thread(active,request)!=token:
                            break
                    except ApiError:
                        yield hub.payload('expired')
                        break
                    yield ': ping\n\n' if message is None else hub.payload(**message)
                    if synthetic: break
            finally:
                if not synthetic: await hub.unsubscribe(token,queue)
        return StreamingResponse(frames(),media_type='text/event-stream',headers={
            'Cache-Control':'no-store','X-Accel-Buffering':'no'})
