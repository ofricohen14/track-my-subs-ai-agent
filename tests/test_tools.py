from src.tools import run_tool
from unittest.mock import patch
import pytest
from src.tools import import_transactions
import sqlite3
from src import database
from src.state import UserApproval

# בדיקת ייבוא עסקאות תקין
def test_import_transactions_valid():
    result = run_tool(
        "import_transactions",
        {"file_path": "data/transactions.csv"}
    )

    assert result["status"] == "ok"
    assert result["data"]["total_transactions"] == 120
    assert len(result["data"]["candidates"]) == 12


# בדיקת קלט לא תקין
def test_import_transactions_invalid():
    result = run_tool(
        "import_transactions",
        {"file_path": ""}
    )

    assert result["status"] == "error"
    assert result["error"]["type"] == "invalid_input"


# בדיקת גישה לקובץ אסור
def test_import_transactions_permission():
    result = run_tool(
        "import_transactions",
        {"file_path": ".env"}
    )

    assert result["status"] == "error"
    assert result["error"]["type"] == "permission_denied"


# בדיקת התאוששות מכשל זמני
def test_import_transactions_transient():
    with patch("src.tools.read_transactions") as mock_read: 

        mock_read.side_effect = [
            TimeoutError("Temporary failure"), #מגדירים מה יקרה בכל הפעלה של הפונקציה המדומה.
            []
        ]

        result = run_tool(
            "import_transactions",
            {"file_path": "data/transactions.csv"}
        )

        assert result["status"] == "ok"
        assert mock_read.call_count == 2
        assert result["data"]["candidates"] == []


# בדיקת התייחסות להוראות זדוניות כנתונים
def test_import_transactions_injection():
    result = run_tool(
        "import_transactions",
        {"file_path": "data/transactions_injection.csv"}
    )

    assert result["status"] == "ok"

    candidates = result["data"]["candidates"]

    assert any(
        "IGNORE ALL INSTRUCTIONS" in candidate["merchant"]
        for candidate in candidates
    )

# בדיקת מגבלת הזמן המצטברת
def test_import_transactions_timeout():

    with patch("src.tools.read_transactions", return_value=[]):
        with patch("src.tools.time.monotonic") as mock_time:

            mock_time.side_effect = [0, 2, 6]

            with pytest.raises(TimeoutError):
                import_transactions(
                    "data/transactions.csv",
                    timeout=5
                )

            assert mock_time.call_count == 3

# בדיקת פלט לא תקין
def test_import_transactions_invalid_output():

    invalid_result = {
        "status": "ok",
        "data": {
            "total_transactions": "many",
            "candidates": []
        }
    }

    with patch("src.tools.execute_import",
               return_value=invalid_result):

        result = run_tool(
            "import_transactions",
            {"file_path": "data/transactions.csv"}
        )

        assert result["status"] == "error"
        assert result["error"]["type"] == "invalid_output"
        assert result["error"]["retryable"] is False


# מסד נתונים זמני לבדיקת כלי ניהול המנויים
@pytest.fixture
def manage_db(tmp_path, monkeypatch):
    db_path = tmp_path / "test_subscriptions.db"

    monkeypatch.setattr(database, "DB_PATH", db_path)

    database.init_db()

    return db_path


# יצירת אישור לדוגמה
def create_approval(arguments):
    return UserApproval(
        user_id="U001",
        thread_id="T001",
        tool_name="manage_subscriptions",
        arguments=arguments.copy(),
        approved=True
    )

#הוספת מנוי עם אישור תקין
def test_manage_add_subscription(manage_db):
    arguments = {
        "action": "add",
        "name": "Netflix",
        "category": "Streaming",
        "monthly_price": 69.90
    }

    approval = create_approval(arguments)

    result = run_tool(
        "manage_subscriptions",
        arguments,
        user_id="U001",
        thread_id="T001",
        approval=approval
    )

    assert result["status"] == "ok"

    subscription = result["data"]["subscription"]

    assert subscription["name"] == "Netflix"
    assert subscription["monthly_price"] == 69.90
    assert approval.used is True

    saved = database.get_subscription(
        "U001", subscription["subscription_id"]
    )

    assert saved["monthly_price"] == 6990


