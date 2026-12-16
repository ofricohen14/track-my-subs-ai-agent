
import pytest

from unittest.mock import patch
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from src.agent import Action
from src.graph import build_graph
from src.graph_state import create_initial_state
from src.state import UserApproval, consume_approval
from src import database

#מגדיר פעולה שמתבצעת אוטומטית לפני כל בדיקה בקובץ.
# הגדרת מצב הרצה ללא שימוש במודל חיצוני
@pytest.fixture(autouse=True)
def mock_mode(monkeypatch):
    monkeypatch.setenv("AGENT_MODE", "mock")


# תוצאה תקינה של כלי חישוב ההוצאות
def expenses_result():
    return {
        "status": "ok",
        "data": {
            "monthly_total": 100.0,
            "annual_total": 1200.0
        }
    }


# מסלול הצלחה עם נתונים קיימים
def test_graph_success():

    graph = build_graph()

    state = create_initial_state(
        "user1",
        "success_thread",
        "Show my expenses"
    )

    with patch(
        "src.graph.run_tool",
        return_value=expenses_result()
    ) as tool:

        result = graph.invoke(state)

    assert result["status"] == "DONE"
    assert result["step"] == 1
    assert tool.call_count == 1

    assert "100.00" in result["messages"][-1]["content"]

    assert result["trace"] == [
        "start_node",
        "decide_node",
        "validate_node",
        "execute_node",
        "decide_node",
        "respond_node"
    ]


# מסלול מידע חסר, עצירה וחידוש ההרצה
def test_graph_missing_information():

    graph = build_graph(InMemorySaver())

    config = {
        "configurable": {
            "thread_id": "clarify_thread"
        }
    }

    state = create_initial_state(
        "user1",
        "clarify_thread",
        "Find alternatives"
    )

    tool_result = {
        "status": "ok",
        "data": {
            "subscription_count": 0,
            "subscriptions": []
        }
    }

    with patch(
        "src.graph.run_tool",
        return_value=tool_result
    ) as tool:

        paused = graph.invoke(state, config=config)

        assert "__interrupt__" in paused
        assert paused["step"] == 0
        assert tool.call_count == 0

        assert graph.get_state(config).next == (
            "clarify_node",
        )

        result = graph.invoke(
            Command(resume="Netflix"),
            config=config
        )

    assert result["status"] == "DONE"
    assert result["step"] == 1
    assert tool.call_count == 1

    assert "clarify_node" in result["trace"]

    assert any(
        message["content"] == "Netflix"
        for message in result["messages"]
    )


# מסלול כשל זמני וניסיון חוזר
def test_graph_transient_failure():

    graph = build_graph()

    state = create_initial_state(
        "user1",
        "retry_thread",
        "Show my expenses"
    )

    failure = {
        "status": "error",
        "error": {
            "type": "timeout",
            "message": "Temporary timeout",
            "retryable": True
        }
    }

    with patch(
        "src.graph.run_tool",
        side_effect=[failure, expenses_result()]
    ) as tool:

        result = graph.invoke(state)

    assert result["status"] == "DONE"
    assert result["step"] == 2
    assert result["retry_count"] == 0
    assert tool.call_count == 2

    assert result["trace"].count("execute_node") == 2

    assert result["observations"][0]["result"]["status"] == "error"
    assert result["observations"][1]["result"]["status"] == "ok"


