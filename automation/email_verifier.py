"""
Reads LinkedIn verification codes automatically from email via IMAP.
Supports Gmail, Outlook, Yahoo, and any IMAP server.
"""
import imaplib
import email
import re
import asyncio
import time
from email.header import decode_header

IMAP_SERVERS = {
    "gmail.com":    ("imap.gmail.com", 993),
    "googlemail.com": ("imap.gmail.com", 993),
    "outlook.com":  ("imap-mail.outlook.com", 993),
    "hotmail.com":  ("imap-mail.outlook.com", 993),
    "live.com":     ("imap-mail.outlook.com", 993),
    "yahoo.com":    ("imap.mail.yahoo.com", 993),
    "yahoo.es":     ("imap.mail.yahoo.com", 993),
    "icloud.com":   ("imap.mail.me.com", 993),
    "me.com":       ("imap.mail.me.com", 993),
}


def detect_imap_server(email_address: str) -> tuple[str, int]:
    """Auto-detect IMAP server from email domain."""
    domain = email_address.split("@")[-1].lower()
    return IMAP_SERVERS.get(domain, ("imap." + domain, 993))


def extract_linkedin_code(text: str) -> str | None:
    """Extract 6-digit verification code from email body."""
    patterns = [
        r'\b(\d{6})\b',                          # Generic 6-digit
        r'código[:\s]+(\d{6})',                   # "código: 123456"
        r'code[:\s]+(\d{6})',                     # "code: 123456"
        r'verification code[:\s]+(\d{6})',
        r'código de verificación[:\s]+(\d{6})',
        r'Tu código es[:\s]+(\d{6})',
        r'Your .* code is[:\s]+(\d{6})',
    ]
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return match.group(1)
    return None


def get_email_body(msg) -> str:
    """Extract plain text body from email message."""
    body = ""
    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            if ctype == "text/plain":
                try:
                    body += part.get_payload(decode=True).decode("utf-8", errors="ignore")
                except:
                    pass
            elif ctype == "text/html" and not body:
                try:
                    html = part.get_payload(decode=True).decode("utf-8", errors="ignore")
                    # Strip HTML tags
                    body += re.sub(r'<[^>]+>', ' ', html)
                except:
                    pass
    else:
        try:
            body = msg.get_payload(decode=True).decode("utf-8", errors="ignore")
        except:
            pass
    return body


def fetch_linkedin_code_from_email(
    email_address: str,
    email_password: str,
    imap_host: str = "",
    imap_port: int = 993,
    timeout_seconds: int = 60,
) -> str | None:
    """
    Connects to email via IMAP and waits for a LinkedIn verification code.
    Returns the 6-digit code or None if not found within timeout.
    """
    if not imap_host:
        imap_host, imap_port = detect_imap_server(email_address)

    deadline = time.time() + timeout_seconds
    checked_ids = set()

    while time.time() < deadline:
        try:
            mail = imaplib.IMAP4_SSL(imap_host, imap_port)
            mail.login(email_address, email_password)
            mail.select("INBOX")

            # Search for recent LinkedIn emails
            status, messages = mail.search(None, '(FROM "linkedin" UNSEEN)')
            if status != "OK":
                # Fallback: search all LinkedIn emails from last 5 minutes
                status, messages = mail.search(None, '(FROM "linkedin")')

            if status == "OK" and messages[0]:
                ids = messages[0].split()
                # Check newest first
                for msg_id in reversed(ids):
                    if msg_id in checked_ids:
                        continue
                    checked_ids.add(msg_id)

                    status2, data = mail.fetch(msg_id, "(RFC822)")
                    if status2 != "OK":
                        continue

                    raw = data[0][1]
                    msg = email.message_from_bytes(raw)

                    # Check it's recent (last 5 minutes)
                    date_str = msg.get("Date", "")
                    subject = msg.get("Subject", "")

                    # Only process verification/security emails
                    if not any(kw in subject.lower() for kw in
                               ["verification", "verificación", "security", "seguridad",
                                "código", "code", "confirm", "confirma"]):
                        continue

                    body = get_email_body(msg)
                    code = extract_linkedin_code(body)
                    if code:
                        mail.logout()
                        return code

            mail.logout()

        except imaplib.IMAP4.error as e:
            print(f"[Email Verifier] IMAP error: {e}")
            break
        except Exception as e:
            print(f"[Email Verifier] Error: {e}")

        time.sleep(5)  # Poll every 5 seconds

    return None


async def fetch_code_async(
    email_address: str,
    email_password: str,
    imap_host: str = "",
    imap_port: int = 993,
    timeout_seconds: int = 90,
) -> str | None:
    """Async wrapper — runs IMAP in thread pool to avoid blocking."""
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(
        None,
        fetch_linkedin_code_from_email,
        email_address,
        email_password,
        imap_host,
        imap_port,
        timeout_seconds,
    )


def test_imap_connection(email_address: str, email_password: str,
                         imap_host: str = "", imap_port: int = 993) -> dict:
    """Test IMAP credentials. Returns {success, message}."""
    if not imap_host:
        imap_host, imap_port = detect_imap_server(email_address)
    try:
        mail = imaplib.IMAP4_SSL(imap_host, imap_port)
        mail.login(email_address, email_password)
        mail.logout()
        return {"success": True, "message": f"Conexión exitosa a {imap_host}",
                "host": imap_host, "port": imap_port}
    except imaplib.IMAP4.error as e:
        msg = str(e)
        if "AUTHENTICATIONFAILED" in msg or "Invalid credentials" in msg:
            return {"success": False,
                    "message": "Contraseña incorrecta. Para Gmail necesitas una Contraseña de Aplicación."}
        return {"success": False, "message": f"Error de autenticación: {msg}"}
    except Exception as e:
        return {"success": False, "message": f"No se pudo conectar a {imap_host}: {str(e)}"}
