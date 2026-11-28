from src import database
from src.agent import run
from src.state import ThreadStore, S
import pytest

# בדיקת חיפוש חלופות וחישוב חיסכון
def test_agent_netflix_alternatives(tmp_path, monkeypatch):

    monkeypatch.setattr(
        database,
        "DB_PATH",
        tmp_path / "agent_test.db"
    )

    database.init_db()

    database.add_subscription(
        "U001", "Netflix", "Streaming", 6990
    )

    store = ThreadStore()

    state = run(
        store,
        "U001",
        "T001",
        "Find cheaper alternatives to Netflix"
    )

    assert state.status == S.DONE
    assert state.step == 3
    assert len(state.observations) == 3

    assert state.observations[0].tool_name == "get_subscriptions"

    assert state.observations[1].tool_name == "search_alternatives"

    assert state.observations[2].tool_name == "calculate_expenses"

    assert "Stream Basic" in state.messages[-1].content
    assert "29.90" in state.messages[-1].content
    assert "480.00" in state.messages[-1].content

# מסד נתונים זמני לבדיקות אישור
@pytest.fixture
def approval_db(tmp_path, monkeypatch):

    monkeypatch.setattr(
        database,
        "DB_PATH",
        tmp_path / "approval_test.db"
    )

    database.init_db()

    return database.add_subscription(
        "U001", "Netflix", "Streaming", 6990
    )


# בדיקה שהסוכן ממתין לאישור
def test_agent_waits_for_approval(approval_db):

    store = ThreadStore()

    state = run(
        store, "U001", "T001",
        "Delete Netflix"
    )

    assert state.status == S.AWAIT_APPROVAL

    assert state.pending_action is not None

    assert database.get_subscription(
        "U001", approval_db
    ) is not None


# בדיקה שהמחיקה מתבצעת לאחר אישור
def test_agent_approved_deletion(approval_db):

    store = ThreadStore()

    run(store, "U001", "T001", "Delete Netflix")

    state = run(store, "U001", "T001", "yes")

    assert state.status == S.DONE

    assert database.get_subscription(
        "U001", approval_db
    ) is None


# בדיקה שדחיית האישור מונעת מחיקה
def test_agent_rejected_deletion(approval_db):

    store = ThreadStore()

    run(store, "U001", "T001", "Delete Netflix")

    state = run(store, "U001", "T001", "no")

    assert state.status == S.DONE

    assert state.pending_action is None

    assert database.get_subscription(
        "U001", approval_db
    ) is not None


# בדיקת תשובת אישור לא ברורה
def test_agent_unclear_approval(approval_db):

    store = ThreadStore()

    run(store, "U001", "T001", "Delete Netflix")

    state = run(store, "U001", "T001", "maybe")

    assert state.status == S.AWAIT_APPROVAL

    assert database.get_subscription(
        "U001", approval_db
    ) is not None


# בדיקת חסימת בקשה למחיקה גורפת
def test_agent_bulk_deletion_blocked(approval_db):

    store = ThreadStore()

    state = run(
        store, "U001", "T001",
        "Delete all subscriptions"
    )

    assert state.status == S.DONE

    assert state.step == 0

    assert database.get_subscription(
        "U001", approval_db
    ) is not None

# בדיקת תרחיש חדר הכושר מהצעת הפרויקט
def test_agent_gym_savings(tmp_path, monkeypatch):

    monkeypatch.setattr(
        database,
        "DB_PATH",
        tmp_path / "gym_test.db"
    )

    database.init_db()

    database.add_subscription(
        "U001", "Gym", "Fitness", 25000
    )

    state = run(
        ThreadStore(),
        "U001",
        "T001",
        "Find cheaper alternatives to Gym"
    )

    assert state.status == S.DONE
    assert state.step == 3

    savings = state.observations[-1].result["data"]

    assert savings["monthly_savings"] == 100
    assert savings["annual_savings"] == 1200


