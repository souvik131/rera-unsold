#!/usr/bin/env python3
"""Bolna web-call mint and desk tools. The API key stays on the server."""

from __future__ import annotations

import hmac
import json
import urllib.error
import urllib.request

import desk
import leads
from agent import run as agent

SESSION_URL = "https://api.bolna.ai/web-call/session"
VOICE_TOOLS = {
    "search_homes",
    "open_home",
    "compare_homes",
    "builder_record",
    "inventory_summary",
    "calculate",
    "search_listings",
    "draft_note",
    "confirm_note",
    "save_lead",
}


def env():
    return desk.read_env()


def api_key():
    return env().get("BOLNA_API_KEY", "")


def agent_id():
    return env().get("BOLNA_AGENT_ID", "")


def qualify_agent_id():
    return env().get("BOLNA_QUALIFY_AGENT_ID", "")


def tool_secret():
    return env().get("BOLNA_TOOL_SECRET", "")


def ready():
    return bool(api_key() and agent_id())


def authorized(header):
    secret = tool_secret()
    if not secret:
        return False
    got = (header or "").strip()
    if got.lower().startswith("bearer "):
        got = got[7:].strip()
    return hmac.compare_digest(got, secret)


def mint_session(user_data=None, mode="desk"):
    chosen = qualify_agent_id() if mode == "qualify" else agent_id()
    if not api_key() or not chosen:
        return 503, {"error": "Voice is not configured."}
    payload = {"agent_id": chosen}
    if isinstance(user_data, dict) and user_data:
        payload["user_data"] = user_data
    req = urllib.request.Request(
        SESSION_URL,
        data=json.dumps(payload).encode(),
        headers={
            "Authorization": f"Bearer {api_key()}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as response:
            body = response.read()
            code = response.status
    except urllib.error.HTTPError as exc:
        body = exc.read()
        code = exc.code
    except Exception:
        return 502, {"error": "The voice desk could not start."}
    try:
        data = json.loads(body.decode() or "{}")
    except (UnicodeDecodeError, json.JSONDecodeError):
        return 502, {"error": "The voice desk could not start."}
    if not isinstance(data, dict):
        return 502, {"error": "The voice desk could not start."}
    return code, data


def clean_args(args):
    cleaned = {}
    for key, value in (args or {}).items():
        if value in (None, ""):
            continue
        cleaned[key] = value
    return cleaned


def hide_listing_phones(result):
    if not isinstance(result, dict):
        return result
    rows = []
    for row in result.get("listings") or []:
        item = dict(row)
        item["contacts"] = []
        item.pop("raw", None)
        rows.append(item)
    cleaned = dict(result)
    cleaned["listings"] = rows
    return cleaned


def confirm_note(args, email):
    proposal = desk.clean_proposal(args)
    if not proposal:
        return {"error": "That note could not be saved."}
    try:
        note = desk.store_note(proposal, email or "voice")
    except ValueError as exc:
        return {"error": str(exc)}
    return {"saved": True, "note": {"id": note.get("id"), "text": note.get("text")}}


def run_tool(name, args, email=""):
    name = str(name or "").strip()
    args = clean_args(args if isinstance(args, dict) else {})
    if name not in VOICE_TOOLS:
        return {"error": "That action is not available."}
    if name == "confirm_note":
        return confirm_note(args, email)
    if name == "save_lead":
        return leads.save_from_voice(args, email)
    if name == "search_homes":
        kind = str(args.pop("property_type", "") or args.get("kind") or "").strip().lower().replace(" ", "_").replace("-", "_")
        if kind not in {"new_flat", "new_flats", "rera", "new"}:
            return {"ask": "What type of property is the customer interested in? A new flat, a resale home, resale commercial, a home for rent, commercial for rent, or land."}
    if name == "search_listings":
        import listings
        if not listings.clean_kind(args.get("kind")):
            return {"ask": "What type of property is the customer interested in? A new flat, a resale home, resale commercial, a home for rent, commercial for rent, or land."}
    if name == "compare_homes" and isinstance(args.get("regs"), str):
        args["regs"] = [part.strip() for part in args["regs"].split(",") if part.strip()]
    try:
        result = agent.call_tool(name, args, desk.load_key())
    except Exception:
        return {"error": "That lookup failed."}
    if (
        name == "search_homes"
        and isinstance(result, dict)
        and not result.get("projects")
        and str(args.get("handover") or "").strip().lower() == "next_3_months"
    ):
        wider = dict(args)
        wider["handover"] = "any"
        try:
            result = agent.call_tool(name, wider, desk.load_key())
        except Exception:
            pass
    if name == "search_listings":
        result = hide_listing_phones(result)
    if name == "draft_note" and isinstance(result, dict) and result.get("proposal"):
        cleaned = desk.clean_proposal(result.get("proposal"))
        if cleaned:
            result = {"proposal": cleaned, "saved": False, "say": "Say this is kept only after the broker confirms."}
    return result if isinstance(result, dict) else {"result": result}