# מסלול מיצוי תקציב הצעדים
def test_graph_budget_exhausted():

    graph = build_graph()

    state = create_initial_state(
        "user1",
        "budget_thread",
        "Show my subscriptions"
    )

    # פעולות שונות למניעת עצירה מוקדמת בגלל לולאה
    actions = [
        Action(
            type="tool",
            tool_name="get_subscriptions",
            arguments={
                "name": "Netflix" if i % 2 == 0 else "Spotify"
            }
        )
        for i in range(8)
    ]

    tool_result = {
        "status": "ok",
        "data": {
            "subscription_count": 0,
            "subscriptions": []
        }
    }

    with patch(
        "src.graph.graph_scripted_decide",
        side_effect=actions
    ):
        with patch(
            "src.graph.run_tool",
            return_value=tool_result
        ) as tool:

            result = graph.invoke(
                state,
                config={"recursion_limit": 100}
            )

    assert result["status"] == "STOPPED_BUDGET"
    assert result["event"] == "BUDGET_EXHAUSTED"
    assert result["step"] == 7
    assert tool.call_count == 7
    assert len(result["observations"]) == 7

    assert result["trace"][-1] == "stop_node"

    assert "Step limit reached" in (
        result["messages"][-1]["content"]
    )


# בדיקת הפרדה בין שתי שיחות
def test_graph_isolation():

    graph = build_graph(InMemorySaver())

    config1 = {
        "configurable": {"thread_id": "thread1"}
    }

    config2 = {
        "configurable": {"thread_id": "thread2"}
    }

    with patch(
        "src.graph.run_tool",
        return_value=expenses_result()
    ):

        first = graph.invoke(
            create_initial_state(
                "user1", "thread1", "Find alternatives"
            ),
            config=config1
        )

        second = graph.invoke(
            create_initial_state(
                "user1", "thread2", "Show my expenses"
            ),
            config=config2
        )

    assert "__interrupt__" in first
    assert second["status"] == "DONE"

    # בדיקה שהשיחה הראשונה עדיין ממתינה
    assert graph.get_state(config1).next == (
        "clarify_node",
    )

    # בדיקת הפרדה בין נתוני השיחות
    state1 = graph.get_state(config1).values
    state2 = graph.get_state(config2).values

    assert state1["step"] == 0
    assert state2["step"] == 1

    assert state1["messages"][0]["content"] == "Find alternatives"
    assert state2["messages"][0]["content"] == "Show my expenses"


# פעולה מדומה להוספת מנוי
def subscription_action():
    return Action(
        type="tool",
        tool_name="manage_subscriptions",
        arguments={
            "action": "add",
            "name": "Netflix",
            "category": "Streaming",
            "monthly_price": 70.0
        }
    )


# בדיקת דחיית פעולת כתיבה
def test_graph_rejection():

    graph = build_graph(InMemorySaver())

    config = {
        "configurable": {"thread_id": "reject_thread"}
    }

    with patch(
        "src.graph.graph_scripted_decide",
        return_value=subscription_action()
    ):
        with patch("src.graph.run_tool") as tool:

            paused = graph.invoke(
                create_initial_state(
                    "user1", "reject_thread", "Add Netflix"
                ),
                config=config
            )

            assert "__interrupt__" in paused
            assert tool.call_count == 0

            result = graph.invoke(
                Command(resume="no"),
                config=config
            )

            assert tool.call_count == 0

    assert result["status"] == "DONE"
    assert result["event"] == "REJECTED"
    assert result["step"] == 0
    assert result["approval"] is None


# בדיקת ביצוע פעולה לאחר אישור
def test_graph_approval():

    graph = build_graph(InMemorySaver())

    config = {
        "configurable": {"thread_id": "approve_thread"}
    }

    with patch(
        "src.graph.graph_scripted_decide",
        return_value=subscription_action()
    ):
        with patch(
            "src.graph.run_tool",
            return_value={
                "status": "ok",
                "data": {"saved": True}
            }
        ) as tool:

            paused = graph.invoke(
                create_initial_state(
                    "user1", "approve_thread", "Add Netflix"
                ),
                config=config
            )

            assert "__interrupt__" in paused
            assert tool.call_count == 0

            result = graph.invoke(
                Command(resume="yes"),
                config=config
            )

            assert tool.call_count == 1

            approval = tool.call_args.kwargs["approval"]

            assert approval.approved is True
            assert approval.user_id == "user1"
            assert approval.thread_id == "approve_thread"
            assert approval.tool_name == "manage_subscriptions"
            assert approval.arguments == subscription_action().arguments

    assert result["status"] == "DONE"
    assert result["step"] == 1
    assert result["approval"] is None


