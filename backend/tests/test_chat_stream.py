"""Streaming chat: the analyst passes Gemini's words on as they arrive, and /api/chat/stream sends them line by line."""
import json

from fastapi.testclient import TestClient

from app.assistant.analyst import GeminiAnalyst
from app.main import app


class FakeResponse:
    status_code = 200

    def __init__(self, chunks):
        self.chunks = chunks

    def iter_lines(self, decode_unicode=True):
        for parts in self.chunks:
            yield "data: " + json.dumps({"candidates": [{"content": {"role": "model", "parts": parts}}]})
            yield ""

    def close(self):
        pass


class FakeSession:
    """Answers each Gemini call with the next scripted list of chunks."""

    def __init__(self, *rounds):
        self.rounds = list(rounds)
        self.urls = []

    def post(self, url, **kw):
        self.urls.append(url)
        return FakeResponse(self.rounds.pop(0))


def test_analyst_streams_words_and_status():
    session = FakeSession(
        [[{"functionCall": {"name": "calculate", "args": {"expression": "40 + 2"}}}]],
        [[{"text": "The total "}], [{"text": "is 42."}]],
    )
    events = []
    text = GeminiAnalyst("key", session=session).answer("what is 40 + 2", "FACTS: none", [],
                                                        emit=lambda k, t: events.append((k, t)))
    assert text == "The total is 42."
    assert ("status", "Calculating…") in events
    assert [t for k, t in events if k == "delta"] == ["The total ", "is 42."]
    assert all("streamGenerateContent" in u for u in session.urls)


def test_analyst_resets_when_a_figure_is_not_in_the_data():
    session = FakeSession([[{"text": "It is 999."}]], [[{"text": "It is 42."}]])
    events = []
    text = GeminiAnalyst("key", session=session).answer("how much", "FACTS: the total is 42", [],
                                                        emit=lambda k, t: events.append((k, t)))
    assert text == "It is 42."
    kinds = [k for k, _ in events]
    assert kinds.index("reset") > kinds.index("delta")          # shown, then dropped, then the checked answer
    assert events[-1] == ("delta", "It is 42.")


def test_stream_endpoint_ends_with_the_full_reply():
    c = TestClient(app)
    r = c.post("/api/chat/stream", json={"message": "open orders"})
    assert r.status_code == 200
    lines = [json.loads(x) for x in r.text.splitlines() if x.strip()]
    assert lines[-1]["t"] == "done"
    assert lines[-1]["reply"]["answer"] == c.post("/api/chat", json={"message": "open orders"}).json()["answer"]
