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

# בדיקת סך ההוצאות החודשיות והשנתיות
def test_expenses_summary(manage_db):

    database.add_subscription(
        "U001", "Netflix", "Streaming", 6990
    )

    database.add_subscription(
        "U001", "Spotify", "Music", 2190
    )

    database.add_subscription(
        "U001", "Gym", "Fitness", 25000
    )

    result = run_tool(
        "calculate_expenses",
        {"action": "summary"},
        user_id="U001",
        thread_id="T001"
    )

    assert result["status"] == "ok"
    assert result["data"]["subscription_count"] == 3
    assert result["data"]["monthly_total"] == 341.80
    assert result["data"]["annual_total"] == 4101.60


    # בדיקת משתמש ללא מנויים
def test_expenses_empty(manage_db):

    result = run_tool(
        "calculate_expenses",
        {"action": "summary"},
        user_id="U001",
        thread_id="T001"
    )

    assert result["status"] == "ok"
    assert result["data"]["subscription_count"] == 0
    assert result["data"]["monthly_total"] == 0
    assert result["data"]["annual_total"] == 0

# בדיקת חיסכון חודשי ושנתי
def test_expenses_savings(manage_db):

    subscription_id = database.add_subscription(
        "U001", "Gym", "Fitness", 25000
    )

    result = run_tool(
        "calculate_expenses",
        {
            "action": "savings",
            "subscription_id": subscription_id,
            "alternative_price": 180
        },
        user_id="U001",
        thread_id="T001"
    )

    assert result["status"] == "ok"
    assert result["data"]["monthly_savings"] == 70
    assert result["data"]["annual_savings"] == 840

    saved = database.get_subscription(
        "U001", subscription_id
    )

    assert saved["monthly_price"] == 25000

# בדיקת חלופה יקרה מהמנוי הקיים
def test_expenses_negative_savings(manage_db):

    subscription_id = database.add_subscription(
        "U001", "Netflix", "Streaming", 6990
    )

    result = run_tool(
        "calculate_expenses",
        {
            "action": "savings",
            "subscription_id": subscription_id,
            "alternative_price": 89.90
        },
        user_id="U001",
        thread_id="T001"
    )

    assert result["status"] == "ok"
    assert result["data"]["monthly_savings"] == -20
    assert result["data"]["annual_savings"] == -240

    #קלט לא תקין 
    # בדיקת מחיר חלופה שלילי
def test_expenses_invalid_input(manage_db):

    result = run_tool(
        "calculate_expenses",
        {
            "action": "savings",
            "subscription_id": 1,
            "alternative_price": -50
        },
        user_id="U001",
        thread_id="T001"
    )

    assert result["status"] == "error"
    assert result["error"]["type"] == "invalid_input"

# בדיקה שהוצאות משתמשים אינן מתערבבות
def test_expenses_user_isolation(manage_db):

    database.add_subscription(
        "U001", "Netflix", "Streaming", 6990
    )

    database.add_subscription(
        "U002", "Gym", "Fitness", 25000
    )

    result = run_tool(
        "calculate_expenses",
        {"action": "summary"},
        user_id="U001",
        thread_id="T001"
    )

    assert result["status"] == "ok"
    assert result["data"]["subscription_count"] == 1
    assert result["data"]["monthly_total"] == 69.90


# מניעת גישה למנוי של משתמש אחר
def test_expenses_other_user(manage_db):

    subscription_id = database.add_subscription(
        "U002", "Netflix", "Streaming", 6990
    )

    result = run_tool(
        "calculate_expenses",
        {
            "action": "savings",
            "subscription_id": subscription_id,
            "alternative_price": 49.90
        },
        user_id="U001",
        thread_id="T001"
    )

    assert result["status"] == "error"
    assert result["error"]["type"] == "not_found"


# בדיקת התאוששות מתקלה זמנית
def test_expenses_transient_error(manage_db):

    with patch("src.database.list_subscriptions") as mock_list:

        mock_list.side_effect = [
            sqlite3.OperationalError("database is locked"),
            []
        ]

        result = run_tool(
            "calculate_expenses",
            {"action": "summary"},
            user_id="U001",
            thread_id="T001"
        )

        assert mock_list.call_count == 2

    assert result["status"] == "ok"
    assert result["data"]["monthly_total"] == 0