# בדיקת שימוש חוזר באישור משוחזר
def test_graph_approval_replay():

    arguments = {"subscription_id": 1}

    approval = UserApproval(
        user_id="user1",
        thread_id="replay_thread",
        tool_name="delete_subscription",
        arguments=arguments,
        approved=True
    )

    # שמירת עותק לפני מימוש האישור
    snapshot = approval.model_dump(mode="json")

    assert consume_approval(
        approval,
        "user1",
        "replay_thread",
        "delete_subscription",
        arguments
    ) is True

    # שחזור האישור הישן
    restored = UserApproval.model_validate(snapshot)

    assert restored.used is False
    assert restored.approval_id == approval.approval_id

    # ניסיון נוסף חייב להיחסם
    assert consume_approval(
        restored,
        "user1",
        "replay_thread",
        "delete_subscription",
        arguments
    ) is False


# בדיקת עצירה בעקבות לולאה חוזרת
def test_graph_loop():

    action = Action(
        type="tool",
        tool_name="calculate_expenses",
        arguments={"action": "summary"}
    )

    with patch(
        "src.graph.graph_scripted_decide",
        return_value=action
    ):
        with patch(
            "src.graph.run_tool",
            return_value=expenses_result()
        ) as tool:

            result = build_graph().invoke(
                create_initial_state(
                    "user1", "loop_thread", "Show my expenses"
                )
            )

    assert result["status"] == "STOPPED_LOOP"
    assert result["event"] == "LOOP_DETECTED"
    assert result["step"] == 3
    assert tool.call_count == 3
    assert result["trace"][-1] == "stop_node"


# בדיקת טיפול בכשל במודל השפה
def test_graph_model_error(monkeypatch):

    monkeypatch.setenv("AGENT_MODE", "llm")

    message = "The AI service is temporarily unavailable."

    with patch(
        "src.graph.llm_decide",
        return_value=Action(
            type="error",
            content=message
        )
    ):
        with patch("src.graph.run_tool") as tool:

            result = build_graph().invoke(
                create_initial_state(
                    "user1", "error_thread", "Show my expenses"
                )
            )

    assert result["status"] == "FAILED"
    assert result["step"] == 0
    assert tool.call_count == 0
    assert result["messages"][-1]["content"] == message
    assert result["trace"][-1] == "failed_node"


# בדיקת סקירת מועמדים לאחר ייבוא
def test_graph_import_review():

    graph = build_graph(InMemorySaver())

    config = {
        "configurable": {"thread_id": "import_thread"}
    }

    imported = {
        "status": "ok",
        "data": {
            "total_transactions": 10,
            "candidates": [
                {
                    "merchant": "Netflix",
                    "monthly_price": 70.0
                },
                {
                    "merchant": "Spotify",
                    "monthly_price": 22.0
                }
            ]
        }
    }

    saved = {
        "status": "ok",
        "data": {"saved": True}
    }

    with patch(
        "src.graph.run_tool",
        side_effect=[imported, saved]
    ) as tool:

        result = graph.invoke(
            create_initial_state(
                "user1", "import_thread", "Import transactions"
            ),
            config=config
        )

        assert len(result["pending_candidates"]) == 2

        # בחירת מועמד ראשון
        graph.invoke(
            Command(resume="1 | Streaming"),
            config=config
        )

        assert tool.call_count == 1

        # אישור הוספת המועמד הראשון
        result = graph.invoke(
            Command(resume="yes"),
            config=config
        )

        assert len(result["pending_candidates"]) == 1
        assert result["pending_candidates"][0]["merchant"] == "Spotify"

        # בחירת המועמד השני ודחייתו
        graph.invoke(
            Command(resume="1 | Music"),
            config=config
        )

        result = graph.invoke(
            Command(resume="no"),
            config=config
        )

        assert result["pending_candidates"] == []
        assert tool.call_count == 2

        # סיום סקירת המועמדים
        result = graph.invoke(
            Command(resume="done"),
            config=config
        )

    assert result["status"] == "DONE"
    assert result["step"] == 2
    assert result["messages"][-1]["content"] == "Import review completed."


