"""Minimal WebSocket frames for the voice desk.

Browser audio stays on this process. Gemini Live is reached the same way.
"""

from __future__ import annotations

import base64
import hashlib
import os
import socket
import ssl
import struct


GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def accept_key(key):
    digest = hashlib.sha1((key + GUID).encode()).digest()
    return base64.b64encode(digest).decode()


def handshake_response(key):
    return (
        "HTTP/1.1 101 Switching Protocols\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        f"Sec-WebSocket-Accept: {accept_key(key)}\r\n"
        "\r\n"
    ).encode()


def read_http_headers(sock):
    buf = b""
    while b"\r\n\r\n" not in buf:
        chunk = sock.recv(4096)
        if not chunk:
            raise ConnectionError("The voice connection closed.")
        buf += chunk
        if len(buf) > 65536:
            raise ConnectionError("The voice handshake was too large.")
    head, rest = buf.split(b"\r\n\r\n", 1)
    lines = head.decode("latin1").split("\r\n")
    request = lines[0]
    headers = {}
    for line in lines[1:]:
        if ":" not in line:
            continue
        name, value = line.split(":", 1)
        headers[name.strip().lower()] = value.strip()
    return request, headers, rest


class SocketBuffer:
    def __init__(self, sock, rest=b""):
        self.sock = sock
        self.buf = rest or b""

    def read_exact(self, size):
        while len(self.buf) < size:
            chunk = self.sock.recv(max(4096, size - len(self.buf)))
            if not chunk:
                raise ConnectionError("The voice connection closed.")
            self.buf += chunk
        data, self.buf = self.buf[:size], self.buf[size:]
        return data


def read_frame(reader, expect_mask):
    hdr = reader.read_exact(2)
    opcode = hdr[0] & 0x0F
    masked = bool(hdr[1] & 0x80)
    length = hdr[1] & 0x7F
    if length == 126:
        length = struct.unpack("!H", reader.read_exact(2))[0]
    elif length == 127:
        length = struct.unpack("!Q", reader.read_exact(8))[0]
    if length > 8_000_000:
        raise ConnectionError("A voice frame was too large.")
    mask = reader.read_exact(4) if masked else b""
    payload = reader.read_exact(length)
    if masked:
        payload = bytes(byte ^ mask[i % 4] for i, byte in enumerate(payload))
    elif expect_mask:
        raise ConnectionError("A browser voice frame was not masked.")
    return opcode, payload


def write_frame(sock, opcode, payload, mask):
    payload = payload or b""
    header = bytearray([0x80 | (opcode & 0x0F)])
    length = len(payload)
    mask_bit = 0x80 if mask else 0
    if length < 126:
        header.append(mask_bit | length)
    elif length < 65536:
        header.append(mask_bit | 126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(mask_bit | 127)
        header.extend(struct.pack("!Q", length))
    if mask:
        key = os.urandom(4)
        header.extend(key)
        payload = bytes(byte ^ key[i % 4] for i, byte in enumerate(payload))
    sock.sendall(header + payload)


def send_text(sock, text, mask):
    write_frame(sock, 0x1, text.encode(), mask)


def send_binary(sock, payload, mask):
    write_frame(sock, 0x2, payload, mask)


def send_close(sock, mask):
    try:
        write_frame(sock, 0x8, b"", mask)
    except OSError:
        pass


def connect_tls(host, path, timeout=20):
    raw = socket.create_connection((host, 443), timeout=timeout)
    sock = ssl.create_default_context().wrap_socket(raw, server_hostname=host)
    sock.settimeout(timeout)
    key = base64.b64encode(os.urandom(16)).decode()
    request = (
        f"GET {path} HTTP/1.1\r\n"
        f"Host: {host}\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        f"Sec-WebSocket-Key: {key}\r\n"
        "Sec-WebSocket-Version: 13\r\n"
        "\r\n"
    )
    sock.sendall(request.encode())
    reader_head = b""
    while b"\r\n\r\n" not in reader_head:
        chunk = sock.recv(4096)
        if not chunk:
            raise ConnectionError("Gemini Live closed the handshake.")
        reader_head += chunk
    head, rest = reader_head.split(b"\r\n\r\n", 1)
    status = head.split(b"\r\n", 1)[0]
    if b"101" not in status:
        raise ConnectionError("Gemini Live refused the voice session.")
    sock.settimeout(None)
    return sock, SocketBuffer(sock, rest)
