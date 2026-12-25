#!/usr/bin/env python3
"""Allowlist editor for Parramato. Trusts only the email nginx sets from oauth2-proxy."""

import json
import os
import re
import sys
from email.parser import BytesParser
from email.policy import HTTP
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bolna
import desk
import leads
import listings

ALLOW = Path(os.environ.get("PARRAMATO_ALLOW", "/etc/parramato/allowed-emails.txt"))
ADMIN_FILE = Path(os.environ.get("PARRAMATO_ADMIN_FILE", "/etc/parramato/admin-email"))
PAGE = Path(__file__).with_name("access.html")
HOST = "127.0.0.1"
PORT = int(os.environ.get("PARRAMATO_ACCESS_PORT", "4181"))
ORIGIN = "https://parramato.com"
EMAIL_RE = re.compile(r"^[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,}$")


def admin_email():
    if ADMIN_FILE.exists():
        text = ADMIN_FILE.read_text().strip().lower()
        if text:
            return text
    return "souvik131@gmail.com"


def read_emails():
    if not ALLOW.exists():
        return []
    seen = []
    for line in ALLOW.read_text().splitlines():
        email = line.strip().lower()
        if not email or email.startswith("#") or email in seen:
            continue
        seen.append(email)
    return seen


def write_emails(emails):
    admin = admin_email()
    if admin not in emails:
        emails = [admin, *emails]
    text = "".join(f"{email}\n" for email in emails)
    tmp = ALLOW.with_name(ALLOW.name + ".tmp")
    tmp.write_text(text)
    os.chmod(tmp, 0o640)
    os.replace(tmp, ALLOW)


