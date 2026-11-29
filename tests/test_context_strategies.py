from src.state import AgentState, Message, build_context
from src.context_experiment import mock_context_answer


def test_four_context_strategies():
    state = AgentState(
        user_id="U1", thread_id="T1",
        messages=[
            Message(role="user", content="Netflix costs 69.90 NIS"),
            Message(role="user", content="I prefer streaming without ads."),
            Message(role="user", content="What are my price and preference?")
        ],
        summary="Netflix costs 69.90 NIS. User prefers streaming without ads."
    )
    notes = {"streaming_preference": "No ads"}
    expected = {"netflix_price": "69.90 NIS", "streaming_preference": "No ads"}

    full = build_context(state, notes, mode="full", last_n=1)
    recent = build_context(state, notes, mode="last_n", last_n=1)
    memory = build_context(state, notes, mode="notes", last_n=1)
    summary = build_context(state, notes, mode="summary", last_n=1)

    assert len(full["messages"]) == 3
    assert full["user_notes"] == {} and full["summary"] == ""
    assert recent["user_notes"] == {} and recent["summary"] == ""
    assert memory["user_notes"] == notes and memory["summary"] == ""
    assert summary["user_notes"] == {} and summary["summary"] == state.summary
    assert mock_context_answer(full) == expected
    assert mock_context_answer(recent) == {"netflix_price": "Unknown", "streaming_preference": "Unknown"}
    assert mock_context_answer(memory) == {"netflix_price": "Unknown", "streaming_preference": "No ads"}
    assert mock_context_answer(summary) == expected
    # ברירת המחדל ממשיכה לכלול היסטוריה וזיכרון
    default = build_context(state, notes)
    assert default["user_notes"] == notes and default["summary"] == state.summary
