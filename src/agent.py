from typing import Literal

from pydantic import BaseModel, Field, ConfigDict, model_validator
from src.tools import run_tool, check, err, DATA_DIR
from src.graph_state import GraphState
from src.state import Message, Observation

from src.state import (
    AgentState,
    ThreadStore,
    NoteStore,
    UserApproval,
    Event,
    S,
    E,
    apply_event,
    has_step_budget,
    detect_loop,
    current_run_observations
)

# מבנה החלטה של הסוכן
class Action(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal[
        "tool",
        "clarify",
        "final",
        "error"
    ]

    tool_name: str | None = None

    arguments: dict = Field(default_factory=dict)

    content: str | None = None
    # אימות הנתונים בהתאם לסוג הפעולה
    @model_validator(mode="after")
    def validate_action(self):
        if self.type == "tool":
            if not self.tool_name:
                raise ValueError("Tool name is required")
            if self.content is not None:
                raise ValueError("Unexpected content")
        else:
            if not self.content or not self.content.strip():
                raise ValueError("Content is required")
            if self.tool_name is not None or self.arguments:
                raise ValueError("Unexpected tool arguments")
        return self

# ביצוע פעולה לאחר בדיקות הבקרה
def execute(
    state: AgentState,
    action: Action,
    approval: UserApproval | None = None
) -> Event:
    if state.status != S.EXECUTE:
        raise ValueError("Agent is not in EXECUTE state")
    if action.type != "tool":
        raise ValueError("Expected a tool action")
    # בדיקת תקציב צעדים
    if not has_step_budget(state):
        return Event(type=E.BUDGET_EXHAUSTED)
    # בדיקת תקינות הקלט והכלי
    args, error = check(
        action.tool_name,
        action.arguments
    )
    if error:
        return Event(
            type=E.STEP_FAILED,
            data={
                "tool_name": action.tool_name,
                "arguments": action.arguments,
                "result": err(error[0], error[1])
            }
        )

    arguments = args.model_dump(
        mode="json",
        exclude_none=True
    )
    # זיהוי לולאה חוזרת
    if detect_loop(
        state,
        action.tool_name,
        arguments
    ):
        return Event(type=E.LOOP_DETECTED)
    # בדיקת צורך באישור משתמש
    if action.tool_name in {
        "manage_subscriptions",
        "delete_subscription"
    }:
        if approval is None:
            return Event(
                type=E.NEEDS_APPROVAL,
                data={
                    "tool_name": action.tool_name,
                    "arguments": arguments,
                    "description": (
                        f"Approve {action.tool_name} "
                        f"with {arguments}?"
                    )
                }
            )
    # הפעלת הכלי
    result = run_tool(
        action.tool_name,
        arguments,
        user_id=state.user_id,
        thread_id=state.thread_id,
        approval=approval
    )
    # הגדרת אירוע בהתאם לתוצאה
    event_type = (
        E.STEP_OK
        if result["status"] == "ok"
        else E.STEP_FAILED
    )
    return Event(
        type=event_type,
        data={
            "tool_name": action.tool_name,
            "arguments": arguments,
            "result": result
        }
    )

# הצגת המועמדים שטרם אושרו
def candidate_question(candidates):
    lines = [f"{i + 1}. {item.merchant} - {item.monthly_price:.2f} NIS/month" for i, item in enumerate(candidates)]
    return ("Detected recurring payments:\n" + "\n".join(lines)
            + "\nChoose a candidate and provide its category."
            + "\nFormat: number | category"
            + "\nOptional editing: number | category | price | name"
            + "\nTo reject a candidate: skip number"
            + "\nTo finish: done")

def parse_candidate_reply(candidates, message):
    """ניתוח בחירת המשתמש מתוך רשימת המועמדים."""

    response = message.strip()

    # סיום סקירת המועמדים
    if response.casefold() == "done":
        return {
            "type": "done"
        }

    try:

        # דחיית מועמד
        if response.casefold().startswith("skip "):
            index = int(response.split()[1]) - 1

            if not 0 <= index < len(candidates):
                raise ValueError("Invalid candidate number")

            return {
                "type": "skip",
                "index": index
            }

        # פירוק הבחירה לפרטי המנוי
        parts = [part.strip() for part in response.split("|")]

        if not 2 <= len(parts) <= 4:
            raise ValueError("Candidate number and category required")

        index = int(parts[0]) - 1

        if not 0 <= index < len(candidates):
            raise ValueError("Invalid candidate number")

        candidate = candidates[index]

        # הכנת הפרטים להוספת מנוי
        arguments = {
            "action": "add",
            "name": parts[3] if len(parts) == 4 else candidate["merchant"],
            "category": parts[1],
            "monthly_price": parts[2] if len(parts) >= 3 else candidate["monthly_price"]
        }

        # אימות פרטי המנוי
        args, error = check("manage_subscriptions", arguments)

        if error:
            raise ValueError("Invalid subscription details")

        return {
            "type": "select",
            "index": index,
            "arguments": args.model_dump(
                mode="json",
                exclude_none=True
            )
        }

    except (ValueError, IndexError):
        return {
            "type": "invalid"
        }


# טיפול בבחירת מועמד או בעריכת פרטיו
def handle_candidate_reply(state, message):
    state = apply_event(state, Event(type=E.USER_REPLIED, data={"content": message}))
    response = message.strip()
    if response.casefold() == "done":
        state = apply_event(state, Event(type=E.SLOTS_OK))
        state = apply_event(state, Event(type=E.PLAN_READY))
        state = apply_event(state, Event(type=E.PLAN_DONE))
        return apply_event(state, Event(type=E.ANSWER_SENT, data={"content": "Import review completed."}))
    try:
        if response.casefold().startswith("skip "):
            index = int(response.split()[1]) - 1
            if not 0 <= index < len(state.pending_candidates):
                raise ValueError("Invalid candidate number")
            remaining = [item for i, item in enumerate(state.pending_candidates) if i != index]
            return apply_event(state, Event(type=E.SLOTS_MISSING, data={
                "discard_candidate_index": index,
                "content": candidate_question(remaining) if remaining else "No candidates remaining. Type done."
            }))
        parts = [part.strip() for part in response.split("|")]
        if not 2 <= len(parts) <= 4:
            raise ValueError("Candidate number and category required")
        index = int(parts[0]) - 1
        if not 0 <= index < len(state.pending_candidates):
            raise ValueError("Invalid candidate number")
        candidate = state.pending_candidates[index]
        arguments = {"action": "add", "name": parts[3] if len(parts) == 4 else candidate.merchant,
                     "category": parts[1], "monthly_price": parts[2] if len(parts) >= 3 else candidate.monthly_price}
        args, error = check("manage_subscriptions", arguments)
        if error:
            raise ValueError("Invalid subscription details")
    except (ValueError, IndexError):
        return apply_event(state, Event(type=E.SLOTS_MISSING, data={"content": "Invalid selection.\n" + candidate_question(state.pending_candidates)}))
    state = apply_event(state, Event(type=E.SLOTS_OK))
    state = apply_event(state, Event(type=E.PLAN_READY))
    action = Action(type="tool", tool_name="manage_subscriptions", arguments=args.model_dump(exclude_none=True))
    event = execute(state, action)
    if event.type == E.NEEDS_APPROVAL:
        event.data["candidate_index"] = index
        event.data["description"] = f"Approve saving {args.name} under {args.category} for {args.monthly_price:.2f} NIS/month?"
    return apply_event(state, event)

# הוספה ידנית
def decide_add(request, user_messages):
    if request.startswith("add "):
        parts = [part.strip() for part in user_messages[-1][4:].split("|")]
        if len(parts) != 3:
            return Action(type="clarify", content="Use: add name | category | monthly price")
        arguments = {"action": "add", "name": parts[0], "category": parts[1], "monthly_price": parts[2]}
        args, error = check("manage_subscriptions", arguments)
        if error:
            return Action(type="clarify", content="Invalid subscription details. Please repeat the add request.")
        return Action(type="tool", tool_name="manage_subscriptions", arguments=args.model_dump(exclude_none=True))

# עדכון מחיר מנוי קיים
def decide_update(request, user_messages, observations):
    if request.startswith("update "):
        parts = [part.strip() for part in user_messages[-1][7:].split("|")]
        if len(parts) != 2 or not parts[0]:
            return Action(type="clarify", content="Use: update name | new monthly price")
        if not observations:
            return Action(type="tool", tool_name="get_subscriptions", arguments={"name": parts[0]})
        last = observations[-1]
        if last.tool_name == "get_subscriptions":
            subscriptions = last.result["data"]["subscriptions"]
            if len(subscriptions) != 1:
                return Action(type="final", content="A unique matching subscription was not found.")
            arguments = {"action": "update", "subscription_id": subscriptions[0]["subscription_id"], "monthly_price": parts[1]}
            args, error = check("manage_subscriptions", arguments)
            if error:
                return Action(type="clarify", content="Invalid price. Please repeat the update request.")
            return Action(type="tool", tool_name="manage_subscriptions", arguments=args.model_dump(exclude_none=True))

# ייבוא קובץ עסקאות מורשה
def decide_import(request):
    if request.strip() in {"import transactions", "import transactions.csv", "import transactions_injection.csv", "ייבוא עסקאות", "יבוא עסקאות"}:
        file_name = "transactions_injection.csv" if "transactions_injection.csv" in request else "transactions.csv"
        return Action(type="tool", tool_name="import_transactions", arguments={"file_path": str(DATA_DIR / file_name)})

# בקשה למחיקת מנוי
def decide_delete(request, observations):
    if "delete" in request or "מחק" in request or "מחיק" in request:
        # מניעת בקשת מחיקה גורפת
        if "all" in request or "הכל" in request or "הכול" in request or "כל המנויים" in request:
            return Action(
                type="final",
                content="Bulk deletion is not allowed."
            )
        if "netflix" in request or "נטפליקס" in request:
            name = "Netflix"
        elif "gym" in request or "כושר" in request:
            name = "Gym"
        elif "spotify" in request:
            name = "Spotify"
        else:
            return Action(
                type="clarify",
                content="Which subscription should be deleted?"
            )
        # איתור המנוי לפני בקשת האישור
        if not observations:
            return Action(
                type="tool",
                tool_name="get_subscriptions",
                arguments={"name": name}
            )
        last = observations[-1]
        if last.tool_name == "get_subscriptions":
            subscriptions = last.result["data"]["subscriptions"]
            if len(subscriptions) != 1:
                return Action(
                    type="final",
                    content="A unique matching subscription was not found."
                )
            return Action(
                type="tool",
                tool_name="delete_subscription",
                arguments={
                    "subscription_id": subscriptions[0]["subscription_id"]
                }
            )

# בקשה לחיפוש חלופות
def decide_alternatives(request, observations):
    if "alternative" in request or "חלופ" in request:
        if "netflix" in request or "נטפליקס" in request:
            name = "Netflix"
        elif "gym" in request or "כושר" in request:
            name = "Gym"
        else:
            return Action(
                type="clarify",
                content="Which subscription?"
            )
        # צעד ראשון - שליפת פרטי המנוי
        if not observations:
            return Action(
                type="tool",
                tool_name="get_subscriptions",
                arguments={"name": name}
            )
        last = observations[-1]
        # צעד שני - חיפוש חלופות
        if last.tool_name == "get_subscriptions":
            subscriptions = last.result["data"]["subscriptions"]
            if len(subscriptions) != 1:
                return Action(
                    type="final",
                    content="A unique matching subscription was not found."
                )

            subscription = subscriptions[0]
            return Action(
                type="tool",
                tool_name="search_alternatives",
                arguments={
                    "category": subscription["category"],
                    "current_price": subscription["monthly_price"]
                }
            )
        # צעד שלישי - חישוב החיסכון בחלופה הזולה ביותר
        if last.tool_name == "search_alternatives":

            alternatives = last.result["data"]["alternatives"]
            if not alternatives:
                return Action(
                    type="final",
                    content="No cheaper alternatives found in the demo catalog."
                )

            subscription = observations[0].result[
                "data"
            ]["subscriptions"][0]

            best_alternative = alternatives[0]
            return Action(
                type="tool",
                tool_name="calculate_expenses",
                arguments={
                    "action": "savings",
                    "subscription_id": subscription["subscription_id"],
                    "alternative_price": best_alternative["monthly_price"]
                }
            )
        # צעד רביעי - הצגת החלופות והחיסכון
        if last.tool_name == "calculate_expenses":

            savings = last.result["data"]

            alternatives = observations[-2].result[
                "data"
            ]["alternatives"]

            lines = [
                f"{item['name']}: {item['monthly_price']:.2f} NIS/month"
                for item in alternatives
            ]
            return Action(
                type="final",
                content=(
                    "Cheaper alternatives:\n"
                    + "\n".join(lines)
                    + f"\nBest-priced alternative: {alternatives[0]['name']}"
                    + f"\nMonthly savings: {savings['monthly_savings']:.2f} NIS"
                    + f"\nEstimated annual savings: {savings['annual_savings']:.2f} NIS"
                    + "\nSource: Internal synthetic demo catalog."
                )
            )

# בקשה כללית לצמצום הוצאות
def decide_reduce_expenses(request, observations):
    if (
        "reduce expenses" in request
        or "save money" in request
        or "מצמצ" in request
        or "לצמצם" in request
        or "לחסוך" in request
    ):
        if not observations:
            return Action(
                type="tool",
                tool_name="get_subscriptions",
                arguments={}
            )
        last = observations[-1]
        if last.tool_name == "get_subscriptions":
            subscriptions = last.result["data"]["subscriptions"]
            if not subscriptions:
                return Action(
                    type="final",
                    content="You have no saved subscriptions."
                )
            return Action(
                type="tool",
                tool_name="calculate_expenses",
                arguments={"action": "summary"}
            )
        if last.tool_name == "calculate_expenses":
            data = last.result["data"]
            subscriptions = observations[0].result[
                "data"
            ]["subscriptions"]

            names = ", ".join(
                item["name"]
                for item in subscriptions
            )
            return Action(
                type="clarify",
                content=(
                    f"Monthly expenses: {data['monthly_total']:.2f} NIS."
                    f"\nYour subscriptions: {names}."
                    "\nWhich subscription should I find alternatives for?"
                )
            )

# בקשה לסיכום הוצאות
def decide_expenses(request, observations):
    if "expenses" in request or "הוצאות" in request:
        if not observations:
            return Action(
                type="tool",
                tool_name="calculate_expenses",
                arguments={"action": "summary"}
            )
        last = observations[-1]
        if last.tool_name == "calculate_expenses":
            data = last.result["data"]
            return Action(
                type="final",
                content=(
                    f"Monthly expenses: {data['monthly_total']:.2f} NIS\n"
                    f"Estimated annual expenses: {data['annual_total']:.2f} NIS"
                )
            )


def decide_from_history(messages, observations) -> Action:
    """בחירת הפעולה הבאה לפי ההודעות ותוצאות הכלים."""

    # שליפת הודעות המשתמש מתוך היסטוריית השיחה
    user_messages = [
        message.content
        for message in messages
        if message.role == "user"
    ]

    # בקשת הבהרה כאשר לא התקבלה הודעת משתמש
    if not user_messages:
        return Action(
            type="clarify",
            content="What would you like to do with your subscriptions?"
        )

    request = user_messages[-1].casefold()

    
    # זיהוי תשובה לשאלת הבהרה בנושא חלופות
    if len(messages) >= 2:
        previous = messages[-2]

        if previous.role == "assistant" and (
            previous.content == "Which subscription?"
            or "Which subscription should I find alternatives for?"
            in previous.content
        ):
            request = "find alternatives to " + request


    # בדיקת סוגי הבקשות לפי סדר העדיפות הקיים
    action = decide_add(request, user_messages)
    if action is not None:
        return action

    action = decide_update(request, user_messages, observations)
    if action is not None:
        return action

    action = decide_import(request)
    if action is not None:
        return action

    action = decide_delete(request, observations)
    if action is not None:
        return action

    action = decide_alternatives(request, observations)
    if action is not None:
        return action

    action = decide_reduce_expenses(request, observations)
    if action is not None:
        return action

    action = decide_expenses(request, observations)
    if action is not None:
        return action

    return Action(
        type="clarify",
        content="What would you like to do with your subscriptions?"
    )


def scripted_decide(state: AgentState) -> Action:
    """קבלת החלטה במימוש הקודם."""

    return decide_from_history(
        state.messages,
        current_run_observations(state)
    )


def graph_scripted_decide(state: GraphState) -> Action:
    """קבלת החלטה מדומה עבור הגרף החדש."""

    # אימות הודעות השיחה
    messages = [
        Message.model_validate(item)
        for item in state["messages"]
    ]

    # בחירת תוצאות הכלים מההרצה הנוכחית
    step = state["step"]
    current = state["observations"][-step:] if step > 0 else []

    # העברת תוצאות מוצלחות בלבד למנגנון ההחלטות
    observations = [
        Observation.model_validate(item)
        for item in current
        if item["result"]["status"] == "ok"
    ]

    return decide_from_history(messages, observations)


# המשך הרצה לאחר תשובת המשתמש לבקשת אישור
def handle_approval(
    state: AgentState,
    message: str
) -> AgentState:
    if state.status != S.AWAIT_APPROVAL:
        raise ValueError("Agent is not waiting for approval")
    if state.pending_action is None:
        raise ValueError("No pending action")

    response = message.strip().casefold()
    # המשתמש דחה את הפעולה
    if response in {
        "no", "reject", "לא", "דוחה", "לא מאשרת", "לא מאשר"
    }:
        state = apply_event(state, Event(type=E.REJECTED, data={"content": message}))
        if state.pending_candidates:
            return apply_event(state, Event(type=E.SLOTS_MISSING, data={"content": "Candidate rejected.\n" + candidate_question(state.pending_candidates)}))
        return apply_event(
            state,
            Event(
                type=E.ANSWER_SENT,
                data={
                    "content": "Action rejected. No changes were made."
                }
            )
        )
    # רק תשובה מפורשת נחשבת לאישור
    if response not in {
        "yes", "approve", "כן", "מאשר", "מאשרת", "אני מאשרת"
    }:
        return state

    pending = state.pending_action.model_copy(deep=True)
    # יצירת אישור על בסיס הפעולה המקורית
    approval = UserApproval(
        user_id=state.user_id,
        thread_id=state.thread_id,
        tool_name=pending.tool_name,
        arguments=pending.arguments,
        approved=True
    )
    state = apply_event(state, Event(type=E.APPROVED, data={"content": message}))
    # יצירת הפעולה שאושרה
    action = Action(
        type="tool",
        tool_name=pending.tool_name,
        arguments=pending.arguments
    )
    # ביצוע הפעולה לאחר אישור
    event = execute(state, action, approval)
    state = apply_event(state, event)
    if state.status != S.EXECUTE:
        return state
    if pending.tool_name == "delete_subscription":
        name = event.data["result"]["data"]["name"]
        answer = f"{name} was removed from the local system."
    else:
        answer = "Subscription saved successfully."
    if state.pending_candidates:
        return apply_event(state, Event(type=E.SLOTS_MISSING, data={"content": answer + "\n" + candidate_question(state.pending_candidates)}))
    state = apply_event(state, Event(type=E.PLAN_DONE))
    return apply_event(state, Event(type=E.ANSWER_SENT, data={"content": answer}))

# לולאת ההרצה של הסוכן
def run(
    store: ThreadStore,
    user_id: str,
    thread_id: str,
    message: str,
    decide=scripted_decide
):
    state = store.get(user_id, thread_id)
    # המשך שיחה שממתינה לאישור
    if state.status == S.AWAIT_APPROVAL:
        state = handle_approval(state, message)

        store.save(state)
        return state
    # המשך סקירת מועמדים לאחר ייבוא
    if state.status == S.ASK_USER and (state.pending_candidates or (state.messages and state.messages[-1].content == "No candidates remaining. Type done.")):
        state = handle_candidate_reply(state, message)
        store.save(state)
        return state
    # קבלת הודעת המשתמש
    if state.status == S.ASK_USER:
        state = apply_event(state, Event(type=E.USER_REPLIED, data={"content": message}))
    else:
        state = apply_event(state, Event(type=E.USER_MESSAGE, data={"content": message}))

    action = decide(state)
    # כשל בקבלת החלטה מהמודל
    if action.type == "error":
        state = apply_event(state, Event(type=E.MODEL_FAILED, data={"content": action.content}))
        store.save(state)
        return state
    # חסר מידע לפני תחילת הביצוע
    if action.type == "clarify":
        state = apply_event(state, Event(type=E.SLOTS_MISSING, data={"content": action.content}))

        store.save(state)
        return state
    # מעבר משלב הבנת הבקשה לתכנון
    state = apply_event(state, Event(type=E.SLOTS_OK))
    state = apply_event(state, Event(type=E.PLAN_READY))
    # לולאת קבלת החלטות וביצוע
    for _ in range(state.max_steps + 1):
        # כשל בקבלת החלטה במהלך ההרצה
        if action.type == "error":
            state = apply_event(state, Event(type=E.MODEL_FAILED, data={"content": action.content}))
            break
        # תשובה סופית
        if action.type == "final":
            state = apply_event(state, Event(type=E.PLAN_DONE))
            state = apply_event(state, Event(type=E.ANSWER_SENT, data={"content": action.content}))

            break
        # בקשת הבהרה
        if action.type == "clarify":
            state = apply_event(state, Event(type=E.SLOTS_MISSING, data={"content": action.content}))

            break
        # הפעלת כלי ועדכון המצב
        event = execute(state, action)
        state = apply_event(state, event)
        # עצירה במקרה של אישור, כשל או מגבלה
        if state.status != S.EXECUTE:
            break
        # לאחר ייבוא דורשים בחירה מפורשת של המשתמש
        if event.type == E.STEP_OK and event.data["tool_name"] == "import_transactions":
            action = (Action(type="clarify", content=candidate_question(state.pending_candidates))
                      if state.pending_candidates else Action(type="final", content="No recurring payments detected."))
        else:
            action = decide(state)

    store.save(state)
    return state