import sqlite3
from pathlib import Path


# נתיב למסד הנתונים
DB_PATH = Path(__file__).resolve().parent.parent / "data" / "subscriptions.db"


# יצירת חיבור למסד הנתונים
def get_connection():
    connection = sqlite3.connect(DB_PATH, timeout=5.0)
    connection.row_factory = sqlite3.Row

    return connection

# יצירת טבלת המנויים
def init_db():
    connection = get_connection()

    try:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS subscriptions (
                subscription_id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                monthly_price INTEGER NOT NULL CHECK(monthly_price > 0),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)

        connection.commit()

    finally:
        connection.close()

# הוספת מנוי חדש
def add_subscription(user_id, name, category, monthly_price):
    connection = get_connection()

    try:
        cursor = connection.execute("""
            INSERT INTO subscriptions (
                user_id,
                name,
                category,
                monthly_price
            )
            VALUES (?, ?, ?, ?)
        """, (user_id, name, category, monthly_price))

        subscription_id = cursor.lastrowid

        connection.commit()

        return subscription_id

    finally:
        connection.close()

# שליפת מנוי לפי מזהה ומשתמש
def get_subscription(user_id, subscription_id):
    connection = get_connection()

    try:
        cursor = connection.execute("""
            SELECT subscription_id, name, category, monthly_price
            FROM subscriptions
            WHERE user_id = ? AND subscription_id = ?
        """, (user_id, subscription_id))

        row = cursor.fetchone()

        if row is None:
            return None

        return dict(row)

    finally:
        connection.close()

# עדכון מנוי קיים
def update_subscription(
    user_id,
    subscription_id,
    name=None,
    category=None,
    monthly_price=None
):
    connection = get_connection()

    try:
        cursor = connection.execute("""
            UPDATE subscriptions
            SET name = COALESCE(?, name),
                category = COALESCE(?, category),
                monthly_price = COALESCE(?, monthly_price),     
                updated_at = CURRENT_TIMESTAMP
            WHERE user_id = ? AND subscription_id = ?
        """, (
            name,
            category,
            monthly_price,
            user_id,
            subscription_id
        ))

        connection.commit()

        return cursor.rowcount > 0  #מציין כמה רשומות הושפעו מהשאילתה

    finally:
        connection.close()


# שליפת כל המנויים של משתמש
def list_subscriptions(user_id):
    connection = get_connection()

    try:
        cursor = connection.execute("""
            SELECT subscription_id, name, category, monthly_price
            FROM subscriptions
            WHERE user_id = ?
            ORDER BY subscription_id
        """, (user_id,))

        rows = cursor.fetchall()

        return [dict(row) for row in rows]

    finally:
        connection.close()

# מחיקת מנוי השייך למשתמש
def delete_subscription(user_id, subscription_id):
    connection = get_connection()

    try:
        cursor = connection.execute("""
            DELETE FROM subscriptions
            WHERE user_id = ? AND subscription_id = ?
        """, (user_id, subscription_id))

        connection.commit()

        return cursor.rowcount > 0

    finally:
        connection.close()