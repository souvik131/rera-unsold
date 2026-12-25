#!/usr/bin/env python3
"""Spoken Ask for the Parramato desk.

The browser is one audio transport. A later outbound qualification call
uses the same Gemini Live session, with the phone line as the transport.
"""

from __future__ import annotations

import base64
import json
import os
import select
import socket
import sys
import threading
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))

import desk
import listings
import wsock
from agent import run as agent

HOST = "127.0.0.1"
PORT = int(os.environ.get("PARRAMATO_VOICE_PORT", "4182"))
ORIGIN = "https://parramato.com"
MODEL = os.environ.get("PARRAMATO_VOICE_MODEL", "gemini-live-1")
GEMINI_HOST = "generativelanguage.googleapis.com"
ROOT = Path(__file__).parent
PROMPTS = {
    "desk": ROOT / "agent" / "voice.md",
    "qualify": ROOT / "agent" / "qualify.md",
}
LOCAL_WORDS = [
    "Guwahati", "Beltola", "Six Mile", "Uzan Bazar", "Hengrabari", "Rehabari",
    "Bhetapara", "Silpukhuri", "Zoo Road", "GS Road", "Dispur", "Khanapara",
    "Paltan Bazaar", "Fancy Bazaar", "RERA", "BHK", "lakh", "crore",
]


def prompt_for(mode):
    path = PROMPTS.get(mode) or PROMPTS["desk"]
    try:
        return path.read_text().strip()
    except OSError:
        return "You are the Parramato voice assistant. Speak briefly."


def live_tools():
    declarations = []
    for tool in agent.TOOLS[0]["functionDeclarations"]:
        item = dict(tool)
        item["behavior"] = "BLOCKING"
        declarations.append(item)
    return [{"functionDeclarations": declarations}]


def strip_listing_phones(result):
    if not isinstance(result, dict):
        return result
    rows = []
    for row in result.get("listings") or []:
        item = dict(row)
        item["contacts"] = []
        rows.append(item)
    cleaned = dict(result)
    cleaned["listings"] = rows
    return cleaned


def picks_from_homes(result):
    picks = []
    for row in (result or {}).get("projects") or []:
        if not row.get("reg"):
            continue
        picks.append({
            "reg": row.get("reg"),
            "reason": " · ".join(part for part in [row.get("name"), row.get("area")] if part),
            "group": row.get("group") or "unpriced",
        })
        if len(picks) >= 6:
            break
    return picks


def picks_from_listings(result):
    picks = []
    for row in (result or {}).get("listings") or []:
        title = row.get("title") or "Listing"
        place = row.get("place") or ""
        picks.append({
            "reg": "",
            "listing": row.get("id") or "",
            "title": title,
            "reason": " · ".join(part for part in [title, place] if part),
            "group": "priced" if row.get("price") not in (None, "") else "unpriced",
        })
        if len(picks) >= 6:
            break
    return picks


class GeminiLive:
    def __init__(self, key):
        path = (
            "/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent?key="
            + quote(key, safe="")
        )
        self.sock, self.reader = wsock.connect_tls(GEMINI_HOST, path)
        self.lock = threading.Lock()

    def send(self, payload):
        with self.lock:
            wsock.send_text(self.sock, json.dumps(payload), mask=True)

    def setup(self, mode):
        self.send({
            "setup": {
                "model": f"models/{MODEL}",
                "generationConfig": {
                    "responseModalities": ["AUDIO"],
                    "thinkingConfig": {"thinkingLevel": "MINIMAL"},
                    "speechConfig": {
                        "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": "Kore"}},
                    },
                },
                "systemInstruction": {"parts": [{"text": prompt_for(mode)}]},
                "tools": live_tools(),
                "inputAudioTranscription": {"customVocabulary": LOCAL_WORDS},
                "outputAudioTranscription": {},
            }
        })

    def audio(self, pcm, rate):
        self.send({
            "realtimeInput": {
                "audio": {
                    "data": base64.b64encode(pcm).decode(),
                    "mimeType": f"audio/pcm;rate={int(rate)}",
                }
            }
        })

    def text(self, text):
        self.send({"realtimeInput": {"text": text}})

    def tool_response(self, responses):
        self.send({"toolResponse": {"functionResponses": responses}})

    def close(self):
        wsock.send_close(self.sock, mask=True)
        try:
            self.sock.close()
        except OSError:
            pass


