import pytest
from src.state import UserApproval, check_approval, consume_approval
from src.state import AgentState, Event, S, E, apply_event
from src.state import ThreadStore
from src.state import NoteStore
from src import database
from src.state import has_step_budget, detect_loop, Observation
from src.state import build_context, context_size, Message

# יצירת אישור לדוגמה עבור הבדיקות
@pytest.fixture
def approval():
    return UserApproval(
        user_id="U001",
        thread_id="T001",
        tool_name="manage_subscriptions",
        arguments={
            "action": "add",
            "name": "Netflix",
            "category": "Streaming",
            "monthly_price": 69.90
        },
        approved=True
    )
#אישור תקין
def test_valid_approval(approval):
    result = check_approval(
        approval,
        "U001",
        "T001",
        "manage_subscriptions",
        approval.arguments.copy()
    )

    assert result is True

#לא התקבל אישור
def test_missing_approval(approval):
    result = check_approval(
        None,
        "U001",
        "T001",
        "manage_subscriptions",
        approval.arguments.copy()
    )

    assert result is False

#המשתמש סירב
def test_rejected_approval(approval):
    approval.approved = False

    result = check_approval(
        approval,
        "U001",
        "T001",
        "manage_subscriptions",
        approval.arguments.copy()
    )

    assert result is False

#משתמש אחר
def test_wrong_user_approval(approval):
    result = check_approval(
        approval,
        "U002",
        "T001",
        "manage_subscriptions",
        approval.arguments.copy()
    )

    assert result is False

#שיחה אחרת
def test_wrong_thread_approval(approval):
    result = check_approval(
        approval,
        "U001",
        "T002",
        "manage_subscriptions",
        approval.arguments.copy()
    )

    assert result is False

#כלי אחר
def test_wrong_tool_approval(approval):
    result = check_approval(
        approval,
        "U001",
        "T001",
        "delete_subscription",
        approval.arguments.copy()
    )

    assert result is False

#שינוי בפרטי הפעולה
def test_changed_arguments_approval(approval):
    arguments = approval.arguments.copy() #כדי ליצור עותק של המילון.
    arguments["monthly_price"] = 99.90

    result = check_approval(
        approval,
        "U001",
        "T001",
        "manage_subscriptions",
        arguments
    )

    assert result is False

#שימוש חוזר באישור
def test_approval_reuse(approval):
    first_result = consume_approval(
        approval,
        "U001",
        "T001",
        "manage_subscriptions",
        approval.arguments.copy()
    )

    second_result = consume_approval(
        approval,
        "U001",
        "T001",
        "manage_subscriptions",
        approval.arguments.copy()
    )

    assert first_result is True
    assert approval.used is True
    assert second_result is False


# בדיקת התחלת שיחה
def test_state_user_message():

    state = AgentState(
        user_id="U001",
        thread_id="T001"
    )

    new_state = apply_event(
        state,
        Event(
            type=E.USER_MESSAGE,
            data={"content": "Find Netflix alternatives"}
        )
    )

    assert new_state.status == S.CLASSIFY
    assert len(new_state.messages) == 1

    # המצב המקורי לא השתנה
    assert state.status == S.START
    assert state.messages == []


# בדיקת מעבר לא חוקי
def test_state_invalid_transition():

    state = AgentState(
        user_id="U001",
        thread_id="T001"
    )

    with pytest.raises(ValueError):

        apply_event(
            state,
            Event(type=E.APPROVED)
        )


# בדיקת שמירת תוצאת כלי
def test_state_tool_result():

    state = AgentState(
        user_id="U001",
        thread_id="T001",
        status=S.EXECUTE
    )

    new_state = apply_event(
        state,
        Event(
            type=E.STEP_OK,
            data={
                "tool_name": "get_subscriptions",
                "arguments": {},
                "result": {
                    "status": "ok",
                    "data": {
                        "subscription_count": 0,
                        "subscriptions": []
                    }
                }
            }
        )
    )

    assert new_state.step == 1
    assert len(new_state.observations) == 1
    assert new_state.status == S.EXECUTE
    assert state.step == 0


