"""A scripted fake Anthropic client for agent tests, no network.

Use the `fake_model` fixture (conftest.py). It patches `shelby.agent.anthropic.Anthropic` with
`FakeClient` and returns the class. Append scripted replies to `fake_model.script`; each
`messages.create` call pops the next one (an Exception in the script is raised instead):

    fake_model.script += [reply("tool_use", tool_use("calculate", {"expression": "1+1"})),
                          reply("end_turn", text("done"))]

`fake_model.last.calls` holds the kwargs of every call the most recent client received.
`fake_model.chunks` feeds `messages.stream`.
"""

from contextlib import contextmanager
from types import SimpleNamespace


def _usage():
    return SimpleNamespace(
        input_tokens=1, output_tokens=1, cache_read_input_tokens=0, cache_creation_input_tokens=0
    )


def reply(stop_reason, *blocks):
    return SimpleNamespace(stop_reason=stop_reason, content=list(blocks), usage=_usage())


def text(t):
    return SimpleNamespace(type="text", text=t)


def tool_use(name, args, id="t1"):
    return SimpleNamespace(type="tool_use", name=name, input=args, id=id)


class FakeClient:
    """Stands in for anthropic.Anthropic. `script` feeds messages.create; `chunks` feeds stream."""

    script: list = []
    chunks: list = []

    last = None  # the most recent instance, so tests can see what the agent sent

    def __init__(self):
        FakeClient.last = self
        self.calls = []
        self.messages = SimpleNamespace(create=self._create, stream=self._stream)

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    @contextmanager
    def _stream(self, **kwargs):
        self.calls.append(kwargs)
        chunks = self.chunks
        if isinstance(chunks, Exception):
            raise chunks
        yield SimpleNamespace(text_stream=iter(chunks), get_final_message=lambda: SimpleNamespace(usage=_usage()))
