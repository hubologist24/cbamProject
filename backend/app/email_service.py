"""Outbound email. EMAIL_MODE=simulated (default: logs, never sends) | smtp | resend."""
import os
import smtplib
import uuid
from email.message import EmailMessage

import httpx

MODE = os.getenv("EMAIL_MODE", "simulated")
FROM = os.getenv("EMAIL_FROM", "cbam-desk@balticsteel.example")


def send(to: str, subject: str, body: str) -> dict:
    msg_id = f"<{uuid.uuid4()}@cbam-agent>"
    if MODE == "smtp":
        m = EmailMessage()
        m["From"], m["To"], m["Subject"], m["Message-ID"] = FROM, to, subject, msg_id
        m.set_content(body)
        with smtplib.SMTP(os.environ["SMTP_HOST"], int(os.getenv("SMTP_PORT", "587"))) as s:
            s.starttls()
            s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
            s.send_message(m)
        return {"mode": "smtp", "message_id": msg_id, "to": to}
    if MODE == "resend":
        r = httpx.post("https://api.resend.com/emails",
                       headers={"Authorization": f"Bearer {os.environ['RESEND_API_KEY']}"},
                       json={"from": FROM, "to": [to], "subject": subject, "text": body}, timeout=20)
        r.raise_for_status()
        return {"mode": "resend", "message_id": r.json().get("id", msg_id), "to": to}
    return {"mode": "simulated", "message_id": msg_id, "to": to,
            "note": "SIMULATED SEND - logged, not delivered"}
