import pytest
from src.state import UserApproval, check_approval, consume_approval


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