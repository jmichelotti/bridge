import pytest

from bridge.requests import Request, RequestBook, StaleAnswer, input_hash, request_payload


def test_request_payload_extracts_exact_keys():
    data = {
        "request_id": "r1",
        "kind": "permission",
        "answer_by": "request",
        "tool": {"name": "Bash", "shape": "command", "command": "git status"},
        "outside_sandbox": False,
        "extra_ignored": 123,
    }
    payload = request_payload(data)
    assert set(payload.keys()) == {
        "kind",
        "tool",
        "questions",
        "plan",
        "outside_sandbox",
    }
    assert payload["kind"] == "permission"
    assert payload["tool"] == data["tool"]
    assert payload["questions"] is None
    assert payload["plan"] is None
    assert payload["outside_sandbox"] is False


def test_input_hash_independent_of_key_order():
    p1 = request_payload({"kind": "permission", "tool": {"a": 1, "b": 2}, "outside_sandbox": True})
    p2 = request_payload({"outside_sandbox": True, "tool": {"b": 2, "a": 1}, "kind": "permission"})
    assert input_hash(p1) == input_hash(p2)
    assert len(input_hash(p1)) == 64


def test_take_closes_and_second_take_raises_stale():
    book = RequestBook()
    payload = request_payload({"kind": "permission", "tool": {"name": "Bash"}, "outside_sandbox": False})
    req = book.open("r1", "permission", "request", payload)
    assert isinstance(req, Request)
    assert req.open is True
    assert book.open_requests() == [req]

    taken = book.take("r1", req.input_hash)
    assert taken is req
    assert req.open is False
    assert book.open_requests() == []

    with pytest.raises(StaleAnswer):
        book.take("r1", req.input_hash)


def test_wrong_hash_raises_stale_and_leaves_request_open():  # Review Focus 3
    book = RequestBook()
    payload = request_payload({"kind": "permission", "tool": {"name": "Bash"}, "outside_sandbox": False})
    req = book.open("r1", "permission", "request", payload)

    with pytest.raises(StaleAnswer):
        book.take("r1", "0" * 64)

    assert req.open is True
    assert book.open_requests() == [req]


def test_unknown_id_raises_stale():
    book = RequestBook()
    with pytest.raises(StaleAnswer):
        book.take("missing", "0" * 64)


def test_close_all_returns_open_and_empties_book():
    book = RequestBook()
    p1 = request_payload({"kind": "permission", "tool": {"name": "A"}, "outside_sandbox": False})
    p2 = request_payload({"kind": "question", "questions": [], "outside_sandbox": False})
    r1 = book.open("r1", "permission", "request", p1)
    r2 = book.open("r2", "question", "message", p2)

    closed = book.close_all()
    assert closed == [r1, r2]
    assert r1.open is False
    assert r2.open is False
    assert book.open_requests() == []
    assert book.close_all() == []


def test_a_request_keeps_its_card():
    book = RequestBook()
    req = book.open("r1", "plan", "message", {"kind": "plan"}, card="{}", card_hash="ab")
    assert (req.card, req.card_hash) == ("{}", "ab")
    assert book.open_requests()[0].card == "{}"


def test_a_request_asked_again_is_the_newest():
    book = RequestBook()
    book.open("r1", "permission", "request", {})
    book.open("r2", "permission", "request", {})
    book.close("r1")
    book.open("r1", "permission", "request", {})
    assert [r.request_id for r in book.open_requests()] == ["r2", "r1"]