# בדיקת מגבלת צעדים
def test_state_step_budget():

    state = AgentState(
        user_id="U001",
        thread_id="T001",
        status=S.EXECUTE,
        step=7
    )

    new_state = apply_event(
        state,
        Event(type=E.BUDGET_EXHAUSTED)
    )

    assert new_state.status == S.STOPPED_BUDGET
    assert new_state.step == 7


# בדיקת יצירת שיחה חדשה
def test_thread_store_new_thread():

    store = ThreadStore()

    state = store.get("U001", "T001")

    assert state.user_id == "U001"
    assert state.thread_id == "T001"
    assert state.status == S.START
    assert state.messages == []


# בדיקת שמירה ושליפה של מצב מעודכן
def test_thread_store_save():

    store = ThreadStore()

    state = store.get("U001", "T001")

    state = apply_event(
        state,
        Event(
            type=E.USER_MESSAGE,
            data={"content": "Find Netflix alternatives"}
        )
    )

    store.save(state)

    saved_state = store.get("U001", "T001")

    assert saved_state.status == S.CLASSIFY
    assert len(saved_state.messages) == 1
    assert saved_state.messages[0].content == "Find Netflix alternatives"

# בדיקת בידוד בין שתי שיחות
def test_thread_store_thread_isolation():

    store = ThreadStore()

    state1 = store.get("U001", "T001")

    state1 = apply_event(
        state1,
        Event(
            type=E.USER_MESSAGE,
            data={"content": "Find Netflix alternatives"}
        )
    )

    store.save(state1)

    state2 = store.get("U001", "T002")

    assert len(state1.messages) == 1
    assert state2.messages == []
    assert state2.status == S.START


# בדיקת בידוד בין שתי שיחות
def test_thread_store_thread_isolation():

    store = ThreadStore()

    state1 = store.get("U001", "T001")

    state1 = apply_event(
        state1,
        Event(
            type=E.USER_MESSAGE,
            data={"content": "Find Netflix alternatives"}
        )
    )

    store.save(state1)

    state2 = store.get("U001", "T002")

    assert len(state1.messages) == 1
    assert state2.messages == []
    assert state2.status == S.START


# בדיקת בידוד בין משתמשים שונים
def test_thread_store_user_isolation():

    store = ThreadStore()

    state1 = store.get("U001", "T001")

    state1 = apply_event(
        state1,
        Event(
            type=E.USER_MESSAGE,
            data={"content": "My subscriptions"}
        )
    )

    store.save(state1)

    state2 = store.get("U002", "T001")

    assert len(state1.messages) == 1
    assert state2.messages == []
    assert state2.user_id == "U002"

# בדיקה ששינוי בעותק אינו משנה את המצב השמור
def test_thread_store_copy():

    store = ThreadStore()

    state = store.get("U001", "T001")

    state.step = 3

    saved_state = store.get("U001", "T001")

    assert saved_state.step == 0

    store.save(state)

    state.step = 5

    saved_state = store.get("U001", "T001")

    assert saved_state.step == 3

# יצירת מסד נתונים זמני לבדיקות הזיכרון
@pytest.fixture
def note_store(tmp_path, monkeypatch):

    monkeypatch.setattr(
        database,
        "DB_PATH",
        tmp_path / "notes_test.db"
    )

    return NoteStore()


# בדיקת שמירה ושליפה
def test_note_store_save(note_store):

    note_store.save(
        "U001", "ads_preference", "no_ads"
    )

    notes = note_store.get("U001")

    assert notes["ads_preference"] == "no_ads"


