#!/usr/bin/env python3
"""Allowlist editor for Parramato. Trusts only the email nginx sets from oauth2-proxy."""

import json
import os
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import desk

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
        if path in ("/access", "/access/"):
            if self.caller() != admin_email():
                self.send_html(403, "Only the admin can open this page.")
                return
            self.send_html(200, PAGE.read_text())
            return
        self.send_json(404, {"error": "Not found."})

    def do_POST(self):
        path = self.path.split("?", 1)[0]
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
