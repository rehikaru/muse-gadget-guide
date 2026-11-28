# Copied and trimmed from upstream linux/tests/test_send_and_wait.py
# (Copyright (c) Meta Platforms, Inc. and affiliates. Apache License 2.0).
# MODIFIED by the muse-gadget-guide contributors: only the event helpers and
# a LinkSession stand-in are kept.

from __future__ import annotations

import asyncio


def event(name, message_id=None, *, parent=None, session="main", **payload):
    data = {"session_id": session, **payload}
    if message_id is not None:
        data["message_id"] = message_id
    if parent is not None:
        data["parent_message_id"] = parent
    return {"type": "event", "event": name, "payload": data}


def answer(session: str) -> list[dict]:
    return [
        {"type": "event", "event": "message.user",
         "payload": {"session_id": session, "message_id": "u1", "role": "user", "text": "2 + 2 は？"}},
        event("agent.status", activity_code="thinking", session=session),
        event("delta.message_start", "r1", session=session),
        event("delta.text_append", "r1", parent="r1", text="Four", session=session),
        event("delta.text_append", "r1", parent="r1", text=".", session=session),
        event("delta.message_done", "r1", display_text="Four.", session=session),
        event("task.status", status="completed", session=session),
        event("agent.status", activity_code="idle", session=session),
    ]


ANSWER_SIDE = answer("side-2")


class ChatSession:
    registered_at = 1.0

    def __init__(self, session: str = "main") -> None:
        self.events: asyncio.Queue = asyncio.Queue()
        self.log: list = []
        self.session = session
        self.open = 0

    async def subscribe_chat(self, session_id=None, *, opened=None):
        self.log.append(("subscribe", session_id))
        self.open += 1
        opened.set()
        try:
            while True:
                item = await self.events.get()
                if item is None:
                    return
                yield item
        finally:
            self.open -= 1

    async def send_chat(self, message, session_id=None):
        self.log.append(("send", message, session_id, self.open))
        return {"ok": True, "status": 200, "response": {"message_id": "u1", "session_id": self.session}}

    def answer(self, events) -> None:
        for item in events:
            self.events.put_nowait(item)