class Handler(BaseHTTPRequestHandler):
    server_version = "parramato-access"

    def log_message(self, fmt, *args):
        print("%s %s" % (self.address_string(), fmt % args), flush=True)

    def caller(self):
        return (self.headers.get("X-Parramato-Email") or "").strip().lower()

    def same_origin(self):
        origin = self.headers.get("Origin")
        return not origin or origin == ORIGIN

    def send_json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def ask_events(self, messages, homes=None, conversation=None):
        try:
            yield from desk.answer_events(messages, homes, email=self.caller(), conversation=conversation)
        except Exception as exc:
            print(f"ask failed {type(exc).__name__}: {str(exc)[:200]}", flush=True)
            yield {"type": "error", "text": "Something went wrong while looking that up. Please try again."}

    def send_events(self, events):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        for event in events:
            line = "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"
            self.wfile.write(line.encode())
            self.wfile.flush()

    def send_html(self, code, body):
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def read_json(self, limit=80000):
        kind = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if kind != "application/json":
            return None
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return None
        if length < 0 or length > limit:
            return None
        raw = self.rfile.read(length) if length else b""
        try:
            data = json.loads(raw.decode() or "{}")
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None
        return data if isinstance(data, dict) else None

    def read_multipart(self, limit=50_000_000):
        kind = self.headers.get("Content-Type") or ""
        if "multipart/form-data" not in kind.lower():
            return None
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return None
        if length <= 0 or length > limit:
            return None
        raw = self.rfile.read(length)
        message = BytesParser(policy=HTTP).parsebytes(
            b"Content-Type: " + kind.encode() + b"\r\n\r\n" + raw
        )
        fields = {}
        files = {}
        for part in message.iter_parts():
            name = part.get_param("name", header="content-disposition")
            if not name:
                continue
            filename = part.get_filename()
            payload = part.get_payload(decode=True) or b""
            if filename:
                files[name] = {
                    "filename": filename,
                    "content_type": part.get_content_type(),
                    "data": payload,
                }
            else:
                fields[name] = payload.decode(errors="replace")
        return {"fields": fields, "files": files}

    def send_file(self, path, content_type):
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type or "application/octet-stream")
        self.send_header("Cache-Control", "private, max-age=3600")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def require_user(self):
        if not self.caller():
            self.send_json(401, {"error": "Sign in required."})
            return False
        return True

    def payload(self):
        emails = read_emails()
        admin = admin_email()
        return {
            "emails": [{"email": email, "admin": email == admin} for email in emails],
        }

    def guard_admin(self):
        if not self.same_origin():
            self.send_json(403, {"error": "That request was refused."})
            return False
        if self.caller() != admin_email():
            self.send_json(403, {"error": "Only the admin can change access."})
            return False
        return True

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/api/me":
            email = self.caller()
            if not email:
                self.send_json(401, {"error": "Sign in required."})
                return
            self.send_json(200, {"email": email, "admin": email == admin_email()})
            return
        if path == "/api/access":
            if not self.guard_admin():
                return
            self.send_json(200, self.payload())
            return
        if path == "/api/notes":
            if not self.caller():
                self.send_json(401, {"error": "Sign in required."})
                return
            self.send_json(200, {"notes": desk.load_notes()})
            return
        if path == "/api/book":
            if not self.require_user():
                return
            self.send_json(200, listings.book_payload())
            return
        if path == "/api/leads":
            if not self.caller():
                self.send_json(401, {"error": "Sign in required."})
                return
            self.send_json(200, {"leads": list(reversed(leads.load_leads()))})
            return
        if path.startswith("/api/media/"):
            if not self.require_user():
                return
            media_id = path.rsplit("/", 1)[-1]
            found = listings.media_meta(media_id)
            if not found:
                self.send_json(404, {"error": "That file is not on the desk."})
                return
            suffix = found.suffix.lower()
            types = {".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp", ".mp4": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm"}
            self.send_file(found, types.get(suffix, "application/octet-stream"))
            return
        if path in ("/access", "/access/"):
            if self.caller() != admin_email():
                self.send_html(403, "Only the admin can open this page.")
                return
            self.send_html(200, PAGE.read_text())
            return
        self.send_json(404, {"error": "Not found."})

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if path == "/api/bolna-session":
            if not self.same_origin() or not self.caller():
                self.send_json(401, {"error": "Sign in required."})
                return
            data = self.read_json() or {}
            mode = "qualify" if data.get("mode") == "qualify" else "desk"
            code, payload = bolna.mint_session(data.get("user_data"), mode)
            self.send_json(code, payload)
            return
        if path.startswith("/api/bolna-tool/"):
            if not bolna.authorized(self.headers.get("Authorization")):
                self.send_json(401, {"error": "That request was refused."})
                return
            data = self.read_json() or {}
            name = path.rsplit("/", 1)[-1]
            self.send_json(200, bolna.run_tool(name, data))
            return
        if path == "/api/ask":
            if not self.same_origin() or not self.caller():
                self.send_json(401, {"error": "Sign in required."})
                return
            data = self.read_json(300000)
            if not isinstance(data, dict):
                self.send_json(400, {"error": "Send the customer's requirement."})
                return
            if data.get("restore"):
                self.send_json(200, desk.conversation_for(self.caller(), data.get("conversation")))
                return
            messages = data.get("messages")
            if not isinstance(messages, list):
                self.send_json(400, {"error": "Send the customer's requirement."})
                return
            homes = data.get("homes") if isinstance(data.get("homes"), list) else []
            self.send_events(self.ask_events(messages, homes, data.get("conversation")))
            return
        if path == "/api/leads":
            if not self.same_origin() or not self.caller():
                self.send_json(401, {"error": "Sign in required."})
                return
            data = self.read_json()
            if not isinstance(data, dict):
                self.send_json(400, {"error": "Send the lead to save."})
                return
            try:
                self.send_json(200, {"lead": leads.add_from_broker(data, self.caller())})
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            except Exception as exc:
                print(f"lead save failed {type(exc).__name__}: {str(exc)[:200]}", flush=True)
                self.send_json(500, {"error": "The lead could not be saved."})
            return
        if path == "/api/leads/archive":
            if not self.same_origin() or not self.caller():
                self.send_json(401, {"error": "Sign in required."})
                return
            data = self.read_json()
            if not isinstance(data, dict):
                self.send_json(400, {"error": "Say which lead to archive."})
                return
            try:
                self.send_json(200, {"lead": leads.set_archived(data.get("id"), data.get("archived", True))})
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            except Exception as exc:
                print(f"lead archive failed {type(exc).__name__}: {str(exc)[:200]}", flush=True)
                self.send_json(500, {"error": "The lead could not be archived."})
            return
        if path == "/api/qualify":
            if not self.same_origin() or not self.caller():
                self.send_json(401, {"error": "Sign in required."})
                return
            data = self.read_json(300000)
            if not isinstance(data, dict):
                self.send_json(400, {"error": "Send the customer's answers."})
                return
            messages = data.get("messages")
            if not isinstance(messages, list):
                self.send_json(400, {"error": "Send the customer's answers."})
                return
            try:
                self.send_json(200, leads.qualify(messages, self.caller()))
            except Exception as exc:
                print(f"qualify failed {type(exc).__name__}: {str(exc)[:200]}", flush=True)
                self.send_json(500, {"error": "The lead could not be read. Please try again."})
            return
        if path == "/api/notes":
            if not self.same_origin() or not self.caller():
                self.send_json(401, {"error": "Sign in required."})
                return
            data = self.read_json()
            if not isinstance(data, dict):
                self.send_json(400, {"error": "Send the note to save."})
                return
            try:
                self.send_json(200, {"note": desk.store_note(data, self.caller())})
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            return
        if path == "/api/listings":
            if not self.same_origin() or not self.require_user():
                if not self.caller():
                    return
                self.send_json(403, {"error": "That request was refused."})
                return
            data = self.read_json(120000)
            if not isinstance(data, dict):
                self.send_json(400, {"error": "Send the listing."})
                return
            try:
                self.send_json(200, {"listing": listings.store_listing(data, self.caller())})
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            return
        if path == "/api/listings/archive":
            if not self.same_origin() or not self.require_user():
                if not self.caller():
                    return
                self.send_json(403, {"error": "That request was refused."})
                return
            data = self.read_json()
            if not isinstance(data, dict):
                self.send_json(400, {"error": "Say which listing to archive."})
                return
            try:
                listing = listings.set_archived(data.get("id"), data.get("archived", True))
                self.send_json(200, {"listing": listing})
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            return
        if path == "/api/listings/import":
            if not self.same_origin() or not self.require_user():
                if not self.caller():
                    return
                self.send_json(403, {"error": "That request was refused."})
                return
            payload = self.read_multipart(62_000_000)
            if not payload:
                self.send_json(400, {"error": "Send the WhatsApp zip."})
                return
            uploaded = payload["files"].get("file") or next(iter(payload["files"].values()), None)
            if not uploaded:
                self.send_json(400, {"error": "Send the WhatsApp zip."})
                return
            try:
                self.send_json(200, listings.import_whatsapp_zip(uploaded["data"], self.caller()))
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            return
        if path == "/api/listings/fetch-contact":
            if not self.same_origin() or not self.require_user():
                if not self.caller():
                    return
                self.send_json(403, {"error": "That request was refused."})
                return
            data = self.read_json()
            if not isinstance(data, dict):
                self.send_json(400, {"error": "Say which new flat to look up."})
                return
            try:
                self.send_json(200, {"contact": listings.fetch_builder_contact(data.get("id") or data.get("reg"))})
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            return
        if path == "/api/listings/parse":
            if not self.same_origin() or not self.require_user():
                if not self.caller():
                    return
                self.send_json(403, {"error": "That request was refused."})
                return
            data = self.read_json(120000)
            if not isinstance(data, dict):
                self.send_json(400, {"error": "Paste the listing text."})
                return
            try:
                self.send_json(200, {"listing": listings.parse_listing(data.get("text"))})
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            return
        if path == "/api/overlay":
            if not self.same_origin() or not self.require_user():
                if not self.caller():
                    return
                self.send_json(403, {"error": "That request was refused."})
                return
            data = self.read_json()
            if not isinstance(data, dict):
                self.send_json(400, {"error": "Send the property update."})
                return
            try:
                pid = data.get("id") or data.get("reg")
                if data.get("phone"):
                    overlay = listings.add_contact(pid, data, self.caller())
                elif data.get("maps_url") or data.get("lat") not in (None, "") or data.get("lng") not in (None, ""):
                    overlay = listings.set_geo(pid, data.get("lat"), data.get("lng"), data.get("maps_url") or "", data.get("place") or "")
                else:
                    raise ValueError("Send a contact number or a location.")
                self.send_json(200, {"overlay": overlay})
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            return
        if path == "/api/geo":
            if not self.same_origin() or not self.require_user():
                if not self.caller():
                    return
                self.send_json(403, {"error": "That request was refused."})
                return
            data = self.read_json()
            if not isinstance(data, dict):
                self.send_json(400, {"error": "Send a location."})
                return
            pin = listings.resolve_pin(data.get("maps_url") or "", data.get("lat"), data.get("lng"))
            if not pin:
                self.send_json(400, {"error": "That location could not be placed."})
                return
            self.send_json(200, pin)
            return
        if path == "/api/media":
            if not self.same_origin() or not self.require_user():
                if not self.caller():
                    return
                self.send_json(403, {"error": "That request was refused."})
                return
            payload = self.read_multipart()
            if not payload:
                self.send_json(400, {"error": "Send a photo or a video."})
                return
            uploaded = payload["files"].get("file") or next(iter(payload["files"].values()), None)
            if not uploaded:
                self.send_json(400, {"error": "Send a photo or a video."})
                return
            try:
                item = listings.attach_media(
                    payload["fields"].get("id") or payload["fields"].get("reg"),
                    uploaded["filename"],
                    uploaded["content_type"],
                    uploaded["data"],
                    payload["fields"].get("tag") or "",
                    self.caller(),
                )
                self.send_json(200, {"media": item})
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            return
        if path != "/api/access":
            self.send_json(404, {"error": "Not found."})
            return
        if not self.guard_admin():
            return
        data = self.read_json()
        if data is None:
            self.send_json(400, {"error": "Send an email address."})
            return
        email = str(data.get("email") or "").strip().lower()
        if not EMAIL_RE.fullmatch(email):
            self.send_json(400, {"error": "That is not an email address."})
            return
        emails = read_emails()
        if email not in emails:
            if len(emails) >= 200:
                self.send_json(400, {"error": "The list is full."})
                return
            emails.append(email)
            write_emails(emails)
        self.send_json(200, self.payload())

    def do_DELETE(self):
        if self.path.split("?", 1)[0] != "/api/access":
            self.send_json(404, {"error": "Not found."})
            return
        if not self.guard_admin():
            return
        data = self.read_json()
        if data is None:
            self.send_json(400, {"error": "Send the email address to remove."})
            return
        email = str(data.get("email") or "").strip().lower()
        if email == admin_email():
            self.send_json(400, {"error": "The admin address stays on the list."})
            return
        emails = [item for item in read_emails() if item != email]
        write_emails(emails)
        self.send_json(200, self.payload())


def main():
    emails = read_emails()
    if admin_email() not in emails:
        write_emails(emails)
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
