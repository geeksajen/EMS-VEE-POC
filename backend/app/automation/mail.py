"""Sending mail through the SMTP server given in the environment, see app.config."""
from __future__ import annotations

import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

from .. import config

TIMEOUT_S = 20


class MailError(Exception):
    """The message is for the person who set the mail server up."""


def configured() -> bool:
    return bool(config.SMTP_HOST and config.MAIL_FROM)


def send(recipients: list[str], subject: str, body: str) -> str | None:
    """Returns a warning when only some of the recipients were accepted."""
    if not configured():
        raise MailError("還沒有設定寄信主機")
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = config.MAIL_FROM, ", ".join(recipients), subject
    msg["Date"], msg["Message-ID"] = formatdate(), make_msgid(domain="ems-vee.local")
    msg["Auto-Submitted"] = "auto-generated"  # asks out-of-office replies to stay away
    msg.set_content(body)
    try:
        kind = smtplib.SMTP_SSL if config.SMTP_SECURITY == "ssl" else smtplib.SMTP
        tls = {"context": ssl.create_default_context()}
        with kind(config.SMTP_HOST, config.SMTP_PORT, timeout=TIMEOUT_S, **(tls if config.SMTP_SECURITY == "ssl" else {})) as smtp:
            if config.SMTP_SECURITY not in ("ssl", "none"):
                smtp.starttls(**tls)
            if config.SMTP_USER and config.SMTP_PASSWORD:
                smtp.login(config.SMTP_USER, config.SMTP_PASSWORD)
            refused = smtp.send_message(msg)
    except smtplib.SMTPAuthenticationError as e:
        raise MailError("寄信主機不接受這組帳號密碼。Gmail 等服務要使用「應用程式密碼」") from e
    except smtplib.SMTPRecipientsRefused as e:
        raise MailError(f"寄信主機不接受收件人：{', '.join(e.recipients)}") from e
    except smtplib.SMTPNotSupportedError as e:
        raise MailError("寄信主機不支援目前設定的加密或登入方式，請檢查 EMS_SMTP_SECURITY") from e
    except ssl.SSLError as e:
        raise MailError("無法和寄信主機建立加密連線，請檢查 EMS_SMTP_SECURITY 與 EMS_SMTP_PORT") from e
    except (OSError, smtplib.SMTPException) as e:
        raise MailError(f"無法透過 {config.SMTP_HOST}:{config.SMTP_PORT} 寄信：{e}") from e
    return f"已寄給其他人，但寄信主機不接受：{', '.join(refused)}" if refused else None
