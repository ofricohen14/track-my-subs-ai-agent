
import operator
from typing import Annotated
from typing_extensions import TypedDict



class GraphState(TypedDict):
    """הגדרת מבנה המידע המשותף לכל הצמתים בגרף."""

    # זיהוי המשתמש והשיחה
    user_id: str
    thread_id: str

    # צבירת הודעות ותוצאות כלים לאורך השיחה
    messages: Annotated[list[dict], operator.add]
    observations: Annotated[list[dict], operator.add]

    # מנויים שזוהו ופעולות הממתינות לאישור המשתמש
    pending_candidates: list[dict]
    pending_action: dict | None
    approval: dict | None

    # סיכום היסטוריית השיחה
    summary: str

    # מונה הצעדים ותקציב הצעדים המרבי
    # המונה יעודכן באופן מפורש במהלך הרצת הגרף
    step: int
    max_steps: int

    # מצב הסוכן והאירוע הקובע את המשך המסלול
    status: str
    event: str

    # צבירת שמות הצמתים שבהם עבר הסוכן
    trace: Annotated[list[str], operator.add]


    # הפעולה האחרונה שנבחרה על ידי מנגנון ההחלטות
    action: dict | None

    # מספר הניסיונות החוזרים עבור הפעולה הנוכחית
    retry_count: int

    # מספר הניסיונות החוזרים המותר לכל פעולה
    max_retries: int

def create_initial_state(
    user_id: str,
    thread_id: str,
    user_message: str = ""
) -> GraphState:
    """יצירת מצב התחלתי עבור שיחה חדשה."""

    # בדיקה שמזהי המשתמש והשיחה אינם ריקים
    if not user_id.strip() or not thread_id.strip():
        raise ValueError("User ID and thread ID are required")

    # יצירת רשימת הודעות עם הבקשה הראשונית, אם התקבלה
    messages = []

    if user_message.strip():
        messages.append({
            "role": "user",
            "content": user_message
        })

    # אתחול מצב הסוכן לפני הרצת הגרף
    return {
        "user_id": user_id,
        "thread_id": thread_id,
        "messages": messages,
        "observations": [],
        "pending_candidates": [],
        "pending_action": None,
        "approval": None,
        "summary": "",
        "step": 0,
        "max_steps": 7,
        "status": "START",
        "event": "USER_MESSAGE",
        "trace": [],
        "action": None,
        "retry_count": 0,
        "max_retries": 2

            

            

    }