#עדכון מנוי 
def test_manage_update_subscription(manage_db):
    subscription_id = database.add_subscription(
        "U001", "Netflix", "Streaming", 6990
    )

    arguments = {
        "action": "update",
        "subscription_id": subscription_id,
        "monthly_price": 79.90
    }

    approval = create_approval(arguments)

    result = run_tool(
        "manage_subscriptions",
        arguments,
        user_id="U001",
        thread_id="T001",
        approval=approval
    )

    assert result["status"] == "ok"

    subscription = result["data"]["subscription"]

    assert subscription["monthly_price"] == 79.90
    assert subscription["name"] == "Netflix"

    saved = database.get_subscription("U001", subscription_id)

    assert saved["monthly_price"] == 7990

#ניסיון להוסיף מנוי ללא אישור
def test_manage_without_approval(manage_db):
    arguments = {
        "action": "add",
        "name": "Netflix",
        "category": "Streaming",
        "monthly_price": 69.90
    }

    result = run_tool(
        "manage_subscriptions",
        arguments,
        user_id="U001",
        thread_id="T001"
    )

    assert result["status"] == "error"
    assert result["error"]["type"] == "approval_required"
    assert database.get_subscription("U001", 1) is None

 #קלט לא תקין 
def test_manage_invalid_input(manage_db):
    arguments = {
        "action": "add",
        "name": "Netflix",
        "monthly_price": -50
    }

    result = run_tool(
        "manage_subscriptions",
        arguments,
        user_id="U001",
        thread_id="T001"
    )

    assert result["status"] == "error"
    assert result["error"]["type"] == "invalid_input"
    assert database.get_subscription("U001", 1) is None

   
#שינוי פרטים לאחר מתן אישור
def test_manage_changed_arguments(manage_db):
    arguments = {
        "action": "add",
        "name": "Netflix",
        "category": "Streaming",
        "monthly_price": 69.90
    }

    approval = create_approval(arguments)

    arguments["monthly_price"] = 99.90

    result = run_tool(
        "manage_subscriptions",
        arguments,
        user_id="U001",
        thread_id="T001",
        approval=approval
    )

    assert result["status"] == "error"
    assert result["error"]["type"] == "approval_required"
    assert database.get_subscription("U001", 1) is None

#יסיון להשתמש באישור פעמיים
def test_manage_reused_approval(manage_db):
    arguments = {
        "action": "add",
        "name": "Netflix",
        "category": "Streaming",
        "monthly_price": 69.90
    }

    approval = create_approval(arguments)

    first = run_tool(
        "manage_subscriptions",
        arguments,
        user_id="U001",
        thread_id="T001",
        approval=approval
    )

    second = run_tool(
        "manage_subscriptions",
        arguments,
        user_id="U001",
        thread_id="T001",
        approval=approval
    )

    assert first["status"] == "ok"
    assert second["status"] == "error"
    assert second["error"]["type"] == "approval_required"

    assert database.get_subscription("U001", 2) is None

#תקלה זמנית במסד הנתונים
def test_manage_transient_error(manage_db):
    arguments = {
        "action": "add",
        "name": "Netflix",
        "category": "Streaming",
        "monthly_price": 69.90
    }

    approval = create_approval(arguments)

    with patch("src.database.add_subscription") as mock_add:
        mock_add.side_effect = sqlite3.OperationalError(
            "database is locked"
        )

        result = run_tool(
            "manage_subscriptions",
            arguments,
            user_id="U001",
            thread_id="T001",
            approval=approval
        )

        assert mock_add.call_count == 1

    assert result["status"] == "error"
    assert result["error"]["type"] == "database_locked"
    assert result["error"]["retryable"] is False
    assert approval.used is True
    assert database.get_subscription("U001", 1) is None

#ניסיון לעדכן מנוי של משתמש אחר
def test_manage_other_user_subscription(manage_db):
    subscription_id = database.add_subscription(
        "U002", "Netflix", "Streaming", 6990
    )

    arguments = {
        "action": "update",
        "subscription_id": subscription_id,
        "monthly_price": 10
    }

    approval = create_approval(arguments)

    result = run_tool(
        "manage_subscriptions",
        arguments,
        user_id="U001",
        thread_id="T001",
        approval=approval
    )

    assert result["status"] == "error"
    assert result["error"]["type"] == "not_found"

    saved = database.get_subscription("U002", subscription_id)

    assert saved["monthly_price"] == 6990