# בדיקת חיפוש חלופות ומיון לפי מחיר
def test_search_alternatives_valid():

    result = run_tool(
        "search_alternatives",
        {
            "category": "Fitness",
            "current_price": 250
        }
    )

    assert result["status"] == "ok"

    alternatives = result["data"]["alternatives"]

    assert len(alternatives) == 3

    prices = [
        item["monthly_price"] for item in alternatives
    ]

    assert prices == [150, 180, 200]

    assert all(
        item["category"] == "Fitness"
        for item in alternatives
    )

# בדיקה שמוחזרות רק חלופות זולות יותר
def test_search_alternatives_price_filter():

    result = run_tool(
        "search_alternatives",
        {
            "category": "Fitness",
            "current_price": 180
        }
    )

    assert result["status"] == "ok"

    alternatives = result["data"]["alternatives"]

    assert len(alternatives) == 1
    assert alternatives[0]["name"] == "Active Gym"
    assert alternatives[0]["monthly_price"] == 150


# בדיקה שלא נמצאו חלופות מתאימות
def test_search_alternatives_empty():

    result = run_tool(
        "search_alternatives",
        {
            "category": "Fitness",
            "current_price": 100
        }
    )

    assert result["status"] == "ok"
    assert result["data"]["alternatives"] == []

#קלט לא תקין 
# בדיקת מחיר נוכחי שלילי
def test_search_alternatives_invalid_input():

    result = run_tool(
        "search_alternatives",
        {
            "category": "Fitness",
            "current_price": -100
        }
    )

    assert result["status"] == "error"
    assert result["error"]["type"] == "invalid_input"

# בדיקת התאוששות מתקלה זמנית
def test_search_alternatives_transient():

    with patch("src.tools.load_alternatives") as mock_load:

        mock_load.side_effect = [
            TimeoutError("Temporary failure"),
            []
        ]

        result = run_tool(
            "search_alternatives",
            {
                "category": "Fitness",
                "current_price": 250
            }
        )

        assert mock_load.call_count == 2

    assert result["status"] == "ok"
    assert result["data"]["alternatives"] == []

# בדיקת חריגה ממגבלת הזמן לאחר טעינת הקטלוג
def test_search_alternatives_timeout():
    with patch("src.tools.load_alternatives", return_value=[]):
        with patch("src.tools.time.monotonic", side_effect=[0, 6]):
            result = run_tool(
                "search_alternatives",
                {"category": "Fitness", "current_price": 250},
                retries=0
            )

    assert result["status"] == "error"
    assert result["error"]["type"] == "timeout"
    assert result["error"]["retryable"] is True


# בדיקת קטלוג עם תוכן לא תקין
def test_search_alternatives_invalid_catalog(
    tmp_path, monkeypatch
):

    catalog_path = tmp_path / "alternatives.json"

    catalog_path.write_text(
        "Invalid JSON",
        encoding="utf-8"
    )

    monkeypatch.setattr(
        "src.tools.ALTERNATIVES_PATH",
        catalog_path
    )

    result = run_tool(
        "search_alternatives",
        {
            "category": "Fitness",
            "current_price": 250
        }
    )

    assert result["status"] == "error"
    assert result["error"]["type"] == "invalid_catalog"
    assert result["error"]["retryable"] is False

# בדיקה שהחלופות כוללות מקור ומסומנות כסינתטיות
def test_search_alternatives_source():

    result = run_tool(
        "search_alternatives",
        {
            "category": "Streaming",
            "current_price": 69.90
        }
    )

    assert result["status"] == "ok"

    alternatives = result["data"]["alternatives"]

    assert len(alternatives) == 2

    for alternative in alternatives:

        assert alternative["source"] == "Internal demo catalog"
        assert alternative["is_synthetic"] is True


# בדיקת תמיכה בחלופות חינמיות
def test_search_alternatives_free():

    result = run_tool(
        "search_alternatives",
        {
            "category": "music",
            "current_price": 21.90
        }
    )

    assert result["status"] == "ok"

    alternatives = result["data"]["alternatives"]

    assert len(alternatives) == 2
    assert alternatives[0]["name"] == "Music Free"
    assert alternatives[0]["monthly_price"] == 0
    
# יצירת אישור למחיקת מנוי
def create_delete_approval(subscription_id):
    return UserApproval(
        user_id="U001",
        thread_id="T001",
        tool_name="delete_subscription",
        arguments={
            "subscription_id": subscription_id
        },
        approved=True
    )

# בדיקת מחיקה תקינה
def test_delete_valid(manage_db):

    subscription_id = database.add_subscription(
        "U001", "Netflix", "Streaming", 6990
    )

    approval = create_delete_approval(subscription_id)

    result = run_tool(
        "delete_subscription",
        {"subscription_id": subscription_id},
        user_id="U001",
        thread_id="T001",
        approval=approval
    )

    assert result["status"] == "ok"
    assert result["data"]["deleted"] is True
    assert result["data"]["name"] == "Netflix"
    assert approval.used is True

    assert database.get_subscription(
        "U001", subscription_id
    ) is None

