"""room_strip_body — publish what the agent is doing to the room strip.

The strip under the monitor has a "body" channel: while the Hermes window fills a
monitor, `engine/hermes_body.py` streams its own frames to the director and the
ambient mode is suspended. This plugin is the other half — it writes the state
file that script reads, at turn boundaries only:

    pre_llm_call    working   a turn just started
    post_tool_call  working   (refresh: long tool runs must not look idle)
    on_session_end  waiting   turn finished; or error / failed / interrupted

Anything else leaves the file alone, so a stale file ages into `idle` after
5 minutes and the strip just breathes.

Fail-open by contract: every callback swallows its exceptions. A broken state
file means the strip breathes instead of working — never a broken turn.
"""
import json
import logging
import os
import time

logger = logging.getLogger(__name__)

PLUGIN = "room_strip_body"

_LAST = {"state": None, "t": 0.0}


def _state_path():
    home = os.environ.get("HERMES_HOME") or os.path.join(
        os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "hermes")
    d = os.path.join(home, "plugin-data", PLUGIN)
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "state.json")


def _publish(state, **extra):
    """Write the state file. Cheap, atomic-ish, and rate limited to 1/s."""
    now = time.time()
    if state == _LAST["state"] and (now - _LAST["t"]) < 1.0:
        return
    try:
        payload = {"state": state, "ts": now, "plugin": PLUGIN}
        payload.update({k: v for k, v in extra.items() if v is not None})
        path = _state_path()
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f)
        os.replace(tmp, path)
        _LAST.update(state=state, t=now)
    except Exception:                                    # noqa: BLE001 - fail open
        logger.debug("room_strip_body: write failed", exc_info=True)


def _on_pre_llm_call(**kw):
    try:
        _publish("working", source="pre_llm_call", session=kw.get("session_id"))
    except Exception:                                    # noqa: BLE001
        pass


def _on_post_tool_call(**kw):
    try:
        _publish("working", source="post_tool_call", tool=kw.get("tool_name"),
                 session=kw.get("session_id"))
    except Exception:                                    # noqa: BLE001
        pass


def _on_session_end(**kw):
    try:
        if kw.get("failed") or kw.get("interrupted"):
            state = "error"
        elif kw.get("completed", True):
            state = "waiting"
        else:
            state = "idle"
        _publish(state, source="on_session_end",
                 reason=kw.get("turn_exit_reason"), session=kw.get("session_id"))
    except Exception:                                    # noqa: BLE001
        pass


def register(ctx):
    ctx.register_hook("pre_llm_call", _on_pre_llm_call)
    ctx.register_hook("post_tool_call", _on_post_tool_call)
    ctx.register_hook("on_session_end", _on_session_end)
    logger.info("room_strip_body plugin registered (state -> %s)", _state_path())