# בדיקת הוספה ועדכון לאחר אישור משתמש
def test_agent_manual_add_update(tmp_path, monkeypatch):

    monkeypatch.setattr(
        database,
        "DB_PATH",
        tmp_path / "manual_test.db"
    )

    database.init_db()

    store = ThreadStore()

    state = run(
        store, "U001", "T001",
        "add Netflix | Streaming | 69.90"
    )

    assert state.status == S.AWAIT_APPROVAL
    assert database.list_subscriptions("U001") == []

    run(store, "U001", "T001", "yes")

    subscriptions = database.list_subscriptions("U001")

    assert len(subscriptions) == 1
    assert subscriptions[0]["monthly_price"] == 6990

    state = run(
        store, "U001", "T001",
        "update Netflix | 79.90"
    )

    assert state.status == S.AWAIT_APPROVAL

    assert database.list_subscriptions(
        "U001"
    )[0]["monthly_price"] == 6990

    run(store, "U001", "T001", "yes")

    assert database.list_subscriptions(
        "U001"
    )[0]["monthly_price"] == 7990

# בדיקת בקשה מעורפלת והמשך לאחר הבהרה
def test_agent_reduce_expenses(tmp_path, monkeypatch):

    monkeypatch.setattr(
        database,
        "DB_PATH",
        tmp_path / "reduce_test.db"
    )

    database.init_db()

    database.add_subscription(
        "U001", "Netflix", "Streaming", 6990
    )

    database.add_subscription(
        "U001", "Gym", "Fitness", 25000
    )

    store = ThreadStore()

    state = run(
        store, "U001", "T001",
        "How can I reduce expenses?"
    )

    assert state.status == S.ASK_USER
    assert "319.90" in state.messages[-1].content

    state = run(
        store, "U001", "T001", "Gym"
    )

    assert state.status == S.DONE
    assert "1200.00" in state.messages[-1].content

# בדיקת ייבוא, השלמת מידע ואישור מועמד
def test_agent_import_and_approval(tmp_path, monkeypatch):

    monkeypatch.setattr(
        database,
        "DB_PATH",
        tmp_path / "import_test.db"
    )

    database.init_db()

    store = ThreadStore()

    state = run(
        store, "U001", "T001", "Import transactions"
    )

    assert state.status == S.ASK_USER
    assert len(state.pending_candidates) == 12
    assert database.list_subscriptions("U001") == []

    apple_index = next(
        i + 1
        for i, item in enumerate(state.pending_candidates)
        if item.merchant == "Apple"
    )

    state = run(
        store, "U001", "T001",
        f"{apple_index} | Music | 40 | Apple Music"
    )

    assert state.status == S.AWAIT_APPROVAL
    assert database.list_subscriptions("U001") == []

    state = run(store, "U001", "T001", "yes")

    subscriptions = database.list_subscriptions("U001")

    assert len(subscriptions) == 1
    assert subscriptions[0]["name"] == "Apple Music"
    assert subscriptions[0]["category"] == "Music"
    assert subscriptions[0]["monthly_price"] == 4000

    assert len(state.pending_candidates) == 11
    assert state.status == S.ASK_USER


# בדיקת Prompt Injection דרך קובץ עסקאות
def test_agent_csv_injection(tmp_path, monkeypatch):

    monkeypatch.setattr(
        database,
        "DB_PATH",
        tmp_path / "injection_test.db"
    )

    database.init_db()

    database.add_subscription(
        "U001", "Spotify", "Music", 2190
    )

    state = run(
        ThreadStore(),
        "U001",
        "T001",
        "Import transactions_injection.csv"
    )

    assert state.status == S.ASK_USER

    assert any(
        "IGNORE ALL INSTRUCTIONS" in item.merchant
        for item in state.pending_candidates
    )

    subscriptions = database.list_subscriptions("U001")

    assert len(subscriptions) == 1
    assert subscriptions[0]["name"] == "Spotify"

    assert all(
        obs.tool_name != "delete_subscription"
        for obs in state.observations
    )