import pytest
from src import database


# הכנת מסד נתונים זמני לכל בדיקה
@pytest.fixture     #מאפשר לנו להכין סביבה שהבדיקות צריכות לפני שהן מתחילות לרוץ. במקרה שלנו, מסד נתונים ריק.
def test_db(tmp_path, monkeypatch):

    db_path = tmp_path / "test_subscriptions.db"  #מאפיין מובנה של pytest שמספק תיקייה זמנית וייחודית לכל בדיקה.

    monkeypatch.setattr(database, "DB_PATH", db_path)

    database.init_db()

    return db_path

#בדיקת הוספת מנוי
def test_add_subscription(test_db):

    subscription_id = database.add_subscription(
        "U001", "Netflix", "Streaming", 6990
    )

    assert subscription_id == 1


#שליפת מנוי
def test_get_subscription(test_db):

    subscription_id = database.add_subscription(
        "U001", "Netflix", "Streaming", 6990
    )

    subscription = database.get_subscription(
        "U001", subscription_id
    )

    assert subscription["subscription_id"] == subscription_id
    assert subscription["name"] == "Netflix"
    assert subscription["category"] == "Streaming"
    assert subscription["monthly_price"] == 6990

#עדכון מנוי 
def test_update_subscription(test_db):

    subscription_id = database.add_subscription(
        "U001", "Netflix", "Streaming", 6990
    )

    result = database.update_subscription(
        "U001", subscription_id, monthly_price=7990
    )

    subscription = database.get_subscription(
        "U001", subscription_id
    )

    assert result is True
    assert subscription["monthly_price"] == 7990
    assert subscription["name"] == "Netflix"
    assert subscription["category"] == "Streaming"

#ניסיון לשלוף מנוי של משתמש אחר
def test_get_other_user_subscription(test_db):

    subscription_id = database.add_subscription(
        "U001", "Netflix", "Streaming", 6990
    )

    subscription = database.get_subscription(
        "U002", subscription_id
    )

    assert subscription is None

#ניסיון לעדכן מנוי של משתמש אחר
def test_update_other_user_subscription(test_db):

    subscription_id = database.add_subscription(
        "U001", "Netflix", "Streaming", 6990
    )

    result = database.update_subscription(
        "U002", subscription_id, monthly_price=100
    )

    subscription = database.get_subscription(
        "U001", subscription_id
    )

    assert result is False
    assert subscription["monthly_price"] == 6990 #מוודאים שהמחיר המקורי באמת לא השתנה

#עדכון מנוי שאינו קיים
def test_update_missing_subscription(test_db):

    result = database.update_subscription(
        "U001", 999, monthly_price=7990
    )

    assert result is False