def parse_message(payload):
    if isinstance(payload, bytes):
        try:
            payload = payload.decode()
        except UnicodeDecodeError:
            return {}
    try:
        data = json.loads(payload)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def handle_gemini(session, message):
    if message.get("setupComplete") is not None:
        session.event({"type": "ready"})
        return
    if message.get("toolCall"):
        session.run_tools(message.get("toolCall") or {})
        return
    if message.get("toolCallCancellation"):
        return
    content = message.get("serverContent") or {}
    if content.get("interrupted"):
        session.event({"type": "interrupted"})
    user = ((content.get("inputTranscription") or {}).get("text") or "").strip()
    if user:
        session.event({"type": "user", "text": user})
    spoken = ((content.get("outputTranscription") or {}).get("text") or "").strip()
    if spoken:
        session.event({"type": "assistant", "text": spoken})
    turn = content.get("modelTurn") or {}
    for part in turn.get("parts") or []:
        inline = part.get("inlineData") or part.get("inline_data") or {}
        data = inline.get("data")
        if data:
            session.audio_out(base64.b64decode(data))
        text = (part.get("text") or "").strip()
        if text:
            session.event({"type": "assistant", "text": text})
    if content.get("turnComplete"):
        session.event({"type": "turn_complete"})
    if message.get("goAway"):
        session.event({"type": "error", "text": "The voice session ended. Start talking again."})
        session.close()


class BrowserTransport:
    def __init__(self, sock, reader):
        self.sock = sock
        self.reader = reader
        self.lock = threading.Lock()

    def event(self, payload):
        with self.lock:
            wsock.send_text(self.sock, json.dumps(payload, ensure_ascii=False), mask=False)

    def audio_out(self, pcm):
        with self.lock:
            wsock.send_binary(self.sock, pcm, mask=False)

    def close(self):
        wsock.send_close(self.sock, mask=False)
        try:
            self.sock.close()
        except OSError:
            pass


class VoiceSession:
    def __init__(self, transport, email, mode="desk", rate=16000):
        self.transport = transport
        self.email = email
        self.mode = mode if mode in PROMPTS else "desk"
        self.rate = 8000 if int(rate) == 8000 else 16000
        self.live = None
        self.open = True

    def event(self, payload):
        if self.open:
            self.transport.event(payload)

    def audio_out(self, pcm):
        if self.open:
            self.transport.audio_out(pcm)

    def start(self):
        key = desk.load_key()
        if not key:
            self.event({"type": "error", "text": "The assistant is not available right now."})
            self.close()
            return
        self.live = GeminiLive(key)
        self.live.setup(self.mode)
        self.event({"type": "status", "text": "Connecting the voice desk."})

    def hear(self, pcm):
        if self.live and pcm:
            self.live.audio(pcm, self.rate)

    def typed(self, text):
        text = " ".join(str(text or "").split())
        if self.live and text:
            self.event({"type": "user", "text": text})
            self.live.text(
                "Reply in the same language as this broker message. "
                "If the message is English, reply in English.\n\n"
                + text
            )

    def run_tools(self, tool_call):
        key = desk.load_key()
        responses = []
        picks = []
        for call in tool_call.get("functionCalls") or []:
            name = call.get("name") or ""
            args = call.get("args") or {}
            self.event({"type": "status", "text": agent.tool_status(name, args, {}) or "Looking that up."})
            try:
                result = agent.call_tool(name, args, key)
            except Exception:
                result = {"error": "That lookup failed."}
            if (
                name == "search_homes"
                and isinstance(result, dict)
                and not result.get("projects")
                and str(args.get("handover") or "").strip().lower() == "next_3_months"
            ):
                wider = dict(args)
                wider["handover"] = "any"
                try:
                    result = agent.call_tool(name, wider, key)
                except Exception:
                    pass
            if self.mode == "qualify" and name == "search_listings":
                result = strip_listing_phones(result)
            spoken = agent.tool_status(name, args, result if isinstance(result, dict) else {})
            if spoken:
                self.event({"type": "status", "text": spoken})
            if name == "search_homes":
                picks.extend(picks_from_homes(result if isinstance(result, dict) else {}))
            if name == "search_listings":
                picks.extend(picks_from_listings(result if isinstance(result, dict) else {}))
            if name == "draft_note" and isinstance(result, dict) and result.get("proposal"):
                cleaned = desk.clean_proposal(result.get("proposal"))
                if cleaned:
                    self.event({"type": "proposal", "proposal": cleaned})
            responses.append({
                "id": call.get("id"),
                "name": name,
                "response": {"result": result},
            })
        if picks:
            self.event({"type": "picks", "picks": picks[:6]})
        if self.live and responses:
            self.live.tool_response(responses)

    def close(self):
        self.open = False
        if self.live:
            self.live.close()
            self.live = None
        self.transport.close()


