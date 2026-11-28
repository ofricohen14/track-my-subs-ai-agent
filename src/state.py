from pydantic import BaseModel, Field, ConfigDict


# פרטי אישור המשתמש
class UserApproval(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: str = Field(min_length=1)
    thread_id: str = Field(min_length=1)
    tool_name: str = Field(min_length=1)
    arguments: dict
    approved: bool
    used: bool = False


# בדיקת התאמת האישור לפעולה המבוקשת
def check_approval(
    approval,
    user_id,
    thread_id,
    tool_name,
    arguments
):
    if approval is None:
        return False

    if not approval.approved:
        return False

    if approval.used:
        return False

    if approval.user_id != user_id:
        return False

    if approval.thread_id != thread_id:
        return False

    if approval.tool_name != tool_name:
        return False

    if approval.arguments != arguments:
        return False

    return True


# מימוש אישור חד פעמי
def consume_approval(
    approval,
    user_id,
    thread_id,
    tool_name,
    arguments
):
    if not check_approval(
        approval,
        user_id,
        thread_id,
        tool_name,
        arguments
    ):
        return False

    approval.used = True

    return True