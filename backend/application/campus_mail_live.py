"""Account-scoped desktop mail settings and submission of an explicitly reviewed snapshot."""
from secrets import token_hex
from database.db import EmailNotificationDelivery as Delivery, EmailNotificationPreference as Preference, SessionLocal
from core.errors import ApiError
from notifications import mail, routes
from security.rate_limit import check_campus_email


def settings(user):
    with SessionLocal() as db:
        value=routes.get_settings(user,db)
    return {**value,'mail_ready':mail.configured(),'availability':'ready' if mail.configured() else 'unavailable',
            'reason':None if mail.configured() else 'mail_not_configured'}


def save(user, draft):
    if draft.enabled and not mail.configured():
        raise ApiError(503,'mail_not_configured')
    with SessionLocal() as db:
        routes.save_settings(routes.EmailPreferences.model_validate(draft.model_dump()),user,db)
    return settings(user)


def deliveries(user):
    with SessionLocal() as db:
        return routes.list_deliveries(user,db)


def start(user,address):
    checked=routes.VerificationAddress(email=address)
    with SessionLocal() as db:
        return routes.start_verification(checked,user,db)


def verify(user,code):
    with SessionLocal() as db:
        routes.confirm_address(routes.VerificationCode(code=code),user,db)
    return settings(user)


def send_reviewed(user, token, recipient, subject, body, sources):
    """Snapshot already approved through the UI. Never rebuild / regenerate it or retry unknown delivery."""
    now=mail.utcnow(); ident=token_hex(16)
    if not mail.configured():
        raise ApiError(503,'mail_not_configured')
    from notifications.service import _active_school_session
    with SessionLocal() as db:
        row=db.query(Preference).filter_by(user_id=user.id).with_for_update().first()
        if not row or not recipient or row.verified_email!=recipient:
            raise ApiError(409,'email_recipient_changed')
        if not _active_school_session(db,user.id,token,now):
            raise ApiError(428,'school_session_expired')
        check_campus_email(user.id)
        # Do not queue for automated dispatch: only send the exact reviewed text, once.
        db.add(Delivery(id=ident,user_id=user.id,preference_revision=row.revision,details={
            'manual_events':[],'sources':list(sources)},status='sending',attempts=1,updated_at=now,next_attempt_at=now))
        db.commit()
    try:
        mail.send(recipient,subject,body,message_id=f'<{ident}@sai.local>')
        status='sent'
    except mail.MailFailure as failure:
        status='unknown' if failure.outcome=='unknown' else 'failed'
    except Exception:
        status='unknown'
    with SessionLocal() as db:
        row=db.get(Delivery,ident);row.status=status;row.updated_at=mail.utcnow();db.commit()
    return {'id':ident,'trigger':'manual','status':status,'phase':status,'sources':list(sources),
            'updated_at':mail.utcnow().isoformat(),'simulation':False}
