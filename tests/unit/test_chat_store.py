import os
import uuid

import pytest

from omnifile.modules.conversation.infrastructure.postgres_chat_store import PostgresChatStore
from omnifile.modules.shared.schemas import Citation, Role

# Set METADATA_DATABASE_URL to run these; skipped otherwise so a plain
# `pytest` still passes without a database (same pattern as
# test_metadata_storage.py).
pytestmark = pytest.mark.skipif(
    not os.environ.get("METADATA_DATABASE_URL"),
    reason="METADATA_DATABASE_URL is not set; requires a running PostgreSQL instance",
)


@pytest.fixture
def store() -> PostgresChatStore:
    try:
        return PostgresChatStore()
    except Exception as exc:
        pytest.skip(f"PostgreSQL unavailable: {exc}")


@pytest.fixture
def chat_id() -> str:
    return f"test-chat-{uuid.uuid4()}"


@pytest.fixture(autouse=True)
def cleanup(store: PostgresChatStore, chat_id: str):
    store.delete_session(chat_id)
    yield
    store.delete_session(chat_id)


def test_append_exchange_creates_the_session_and_both_messages(store, chat_id):
    store.append_exchange(
        chat_id,
        question="What is X?",
        answer_text="X is a thing [1].",
        citations=[Citation(marker="1", vector_id=1, job_id="job-a", path="/x.pdf")],
        title_hint="What is X?",
    )

    messages = store.get_messages(chat_id)
    assert [m.role for m in messages] == [Role.USER, Role.ASSISTANT]
    assert messages[0].text == "What is X?"
    assert messages[1].text == "X is a thing [1]."
    assert messages[1].citations[0].marker == "1"
    assert messages[1].citations[0].path == "/x.pdf"

    sessions = {s.id: s for s in store.list_sessions()}
    assert sessions[chat_id].title == "What is X?"


def test_title_is_set_once_and_never_overwritten(store, chat_id):
    store.append_exchange(chat_id, "First question", "answer 1", [], title_hint="First question")
    store.append_exchange(chat_id, "Second question", "answer 2", [], title_hint="Second question")

    sessions = {s.id: s for s in store.list_sessions()}
    assert sessions[chat_id].title == "First question"
    assert len(store.get_messages(chat_id)) == 4


def test_get_recent_messages_returns_the_last_n_oldest_first(store, chat_id):
    for i in range(4):
        store.append_exchange(chat_id, f"q{i}", f"a{i}", [], title_hint=f"q{i}")

    recent = store.get_recent_messages(chat_id, limit=3)
    assert len(recent) == 3
    assert [m.text for m in recent] == ["a2", "q3", "a3"]


def test_get_recent_messages_for_unknown_chat_is_empty(store):
    assert store.get_recent_messages("no-such-chat", limit=10) == []


def test_delete_session_removes_messages_too(store, chat_id):
    store.append_exchange(chat_id, "q", "a", [], title_hint="q")
    assert store.delete_session(chat_id) is True
    assert store.get_messages(chat_id) == []
    assert chat_id not in {s.id for s in store.list_sessions()}


def test_delete_session_returns_false_for_unknown_chat(store):
    assert store.delete_session("no-such-chat") is False


def test_pending_action_round_trips_on_the_assistant_message(store, chat_id):
    store.append_exchange(
        chat_id,
        question="organize my downloads",
        answer_text="Proposed 2 folders -- review and apply in the app.",
        citations=[],
        title_hint="organize my downloads",
        pending_action={"kind": "organization_plan", "planId": "abc123", "folder": "D:/Downloads"},
    )

    messages = store.get_messages(chat_id)
    assert messages[0].pending_action is None  # the user turn never carries one
    assert messages[1].pending_action == {
        "kind": "organization_plan", "planId": "abc123", "folder": "D:/Downloads",
    }


def test_pending_action_defaults_to_none_when_not_given(store, chat_id):
    store.append_exchange(chat_id, "q", "a", [], title_hint="q")

    messages = store.get_messages(chat_id)
    assert messages[1].pending_action is None


def test_list_sessions_orders_by_most_recently_updated(store, chat_id):
    other_id = f"{chat_id}-other"
    try:
        store.append_exchange(other_id, "older", "a", [], title_hint="older")
        store.append_exchange(chat_id, "newer", "a", [], title_hint="newer")

        ids = [s.id for s in store.list_sessions()]
        assert ids.index(chat_id) < ids.index(other_id)
    finally:
        store.delete_session(other_id)