# מניעת מחיקה ללא אישור
def test_delete_without_approval(manage_db):

    subscription_id = database.add_subscription(
        "U001", "Netflix", "Streaming", 6990
    )

    result = run_tool(
        "delete_subscription",
        {"subscription_id": subscription_id},
        user_id="U001",
        thread_id="T001"
    )

    assert result["status"] == "error"
    assert result["error"]["type"] == "approval_required"

    assert database.get_subscription(
        "U001", subscription_id
    ) is not None

    #ניסוי למחוק מנוי של משתמש אחר
    # בדיקת בידוד משתמשים
def test_delete_other_user(manage_db):

    subscription_id = database.add_subscription(
        "U002", "Netflix", "Streaming", 6990
    )

    approval = create_delete_approval(subscription_id)

    result = run_tool(
        "delete_subscription",
        {"subscription_id": subscription_id},
        user_id="U001",
        thread_id="T001",
        approval=approval
    )

    assert result["status"] == "error"
    assert result["error"]["type"] == "not_found"

    assert database.get_subscription(
        "U002", subscription_id
    ) is not None

    # מניעת מחיקת כל המנויים
def test_delete_bulk_blocked(manage_db):

    database.add_subscription(
        "U001", "Netflix", "Streaming", 6990
    )

    database.add_subscription(
        "U001", "Spotify", "Music", 2190
    )

    result = run_tool(
        "delete_subscription",
        {"delete_all": True},
        user_id="U001",
        thread_id="T001"
    )

    assert result["status"] == "error"
    assert result["error"]["type"] == "invalid_input"

    assert len(database.list_subscriptions("U001")) == 2

    # בדיקת מזהה מנוי שאינו קיים
def test_delete_not_found(manage_db):

    approval = create_delete_approval(999)

    result = run_tool(
        "delete_subscription",
        {"subscription_id": 999},
        user_id="U001",
        thread_id="T001",
        approval=approval
    )

    assert result["status"] == "error"
    assert result["error"]["type"] == "not_found"

    # מניעת מחיקה של מנוי שלא אושר
def test_delete_changed_arguments(manage_db):

    first_id = database.add_subscription(
        "U001", "Netflix", "Streaming", 6990
    )

    second_id = database.add_subscription(
        "U001", "Spotify", "Music", 2190
    )

    approval = create_delete_approval(first_id)

    result = run_tool(
        "delete_subscription",
        {"subscription_id": second_id},
        user_id="U001",
        thread_id="T001",
        approval=approval
    )

    assert result["status"] == "error"
    assert result["error"]["type"] == "approval_required"

    assert len(database.list_subscriptions("U001")) == 2

# מניעת שימוש חוזר באישור מחיקה
def test_delete_reused_approval(manage_db):

    subscription_id = database.add_subscription(
        "U001", "Netflix", "Streaming", 6990
    )

    approval = create_delete_approval(subscription_id)

    first = run_tool(
        "delete_subscription",
        {"subscription_id": subscription_id},
        user_id="U001",
        thread_id="T001",
        approval=approval
    )

    second = run_tool(
        "delete_subscription",
        {"subscription_id": subscription_id},
        user_id="U001",
        thread_id="T001",
        approval=approval
    )

    assert first["status"] == "ok"
    assert second["status"] == "error"
    assert second["error"]["type"] == "approval_required"

# בדיקה שאין ניסיון חוזר אוטומטי במחיקה
def test_delete_transient_error(manage_db):

    subscription_id = database.add_subscription(
        "U001", "Netflix", "Streaming", 6990
    )

    approval = create_delete_approval(subscription_id)

    with patch("src.database.delete_subscription") as mock_delete:

        mock_delete.side_effect = sqlite3.OperationalError(
            "database is locked"
        )

        result = run_tool(
            "delete_subscription",
            {"subscription_id": subscription_id},
            user_id="U001",
            thread_id="T001",
            approval=approval
        )

        assert mock_delete.call_count == 1

    assert result["status"] == "error"
    assert result["error"]["type"] == "database_locked"
    assert result["error"]["retryable"] is False

    assert database.get_subscription(
        "U001", subscription_id
    ) is not None