def read_http(sock):
    request, headers, rest = wsock.read_http_headers(sock)
    return request, headers, rest


def refuse(sock, code, text):
    body = text.encode()
    sock.sendall(
        (
            f"HTTP/1.1 {code}\r\n"
            "Content-Type: text/plain; charset=utf-8\r\n"
            f"Content-Length: {len(body)}\r\n"
            "Connection: close\r\n\r\n"
        ).encode()
        + body
    )
    sock.close()


def serve_client(sock):
    session = None
    try:
        request, headers, rest = read_http(sock)
        if "GET /api/voice" not in request and "GET /voice" not in request:
            refuse(sock, "404 Not Found", "Not found.")
            return
        if (headers.get("upgrade") or "").lower() != "websocket" or not headers.get("sec-websocket-key"):
            refuse(sock, "400 Bad Request", "Voice needs a live connection.")
            return
        origin = headers.get("origin") or ""
        if origin and origin != ORIGIN:
            refuse(sock, "403 Forbidden", "That request was refused.")
            return
        email = (headers.get("x-parramato-email") or "").strip().lower()
        if not email:
            refuse(sock, "401 Unauthorized", "Sign in required.")
            return
        sock.sendall(wsock.handshake_response(headers["sec-websocket-key"]))
        reader = wsock.SocketBuffer(sock, rest)
        transport = BrowserTransport(sock, reader)
        session = VoiceSession(transport, email)
        started = False
        gemini_sock = None
        while session.open:
            watching = [sock]
            if gemini_sock:
                watching.append(gemini_sock)
            ready, _, _ = select.select(watching, [], [], 20)
            if sock in ready or reader.buf:
                opcode, payload = wsock.read_frame(reader, expect_mask=True)
                if opcode == 0x8:
                    break
                if opcode == 0x9:
                    wsock.write_frame(sock, 0xA, payload, mask=False)
                    continue
                if opcode == 0x2:
                    if started:
                        session.hear(payload)
                    continue
                if opcode == 0x1:
                    data = parse_message(payload)
                    kind = data.get("type")
                    if kind == "start" and not started:
                        session.mode = data.get("mode") if data.get("mode") in PROMPTS else "desk"
                        session.rate = 8000 if int(data.get("rate") or 16000) == 8000 else 16000
                        session.start()
                        started = True
                        gemini_sock = session.live.sock if session.live else None
                    elif kind == "text":
                        session.typed(data.get("text"))
                    elif kind == "stop":
                        break
            if gemini_sock and (gemini_sock in ready or (session.live and session.live.reader.buf)):
                opcode, payload = wsock.read_frame(session.live.reader, expect_mask=False)
                if opcode == 0x8:
                    session.event({"type": "error", "text": "The voice session ended. Start talking again."})
                    break
                if opcode == 0x9:
                    wsock.write_frame(gemini_sock, 0xA, payload, mask=True)
                    continue
                if opcode in (0x1, 0x2):
                    handle_gemini(session, parse_message(payload))
                    gemini_sock = session.live.sock if session.live else None
    except Exception as exc:
        print(f"voice failed {type(exc).__name__}: {str(exc)[:200]}", flush=True)
        if session:
            try:
                session.event({"type": "error", "text": "The voice desk could not continue. Please try again."})
            except Exception:
                pass
    finally:
        if session:
            session.close()
        else:
            try:
                sock.close()
            except OSError:
                pass


def main():
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind((HOST, PORT))
    server.listen(16)
    print(f"voice desk on {HOST}:{PORT}", flush=True)
    while True:
        client, _ = server.accept()
        thread = threading.Thread(target=serve_client, args=(client,), daemon=True)
        thread.start()


if __name__ == "__main__":
    main()