# יצירת בסיס נתונים מבודד לבדיקות
@pytest.fixture
def test_db(tmp_path, monkeypatch):

    db_path = tmp_path / "test_subscriptions.db"

    monkeypatch.setattr(database, "DB_PATH", db_path)

    database.init_db()


# בדיקת הוספת מנוי לאחר אישור
def test_graph_add(test_db):

    graph = build_graph(InMemorySaver())

    config = {
        "configurable": {"thread_id": "add_thread"}
    }

    with patch(
        "src.graph.graph_scripted_decide",
        return_value=subscription_action()
    ):

        paused = graph.invoke(
            create_initial_state(
                "user1", "add_thread", "Add Netflix"
            ),
            config=config
        )

        # לפני אישור לא נשמר מנוי
        assert "__interrupt__" in paused
        assert database.list_subscriptions("user1") == []

        result = graph.invoke(
            Command(resume="yes"),
            config=config
        )

    # בדיקת הנתונים שנשמרו בפועל
    subscriptions = database.list_subscriptions("user1")

    assert result["status"] == "DONE"
    assert result["step"] == 1

    assert len(subscriptions) == 1
    assert subscriptions[0]["name"] == "Netflix"
    assert subscriptions[0]["category"] == "Streaming"
    assert subscriptions[0]["monthly_price"] == 7000

    assert database.list_subscriptions("user2") == []


# בדיקת מחיקה עם דחייה ולאחר מכן אישור
def test_graph_delete(test_db):

    subscription_id = database.add_subscription(
        "user1", "Netflix", "Streaming", 70.0
    )

    graph = build_graph(InMemorySaver())

    action = Action(
        type="tool",
        tool_name="delete_subscription",
        arguments={"subscription_id": subscription_id}
    )

    reject_config = {
        "configurable": {"thread_id": "delete_reject"}
    }

    approve_config = {
        "configurable": {"thread_id": "delete_approve"}
    }

    with patch(
        "src.graph.graph_scripted_decide",
        return_value=action
    ):

        # ניסיון ראשון - המשתמש דוחה את המחיקה
        paused = graph.invoke(
            create_initial_state(
                "user1", "delete_reject", "Delete Netflix"
            ),
            config=reject_config
        )

        assert "__interrupt__" in paused

        rejected = graph.invoke(
            Command(resume="no"),
            config=reject_config
        )

        assert rejected["event"] == "REJECTED"

        # המנוי עדיין קיים
        assert database.get_subscription(
            "user1", subscription_id
        ) is not None

        # ניסיון שני - המשתמש מאשר את המחיקה
        paused = graph.invoke(
            create_initial_state(
                "user1", "delete_approve", "Delete Netflix"
            ),
            config=approve_config
        )

        assert "__interrupt__" in paused

        approved = graph.invoke(
            Command(resume="yes"),
            config=approve_config
        )

    assert approved["status"] == "DONE"
    assert approved["step"] == 1

    # המנוי נמחק בפועל
    assert database.get_subscription(
        "user1", subscription_id
    ) is None



# בדיקת חישוב הוצאות מנתונים אמיתיים
def test_graph_expenses(test_db):

    # המחירים נשמרים באגורות
    database.add_subscription(
        "user1", "Netflix", "Streaming", 7000
    )

    database.add_subscription(
        "user1", "Spotify", "Music", 3000
    )

    # מנוי של משתמש אחר
    database.add_subscription(
        "user2", "Gym", "Fitness", 20000
    )

    result = build_graph().invoke(
        create_initial_state(
            "user1", "expenses_thread", "Show my expenses"
        )
    )

    assert result["status"] == "DONE"
    assert result["step"] == 1

    data = result["observations"][0]["result"]["data"]

    assert data["monthly_total"] == 100.0
    assert data["annual_total"] == 1200.0
