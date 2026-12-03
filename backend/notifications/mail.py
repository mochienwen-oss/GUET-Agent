"""Render and send a single campus message using the deployment's QQ mailbox."""
from datetime import UTC, datetime, timedelta, timezone
from email.message import EmailMessage
import smtplib
import ssl

from core.config import settings

BEIJING = timezone(timedelta(hours=8))
SOURCE_LABELS = {"notification": "通知", "todo": "待办", "exam": "考试"}


def utcnow():
    return datetime.now(UTC).replace(tzinfo=None)


def local_time(utc):
    return utc.replace(tzinfo=UTC).astimezone(BEIJING)


def next_digest(utc, send_time):
    now = local_time(utc)
    hour, minute = map(int, send_time.split(":"))
    due = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if due <= now:
        due += timedelta(days=1)
    return due.astimezone(UTC).replace(tzinfo=None)


class MailFailure(Exception):
    def __init__(self, outcome):
        super().__init__(outcome)
        self.outcome = outcome


def configured():
    return bool(settings.qq_smtp_sender.strip() and settings.qq_smtp_auth_code.get_secret_value().strip())


def send(recipient, subject, text, message_id=None):
    if not configured():
        raise MailFailure("unconfigured")
    message = EmailMessage()
    message["From"] = settings.qq_smtp_sender
    message["To"] = recipient
    message["Subject"] = subject
    if message_id:
        message["Message-ID"] = message_id
    message.set_content(text)
    submitting = False
    client = None
    try:
        client = smtplib.SMTP_SSL("smtp.qq.com", 465, timeout=15, context=ssl.create_default_context())
        client.login(settings.qq_smtp_sender, settings.qq_smtp_auth_code.get_secret_value())
        submitting = True
        client.send_message(message)
    except smtplib.SMTPRecipientsRefused as error:
        codes = [response[0] for response in error.recipients.values()]
        raise MailFailure("retry" if codes and all(400 <= code < 500 for code in codes) else "failed") from None
    except smtplib.SMTPResponseException as error:
        raise MailFailure("retry" if 400 <= error.smtp_code < 500 else "failed") from None
    except (OSError, smtplib.SMTPException):
        raise MailFailure("unknown" if submitting else "retry") from None
    finally:
        if client is not None:
            try:
                client.close()
            except OSError:
                pass


def render(template, events, *, priorities=()):
    def times(row):
        return row.get("due") or row.get("when") or ""

    if template == "deadline":
        events = sorted(events, key=lambda row: (not times(row), times(row)))
    lines = ["校园提醒", ""]
    if priorities:
        lines.append("优先查看")
        for row in priorities:
            lines.append(f"- [{SOURCE_LABELS[row['source']]}] {row['title']}")
        lines.append("")
    sections = ([(label, [row for row in events if row["source"] == source])
                 for source, label in SOURCE_LABELS.items()]
                if template == "grouped" else [("", events)])
    for heading, rows in sections:
        if heading and rows:
            lines.extend([heading, ""])
        for row in rows:
            title = row["title"]
            if not heading:
                title = f"[{SOURCE_LABELS[row['source']]}] {title}"
            details = [row.get("course"), row.get("detail")]
            if times(row):
                time = datetime.fromisoformat(times(row)).astimezone(BEIJING)
                details.append(time.strftime("%m月%d日 %H:%M"))
            lines.extend([f"- {title}", "  " + " · ".join(value for value in details if value)])
            if row.get("url"):
                lines.append("  " + row["url"])
        if heading and rows:
            lines.append("")
    return "校园提醒 · %d 项" % len(events), "\n".join(lines).strip() + "\n"
