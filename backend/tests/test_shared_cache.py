"""Shared cache: a new server opens with the copy another server saved in Redis, instead of waiting on Google."""
from app.sharedcache import SharedCache
from app.store import TTLCache


class FakeUpstash:
    """Upstash REST API in memory: POST [command, *args] -> {"result": ...}."""

    def __init__(self):
        self.data, self.headers, self.calls = {}, {}, []

    def post(self, url, json=None, timeout=None):
        self.calls.append(json[0])
        cmd, *args = json
        result = None
        if cmd == "SET":
            self.data[args[0]] = args[1]
            result = "OK"
        elif cmd == "GET":
            result = self.data.get(args[0])
        return type("R", (), {"raise_for_status": lambda self: None, "json": lambda self: {"result": result}})()


def shared(fake):
    return SharedCache("https://example.upstash.io", "token", session=fake)


def test_a_new_server_starts_from_the_shared_copy():
    fake = FakeUpstash()
    key = ("grid", "sheet", "NOV CREDIT SALE", False)
    first = TTLCache(shared(fake))
    first.get(key, 60, lambda: [["A", 1], ["B", 2]], versioned=True)
    first.shared.flush()

    calls = []
    second = TTLCache(shared(fake))                      # a server that just started: nothing in memory
    e = second.get(key, 60, lambda: calls.append(1) or [["new"]], versioned=True)
    assert e.value == [["A", 1], ["B", 2]]
    assert calls == []                                   # Google was not read
    assert e.version


def test_same_data_is_not_written_again():
    fake = FakeUpstash()
    c = TTLCache(shared(fake))
    c.get(("part", "s", "t", "A:A"), 0.001, lambda: [[1]], versioned=True)
    c.shared.flush()
    c.get(("part", "s", "t", "A:A"), 0.001, lambda: [[1]], versioned=True)   # expired, re-read, unchanged
    c.shared.flush()
    assert fake.calls.count("SET") == 1


def test_a_forced_refresh_does_not_take_an_older_shared_copy():
    fake = FakeUpstash()
    key = ("grid", "sheet", "tab", False)
    old = TTLCache(shared(fake))
    old.get(key, 60, lambda: [["old"]])
    old.shared.flush()

    c = TTLCache(shared(fake))
    c.clear_live(lambda k: False)                        # the Refresh button
    assert c.get(key, 60, lambda: [["fresh"]]).value == [["fresh"]]


def test_redis_down_falls_back_to_google():
    class Down:
        headers = {}

        def post(self, *a, **k):
            raise ConnectionError("no route")
    c = TTLCache(shared(Down()))
    assert c.get(("grid", "s", "t", False), 60, lambda: [["ok"]]).value == [["ok"]]
