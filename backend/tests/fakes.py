"""Claude client giả lập cho kiểm thử: phát lại các lượt phản hồi đã kịch bản sẵn,
ghi lại mọi request để kiểm tra (không gọi API thật, không tốn chi phí)."""

from __future__ import annotations

import copy
from types import SimpleNamespace

from anthropic.types.beta import BetaMessage


def message(content: list[dict], stop_reason: str = "end_turn", input_tokens: int = 1000) -> BetaMessage:
    return BetaMessage.model_validate(
        {
            "id": "msg_test",
            "type": "message",
            "role": "assistant",
            "model": "claude-opus-5-5",
            "content": content,
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "usage": {"input_tokens": input_tokens, "output_tokens": 50,
                      "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0},
        }
    )


def events_for(msg: BetaMessage) -> list:
    """Sinh chuỗi sự kiện stream (dạng đơn giản hoá của SDK) tương ứng với message."""
    evs = []
    for block in msg.content:
        evs.append(SimpleNamespace(type="content_block_start", content_block=block))
        if block.type == "text":
            for c in block.citations or []:
                evs.append(SimpleNamespace(type="citation", citation=c))
            for i in range(0, len(block.text), 20):
                evs.append(SimpleNamespace(type="text", text=block.text[i : i + 20]))
        evs.append(SimpleNamespace(type="content_block_stop", content_block=block))
    return evs


class _Stream:
    def __init__(self, msg: BetaMessage):
        self._msg = msg

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def __aiter__(self):
        async def gen():
            for e in events_for(self._msg):
                yield e

        return gen()

    async def get_final_message(self):
        return self._msg


class FakeClient:
    def __init__(self, script: list[BetaMessage]):
        self.script = list(script)
        self.requests: list[dict] = []
        self.created: list[dict] = []
        self.create_replies: list[str] = []  # nội dung trả về lần lượt cho messages.create (vd JSON)
        outer = self

        class _Messages:
            def stream(self, **kwargs):
                outer.requests.append(copy.deepcopy(kwargs))
                if not outer.script:
                    raise AssertionError("Hết kịch bản phản hồi")
                return _Stream(outer.script.pop(0))

            async def create(self, **kwargs):
                outer.created.append(kwargs)
                text = outer.create_replies.pop(0) if outer.create_replies else "- Tóm tắt: người dùng hỏi về sốt."
                return message([{"type": "text", "text": text}])

        self.messages = _Messages()
        self.beta = SimpleNamespace(messages=_Messages())
