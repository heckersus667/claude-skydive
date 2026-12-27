"""The JSON API for the owner's web app."""
from __future__ import annotations

import json
from typing import Awaitable, Callable

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from ..screens import ScreenError
from ..screens.web import web_url
from ..screens.wire import BadAction, action_from
from .core import Busy, Changed, Hub, NeedApproval, Refused, Stopped
from .flight import fly


async def _body(request: Request) -> dict:
    if not request.headers.get("content-type", "").startswith("application/json"):
        raise Refused("Send JSON.")
    data = json.loads(await request.body() or b"{}")
    if not isinstance(data, dict):
        raise Refused("Send a JSON object.")
    return data


def _text(data: dict, name: str, limit: int = 200) -> str:
    value = data.get(name)
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise Refused(f"{name} is missing or too long.")
    return value.strip()


def _screen(data: dict) -> str | None:
    return _text(data, "screen") if data.get("screen") else None


def owner_only(work: Callable[[Request, Hub], Awaitable[dict]], opens: bool = False):
    """opens: this call gives more freedom to Claude, so it must not come from Claude's own tap."""

    async def endpoint(request: Request) -> Response:
        if not request.app.state.owner.known(request):
            return JSONResponse({"error": "Please log in."}, 401)
        if request.method != "GET" and not request.app.state.same_site(request):
            return JSONResponse({"error": "This did not come from this app."}, 403)
        hub: Hub = request.app.state.hub
        try:
            if opens:
                hub.owner_check()
            return JSONResponse(await work(request, hub), headers={"Cache-Control": "no-store"})
        except (Refused, Busy) as error:
            return JSONResponse({"error": str(error)}, 409)
        except Stopped:
            return JSONResponse({"error": "Stopped."}, 409)
        except (ScreenError, BadAction, Changed, NeedApproval) as error:
            return JSONResponse({"error": str(error)}, 400)
        except ValueError:
            return JSONResponse({"error": "That is not valid JSON."}, 400)

    return endpoint


async def login(request: Request) -> Response:
    owner = request.app.state.owner
    if not request.app.state.same_site(request):
        return JSONResponse({"error": "This did not come from this app."}, 403)
    try:
        password = (await _body(request)).get("password")
    except (Refused, ValueError):
        return JSONResponse({"error": "Send JSON."}, 400)
    good = await owner.password_ok(request, password if isinstance(password, str) else "")
    if good is None:
        return JSONResponse({"error": "Too many wrong tries. Wait 5 minutes."}, 429, {"Retry-After": "300"})
    if not good:
        return JSONResponse({"error": "That password is wrong."}, 401)
    response = JSONResponse({"ok": True})
    owner.log_in(request, response)
    return response


async def logout(request: Request) -> Response:
    if not request.app.state.same_site(request):
        return JSONResponse({"error": "This did not come from this app."}, 403)
    response = JSONResponse({"ok": True})
    request.app.state.owner.log_out(request, response)
    return response


async def state(request: Request, hub: Hub) -> dict:
    return hub.state()


async def settings(request: Request, hub: Hub) -> dict:
    mode = _text(await _body(request), "mode")
    if mode != "ask":
        hub.owner_check()  # only the way to more freedom is guarded
    hub.set_mode(mode)
    return {"ok": True, "mode": hub.mode}


async def stop(request: Request, hub: Hub) -> dict:
    hub.stop(_screen(await _body(request)), "you")
    return {"ok": True}


async def resume(request: Request, hub: Hub) -> dict:
    hub.resume(_screen(await _body(request)))
    return {"ok": True}


async def approval(request: Request, hub: Hub) -> dict:
    allow = (await _body(request)).get("allow")
    if not isinstance(allow, bool):
        raise Refused("allow must be true or false.")
    if allow:
        hub.owner_check()
    answered = await hub.resolve(request.path_params["id"], allow)
    return {"ok": True, "state": answered.state, "done": answered.done, "note": answered.note}


async def add_screen(request: Request, hub: Hub) -> dict:
    data = await _body(request)
    if data.get("kind") != "browser":
        raise Refused("Only a cloud browser can be added here. Pair a computer or an iPhone instead.")
    url = web_url(_text(data, "url", 2000)) if data.get("url") else None
    slot = hub.add_browser(_text(data, "name"), url)
    return {"ok": True, "id": slot.id}


async def remove_screen(request: Request, hub: Hub) -> dict:
    await hub.remove(request.path_params["id"])
    return {"ok": True}


async def pair(request: Request, hub: Hub) -> dict:
    data = await _body(request)
    return hub.pair(_text(data, "kind"), str(data.get("name") or ""))


async def own_act(request: Request, hub: Hub) -> dict:
    data = await _body(request)
    slot = hub.slot(_text(data, "screen"))
    await hub.job(slot, hub.perform(slot, action_from(data.get("action")), "you"), alone=False)
    return {"ok": True}


async def own_fly(request: Request, hub: Hub) -> dict:
    data = await _body(request)
    steps = data.get("steps")
    if not isinstance(steps, list) or not steps or len(steps) > 20 or not all(isinstance(s, str) and len(s) <= 500 for s in steps):
        raise Refused("Give 1 to 20 short steps.")
    report = await fly(hub, hub.slot(_text(data, "screen")), steps, "you")
    return {
        "ok": report.status == "done", "status": report.status, "note": report.note, "question": report.question,
        "did": report.did, "steps_left": report.steps_left, "approval_id": report.approval_id or None,
    }


async def connector(request: Request, hub: Hub) -> dict:
    return {"url": hub.config.mcp_url}


async def cut_off(request: Request, hub: Hub) -> dict:
    """Take Claude's access away. Claude has to be connected again with the owner password."""
    request.app.state.provider.forget_all()
    hub.event(None, "you", "Took Claude's access away")
    hub.changed()
    return {"ok": True}


async def unknown(request: Request) -> Response:
    raise HTTPException(404)


routes = [
    Route("/api/login", login, methods=["POST"]),
    Route("/api/logout", logout, methods=["POST"]),
    Route("/api/state", owner_only(state), methods=["GET"]),
    Route("/api/settings", owner_only(settings), methods=["POST"]),
    Route("/api/stop", owner_only(stop), methods=["POST"]),
    Route("/api/resume", owner_only(resume, opens=True), methods=["POST"]),
    Route("/api/approvals/{id}", owner_only(approval), methods=["POST"]),
    Route("/api/screens", owner_only(add_screen, opens=True), methods=["POST"]),
    Route("/api/screens/{id}", owner_only(remove_screen), methods=["DELETE"]),
    Route("/api/pair", owner_only(pair, opens=True), methods=["POST"]),
    Route("/api/act", owner_only(own_act, opens=True), methods=["POST"]),
    Route("/api/fly", owner_only(own_fly, opens=True), methods=["POST"]),
    Route("/api/connector", owner_only(connector), methods=["GET"]),
    Route("/api/claude/disconnect", owner_only(cut_off), methods=["POST"]),
    Route("/api/{rest:path}", unknown),
]