# בדיקת עדכון העדפה קיימת
def test_note_store_update(note_store):

    note_store.save(
        "U001", "ads_preference", "no_ads"
    )

    note_store.save(
        "U001", "ads_preference", "ads_allowed"
    )

    notes = note_store.get("U001")

    assert len(notes) == 1
    assert notes["ads_preference"] == "ads_allowed"


# בדיקת בידוד בין משתמשים
def test_note_store_user_isolation(note_store):

    note_store.save(
        "U001", "ads_preference", "no_ads"
    )

    note_store.save(
        "U002", "ads_preference", "ads_allowed"
    )

    assert note_store.get("U001") == {
        "ads_preference": "no_ads"
    }

    assert note_store.get("U002") == {
        "ads_preference": "ads_allowed"
    }


# בדיקת שמירת הזיכרון לאחר יצירת מופע חדש
def test_note_store_persistence(note_store):

    note_store.save(
        "U001", "ads_preference", "no_ads"
    )

    new_store = NoteStore()

    assert new_store.get("U001") == {
        "ads_preference": "no_ads"
    }


# בדיקת קלט לא תקין
def test_note_store_invalid_input(note_store):

    with pytest.raises(ValueError):

        note_store.save(
            "U001", "ads_preference", ""
        )

    assert note_store.get("U001") == {}

# בדיקת תקציב צעדים זמין
def test_has_step_budget():

    state = AgentState(
        user_id="U001",
        thread_id="T001",
        step=3
    )

    assert has_step_budget(state) is True


# בדיקה כאשר תקציב הצעדים נגמר
def test_no_step_budget():

    state = AgentState(
        user_id="U001",
        thread_id="T001",
        step=7
    )

    assert has_step_budget(state) is False


# בדיקת זיהוי לולאה
def test_detect_loop():

    state = AgentState(
        user_id="U001",
        thread_id="T001",
        step=3
    )

    for i in range(3):

        state.observations.append(
            Observation(
                step=i + 1,
                tool_name="get_subscriptions",
                arguments={"name": "Netflix"},
                result={"status": "ok"}
            )
        )

    assert detect_loop(
        state,
        "get_subscriptions",
        {"name": "Netflix"}
    ) is True


# בדיקה שפרמטרים שונים אינם נחשבים ללולאה
def test_detect_loop_different_arguments():

    state = AgentState(
        user_id="U001",
        thread_id="T001",
        step=3
    )

    for i in range(3):

        state.observations.append(
            Observation(
                step=i + 1,
                tool_name="get_subscriptions",
                arguments={"name": "Netflix"},
                result={"status": "ok"}
            )
        )

    assert detect_loop(
        state,
        "get_subscriptions",
        {"name": "Spotify"}
    ) is False


# בדיקה שהרצה קודמת אינה גורמת לזיהוי לולאה
def test_detect_loop_previous_run():

    state = AgentState(
        user_id="U001",
        thread_id="T001",
        step=0
    )

    for i in range(3):

        state.observations.append(
            Observation(
                step=i + 1,
                tool_name="get_subscriptions",
                arguments={"name": "Netflix"},
                result={"status": "ok"}
            )
        )

    assert detect_loop(
        state,
        "get_subscriptions",
        {"name": "Netflix"}
    ) is False

# השוואה בין הקשר מלא להקשר מצומצם
def test_context_comparison():

    state = AgentState(
        user_id="U001",
        thread_id="T001",
        messages=[
            Message(role="user", content=f"Message {i}")
            for i in range(10)
        ]
    )

    notes = {
        "preference": "No ads"
    }

    full = build_context(state, notes, mode="full")

    compact = build_context(
        state,
        notes,
        mode="compact",
        last_n=4
    )

    full_size = context_size(full)
    compact_size = context_size(compact)

    assert full_size["message_count"] == 10
    assert compact_size["message_count"] == 4

    assert (
        compact_size["character_count"]
        < full_size["character_count"]
    )

    assert compact["user_notes"] == notes

    assert compact["messages"][-1] == full["messages"][-1]