# בדיקת שליפת כל המנויים של המשתמש
def test_get_subscriptions_all(manage_db):

    database.add_subscription(
        "U001", "Netflix", "Streaming", 6990
    )

    database.add_subscription(
        "U001", "Spotify", "Music", 2190
    )

    result = run_tool(
        "get_subscriptions",
        {},
        user_id="U001",
        thread_id="T001"
    )

    assert result["status"] == "ok"
    assert result["data"]["subscription_count"] == 2

    subscriptions = result["data"]["subscriptions"]

    assert subscriptions[0]["name"] == "Netflix"
    assert subscriptions[0]["monthly_price"] == 69.90

# בדיקת חיפוש חלקי לפי שם מנוי
def test_get_subscriptions_by_name(manage_db):

    database.add_subscription(
        "U001", "Netflix", "Streaming", 6990
    )

    database.add_subscription(
        "U001", "Spotify", "Music", 2190
    )

    result = run_tool(
        "get_subscriptions",
        {"name": "net"},
        user_id="U001",
        thread_id="T001"
    )

    assert result["status"] == "ok"
    assert result["data"]["subscription_count"] == 1

    assert result["data"]["subscriptions"][0]["name"] == "Netflix"


# בדיקת סינון לפי קטגוריה
def test_get_subscriptions_by_category(manage_db):

    database.add_subscription(
        "U001", "Netflix", "Streaming", 6990
    )

    database.add_subscription(
        "U001", "Disney+", "Streaming", 4990
    )

    database.add_subscription(
        "U001", "Spotify", "Music", 2190
    )

    result = run_tool(
        "get_subscriptions",
        {"category": "streaming"},
        user_id="U001",
        thread_id="T001"
    )

    assert result["status"] == "ok"
    assert result["data"]["subscription_count"] == 2

    assert all(
        item["category"] == "Streaming"
        for item in result["data"]["subscriptions"]
    )

# בדיקת שילוב של שם וקטגוריה
def test_get_subscriptions_combined_filters(manage_db):

    database.add_subscription(
        "U001", "Netflix", "Streaming", 6990
    )

    database.add_subscription(
        "U001", "Disney+", "Streaming", 4990
    )

    result = run_tool(
        "get_subscriptions",
        {
            "name": "Netflix",
            "category": "Streaming"
        },
        user_id="U001",
        thread_id="T001"
    )

    assert result["status"] == "ok"
    assert result["data"]["subscription_count"] == 1

    assert result["data"]["subscriptions"][0]["name"] == "Netflix"


# בדיקה כאשר לא נמצאו מנויים מתאימים
def test_get_subscriptions_empty(manage_db):

    result = run_tool(
        "get_subscriptions",
        {"name": "Netflix"},
        user_id="U001",
        thread_id="T001"
    )

    assert result["status"] == "ok"
    assert result["data"]["subscription_count"] == 0
    assert result["data"]["subscriptions"] == []

# מניעת חשיפת מנויים של משתמש אחר
def test_get_subscriptions_user_isolation(manage_db):

    database.add_subscription(
        "U001", "Netflix", "Streaming", 6990
    )

    database.add_subscription(
        "U002", "Spotify", "Music", 2190
    )

    result = run_tool(
        "get_subscriptions",
        {},
        user_id="U001",
        thread_id="T001"
    )

    assert result["status"] == "ok"
    assert result["data"]["subscription_count"] == 1

    assert result["data"]["subscriptions"][0]["name"] == "Netflix"

# בדיקת ניסיון להעביר מזהה משתמש כחלק מהקלט
def test_get_subscriptions_invalid_input(manage_db):

    result = run_tool(
        "get_subscriptions",
        {"user_id": "U002"},
        user_id="U001",
        thread_id="T001"
    )

    assert result["status"] == "error"
    assert result["error"]["type"] == "invalid_input"

# מניעת שליפת מידע ללא זיהוי המשתמש
def test_get_subscriptions_missing_identity(manage_db):

    result = run_tool(
        "get_subscriptions",
        {}
    )

    assert result["status"] == "error"
    assert result["error"]["type"] == "permission_denied"

# בדיקת התאוששות מתקלה זמנית במסד הנתונים
def test_get_subscriptions_transient(manage_db):

    with patch("src.database.list_subscriptions") as mock_list:

        mock_list.side_effect = [
            sqlite3.OperationalError("database is locked"),
            []
        ]

        result = run_tool(
            "get_subscriptions",
            {},
            user_id="U001",
            thread_id="T001"
        )

        assert mock_list.call_count == 2

    assert result["status"] == "ok"
    assert result["data"]["subscriptions"] == []

