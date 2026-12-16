from pydantic import BaseModel, Field, ConfigDict
from typing import Literal
from enum import Enum
from src import database
import json
from uuid import uuid4
from threading import Lock


# פרטי אישור המשתמש
class UserApproval(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: str = Field(min_length=1)
    thread_id: str = Field(min_length=1)
    tool_name: str = Field(min_length=1)
    arguments: dict
    approved: bool
    used: bool = False

    # מזהה ייחודי לכל אישור
    approval_id: str = Field(
        default_factory=lambda: str(uuid4()),
        min_length=1
    )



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



# שמירת מזהי אישורים שכבר נוצלו
USED_APPROVAL_IDS = set()

# מניעת מימוש מקביל של אותו אישור
APPROVAL_LOCK = Lock()


# מימוש אישור חד פעמי
def consume_approval(
    approval,
    user_id,
    thread_id,
    tool_name,
    arguments
):
    with APPROVAL_LOCK:

        # בדיקת התאמת האישור לפעולה
        if not check_approval(
            approval,
            user_id,
            thread_id,
            tool_name,
            arguments
        ):
            return False

        # בדיקה שהאישור לא נוצל בעבר
        if approval.approval_id in USED_APPROVAL_IDS:
            return False

        # תיעוד מימוש האישור
        USED_APPROVAL_IDS.add(approval.approval_id)
        approval.used = True

        return True


# מבנה הודעה בהיסטוריית השיחה
class Message(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]

    content: str = Field(min_length=1)

# תיעוד תוצאה שהתקבלה מהפעלת כלי
class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    step: int = Field(ge=1)

    tool_name: str = Field(min_length=1)

    arguments: dict

    result: dict

# פעולה שממתינה לאישור המשתמש
class PendingAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool_name: Literal[
        "manage_subscriptions",
        "delete_subscription"
    ]

    arguments: dict

    description: str = Field(min_length=1)

    candidate_index: int | None = Field(default=None, ge=0)

# מנוי שזוהה ועדיין לא אושר לשמירה
class PendingCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    merchant: str = Field(min_length=1)

    monthly_price: float = Field(
        gt=0,
        allow_inf_nan=False
    )

    category: str | None = None

    charge_count: int = Field(ge=2)

    last_charge_date: str

    price_changed: bool

# מצבי הסוכן
class S(str, Enum):
    START = "START"
    CLASSIFY = "CLASSIFY"
    ASK_USER = "ASK_USER"
    PLAN = "PLAN"
    EXECUTE = "EXECUTE"
    AWAIT_APPROVAL = "AWAIT_APPROVAL"
    RESPOND = "RESPOND"
    DONE = "DONE"
    FAILED = "FAILED"
    STOPPED_BUDGET = "STOPPED_BUDGET"
    STOPPED_LOOP = "STOPPED_LOOP"

# אירועים שמשפיעים על מצב הסוכן
class E(str, Enum):
    USER_MESSAGE = "USER_MESSAGE"
    INTENT_UNKNOWN = "INTENT_UNKNOWN"
    SLOTS_MISSING = "SLOTS_MISSING"
    SLOTS_OK = "SLOTS_OK"
    USER_REPLIED = "USER_REPLIED"
    PLAN_READY = "PLAN_READY"
    STEP_OK = "STEP_OK"
    PLAN_DONE = "PLAN_DONE"
    STEP_RETRY = "STEP_RETRY"
    STEP_FAILED = "STEP_FAILED"
    MODEL_FAILED = "MODEL_FAILED"
    NEEDS_APPROVAL = "NEEDS_APPROVAL"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    BUDGET_EXHAUSTED = "BUDGET_EXHAUSTED"
    LOOP_DETECTED = "LOOP_DETECTED"
    ANSWER_SENT = "ANSWER_SENT"


# מצב השיחה של הסוכן
class AgentState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: str = Field(min_length=1)

    thread_id: str = Field(min_length=1)

    messages: list[Message] = Field(default_factory=list)

    observations: list[Observation] = Field(default_factory=list)

    pending_candidates: list[PendingCandidate] = Field(
        default_factory=list
    )

    pending_action: PendingAction | None = None

    summary: str = ""

    step: int = Field(default=0, ge=0, le=7)

    max_steps: Literal[7] = 7

    status: S = S.START

# מבנה אירוע
class Event(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: E

    data: dict = Field(default_factory=dict)


# מעברים מותרים בין מצבי הסוכן
TRANSITIONS = {

    (S.START, E.USER_MESSAGE): S.CLASSIFY,

    (S.CLASSIFY, E.INTENT_UNKNOWN): S.ASK_USER,
    (S.CLASSIFY, E.SLOTS_MISSING): S.ASK_USER,
    (S.CLASSIFY, E.SLOTS_OK): S.PLAN,
    (S.CLASSIFY, E.MODEL_FAILED): S.FAILED,

    (S.ASK_USER, E.USER_REPLIED): S.CLASSIFY,

    (S.PLAN, E.PLAN_READY): S.EXECUTE,

    (S.EXECUTE, E.STEP_OK): S.EXECUTE,
    (S.EXECUTE, E.STEP_RETRY): S.EXECUTE,
    (S.EXECUTE, E.STEP_FAILED): S.FAILED,
    (S.EXECUTE, E.MODEL_FAILED): S.FAILED,
    (S.EXECUTE, E.PLAN_DONE): S.RESPOND,

    (S.EXECUTE, E.NEEDS_APPROVAL): S.AWAIT_APPROVAL,

    (S.AWAIT_APPROVAL, E.APPROVED): S.EXECUTE,
    (S.AWAIT_APPROVAL, E.REJECTED): S.RESPOND,

    (S.EXECUTE, E.BUDGET_EXHAUSTED): S.STOPPED_BUDGET,
    (S.EXECUTE, E.LOOP_DETECTED): S.STOPPED_LOOP,

    (S.RESPOND, E.ANSWER_SENT): S.DONE,

    (S.DONE, E.USER_MESSAGE): S.CLASSIFY,
    (S.FAILED, E.USER_MESSAGE): S.CLASSIFY,
    (S.STOPPED_BUDGET, E.USER_MESSAGE): S.CLASSIFY,
    (S.STOPPED_LOOP, E.USER_MESSAGE): S.CLASSIFY,

    (S.EXECUTE, E.SLOTS_MISSING): S.ASK_USER,
    (S.RESPOND, E.SLOTS_MISSING): S.ASK_USER,
}

# הוספת הודעה להיסטוריית השיחה
def add_message(state: AgentState, role, content):
    state.messages.append(Message(role=role, content=content))


# עדכון תוצאות הכלים והמועמדים לאחר הפעלה
def record_observation(state: AgentState, event: Event):
    if state.step >= state.max_steps:
        raise ValueError("Step limit reached")

    state.step += 1

    observation = Observation(
        step=state.step,
        tool_name=event.data["tool_name"],
        arguments=event.data["arguments"],
        result=event.data["result"]
    )

    state.observations.append(observation)

    # הצגת הודעה למשתמש במקרה של כשל
    if event.type == E.STEP_FAILED:
        add_message(
            state, "assistant",
            "Unable to complete the request. " + observation.result["error"]["message"]
        )

    # שמירת מועמדים שזוהו בקובץ העסקאות
    if (
        observation.tool_name == "import_transactions"
        and observation.result["status"] == "ok"
    ):

        candidates = observation.result["data"]["candidates"]

        state.pending_candidates = [
            PendingCandidate(**candidate)
            for candidate in candidates
        ]

    # הסרת מועמד רק לאחר שמירה מוצלחת
    pending = state.pending_action

    if (
        pending is not None
        and pending.tool_name == observation.tool_name
        and pending.arguments == observation.arguments
    ):
        if (
            observation.result["status"] == "ok"
            and pending.candidate_index is not None
        ):
            state.pending_candidates.pop(pending.candidate_index)

        state.pending_action = None


# עדכון מצב הסוכן בהתאם לאירוע
def apply_event(state: AgentState, event: Event) -> AgentState:

    # בדיקת חוקיות המעבר
    transition = (state.status, event.type)

    if transition not in TRANSITIONS:
        raise ValueError(
            f"Invalid transition: {state.status.value} "
            f"+ {event.type.value}"
        )

    # יצירת עותק של המצב הקיים
    new_state = state.model_copy(deep=True)

    # התחלת בקשה חדשה
    if event.type == E.USER_MESSAGE:

        new_state.step = 0
        new_state.pending_action = None
        new_state.pending_candidates = []

        add_message(new_state, "user", event.data["content"])

    # בקשת הבהרה מהמשתמש
    elif event.type in {
        E.INTENT_UNKNOWN,
        E.SLOTS_MISSING
    }:

        # הסרת מועמד שהמשתמש בחר לדחות
        discard_index = event.data.get("discard_candidate_index")

        if discard_index is not None:
            if not 0 <= discard_index < len(new_state.pending_candidates):
                raise ValueError("Invalid candidate index")

            new_state.pending_candidates.pop(discard_index)

        add_message(new_state, "assistant", event.data["content"])

    # קבלת תשובה מהמשתמש
    elif event.type == E.USER_REPLIED:

        new_state.step = 0

        add_message(new_state, "user", event.data["content"])

    # תיעוד תוצאה של הפעלת כלי
    elif event.type in {E.STEP_OK, E.STEP_FAILED}:
        record_observation(new_state, event)

    # בקשת אישור מהמשתמש
    elif event.type == E.NEEDS_APPROVAL:

        new_state.pending_action = PendingAction(
            tool_name=event.data["tool_name"],
            arguments=event.data["arguments"],
            description=event.data["description"],
            candidate_index=event.data.get("candidate_index")
        )

        add_message(new_state, "assistant", event.data["description"])

    # המשתמש אישר את הפעולה
    elif event.type == E.APPROVED:

        if new_state.pending_action is None:
            raise ValueError("No pending action")

        new_state.step = 0

        add_message(new_state, "user", event.data["content"])

    # המשתמש דחה את הפעולה
    elif event.type == E.REJECTED:

        pending = new_state.pending_action

        if pending is not None and pending.candidate_index is not None:
            new_state.pending_candidates.pop(pending.candidate_index)

        new_state.pending_action = None

        add_message(new_state, "user", event.data["content"])

    # שמירת הודעה במקרה של כשל במודל או עצירה
    elif event.type == E.MODEL_FAILED:
        add_message(new_state, "assistant", event.data["content"])
        new_state.pending_action = None
        new_state.pending_candidates = []

    elif event.type == E.BUDGET_EXHAUSTED:
        add_message(new_state, "assistant", "Step limit reached. Please try a simpler request.")

    elif event.type == E.LOOP_DETECTED:
        add_message(new_state, "assistant", "Repeated tool calls detected. The request was stopped.")

    # שמירת התשובה הסופית
    elif event.type == E.ANSWER_SENT:

        add_message(new_state, "assistant", event.data["content"])

        new_state.pending_action = None
        new_state.pending_candidates = []

    # מעבר למצב הבא
    new_state.status = TRANSITIONS[transition]

    return new_state


# ניהול ושמירת מצב השיחות
class ThreadStore:

    def __init__(self):
        self.threads = {}

    # שליפת שיחה קיימת או יצירת שיחה חדשה
    def get(self, user_id, thread_id):

        key = (user_id, thread_id)

        if key not in self.threads:

            self.threads[key] = AgentState(
                user_id=user_id,
                thread_id=thread_id
            )

        return self.threads[key].model_copy(deep=True)

    # שמירת מצב השיחה המעודכן
    def save(self, state: AgentState):

        key = (state.user_id, state.thread_id)

        self.threads[key] = state.model_copy(deep=True)


# מבנה העדפה של המשתמש
class UserNote(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True
    )

    key: str = Field(min_length=1, max_length=50)

    value: str = Field(min_length=1, max_length=300)


# ניהול זיכרון מתמשך של העדפות המשתמש
class NoteStore:

    def __init__(self):
        connection = database.get_connection()

        try:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS user_notes (
                    user_id TEXT NOT NULL,
                    note_key TEXT NOT NULL,
                    note_value TEXT NOT NULL,
                    PRIMARY KEY (user_id, note_key)
                )
            """)

            connection.commit()

        finally:
            connection.close()

    # שמירת העדפה או עדכון העדפה קיימת
    def save(self, user_id, key, value):

        if not isinstance(user_id, str) or not user_id.strip():
            raise ValueError("User identity is required")

        note = UserNote(key=key, value=value)

        connection = database.get_connection()

        try:
            connection.execute("""
                INSERT INTO user_notes
                    (user_id, note_key, note_value)
                VALUES (?, ?, ?)

                ON CONFLICT(user_id, note_key)
                DO UPDATE SET
                    note_value = excluded.note_value

            """, (user_id, note.key, note.value))

            connection.commit()

        finally:
            connection.close()

    # שליפת העדפות המשתמש
    def get(self, user_id):

        if not isinstance(user_id, str) or not user_id.strip():
            raise ValueError("User identity is required")

        connection = database.get_connection()

        try:
            rows = connection.execute("""
                SELECT note_key, note_value
                FROM user_notes
                WHERE user_id = ?
            """, (user_id,)).fetchall()

            return {
                row["note_key"]: row["note_value"]
                for row in rows
            }

        finally:
            connection.close()

# בדיקה האם נותר תקציב להפעלת כלי נוסף
def has_step_budget(state: AgentState) -> bool:

    return state.step < state.max_steps


# תוצאות הכלים השייכות להרצה הנוכחית בלבד
def current_run_observations(state: AgentState):
    if state.step == 0:
        return []
    return state.observations[-state.step:]


# זיהוי חזרה רצופה על אותה פעולה מוצלחת
def detect_loop(
    state: AgentState,
    tool_name: str,
    arguments: dict
) -> bool:

    current_observations = current_run_observations(state)

    if len(current_observations) < 3:
        return False

    recent = current_observations[-3:]

    for observation in recent:
        if observation.tool_name != tool_name:
            return False
        if observation.arguments != arguments:
            return False
        if observation.result.get("status") != "ok":
            return False
    return True


def build_context(state, notes, mode="full_memory", last_n=4):
    """בניית ההקשר שיועבר למודל בהתאם למצב הזיכרון."""

    # התאמה למבנה המצב החדש של הגרף
    if isinstance(state, dict):
        return build_graph_context(state, notes, mode, last_n)

    # בדיקת תקינות הגדרות הזיכרון
    if mode not in {
        "full", "last_n", "notes",
        "summary", "compact", "full_memory"
    }:
        raise ValueError("Invalid context mode")

    if last_n < 1:
        raise ValueError("last_n must be positive")

    # בחירת היסטוריית השיחה
    if mode in {"full", "full_memory"}:
        messages = state.messages
    else:
        messages = state.messages[-last_n:]

    # תוצאות הכלים בהרצה הנוכחית
    observations = current_run_observations(state)

    return {
        "messages": [
            message.model_dump(mode="json")
            for message in messages
        ],

        "summary": state.summary if mode in {
            "summary", "compact", "full_memory"
        } else "",

        "user_notes": notes if mode in {
            "notes", "compact", "full_memory"
        } else {},

        "observations": [
            observation.model_dump(mode="json")
            for observation in observations
        ],

        "pending_candidates": [
            candidate.model_dump(mode="json")
            for candidate in state.pending_candidates
        ],

        "pending_action": (
            state.pending_action.model_dump(mode="json")
            if state.pending_action is not None
            else None
        ),

        "remaining_steps": state.max_steps - state.step
    }


def build_graph_context(state, notes, mode="full_memory", last_n=4):
    """בניית ההקשר עבור מצב הגרף."""

    # בדיקת תקינות הגדרות הזיכרון
    if mode not in {
        "full", "last_n", "notes",
        "summary", "compact", "full_memory"
    }:
        raise ValueError("Invalid context mode")

    if last_n < 1:
        raise ValueError("last_n must be positive")

    # בחירת היסטוריית השיחה
    if mode in {"full", "full_memory"}:
        messages = state["messages"]
    else:
        messages = state["messages"][-last_n:]

    # תוצאות הכלים בהרצה הנוכחית
    step = state["step"]

    observations = (
        state["observations"][-step:]
        if step > 0
        else []
    )

    return {
        "messages": messages,

        "summary": state["summary"] if mode in {
            "summary", "compact", "full_memory"
        } else "",

        "user_notes": notes if mode in {
            "notes", "compact", "full_memory"
        } else {},

        "observations": observations,

        "pending_candidates": state["pending_candidates"],

        "pending_action": state["pending_action"],

        "remaining_steps": state["max_steps"] - state["step"]
    }


# מדידת גודל ההקשר
def context_size(context: dict):

    content = json.dumps(
        context,
        ensure_ascii=False
    )

    return {
        "message_count": len(context["messages"]),
        "character_count": len(content)
    }