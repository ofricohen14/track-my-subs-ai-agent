
from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.memory import InMemorySaver
from src.graph_state import GraphState
from src.agent import graph_scripted_decide, parse_candidate_reply
from src.tools import check, err, run_tool
from langgraph.types import interrupt
from src.state import UserApproval
import os
from src.llm import llm_decide
from src.agent import Action

def start_node(state: GraphState) -> dict:
    """הכנת מצב הסוכן בתחילת ההרצה."""

    return {
        "status": "CLASSIFY",
        "trace": ["start_node"]
    }



def decide_node(state: GraphState) -> dict:
    """קבלת החלטה בהתאם למצב ההרצה של הסוכן."""

    # בחירת מצב ההרצה
    mode = os.getenv("AGENT_MODE", "mock").strip().lower()

    # קבלת החלטה באמצעות מודל השפה
    if mode == "llm":
        action = llm_decide(state)

    # קבלת החלטה באמצעות המנגנון המדומה
    elif mode == "mock":
        action = graph_scripted_decide(state)

    # טיפול במצב הרצה לא תקין
    else:
        action = Action(
            type="error",
            content="Invalid agent mode."
        )

    # שמירת ההחלטה במצב הגרף
    return {
        "action": action.model_dump(mode="json"),
        "trace": ["decide_node"]
    }


def route_action(state: GraphState) -> str:
    """בחירת המסלול לפי סוג הפעולה."""

    action = state["action"]

    if action is None:
        return "error"

    return action["type"]


def detect_graph_loop(state: GraphState) -> bool:
    """זיהוי חזרה על אותה פעולה ללא התקדמות."""

    action = state["action"]

    # שליפת תוצאות הכלים מהמשימה הנוכחית
    step = state["step"]

    if step < 3:
        return False

    observations = state["observations"][-step:]

    # בדיקת שלוש ההפעלות האחרונות
    recent = observations[-3:]

    if len(recent) < 3:
        return False

    for observation in recent:

        # כשל בכלי אינו נחשב לפעולה מוצלחת חוזרת
        if observation["result"]["status"] != "ok":
            return False

        # בדיקה האם מדובר באותו כלי
        if observation["tool_name"] != action["tool_name"]:
            return False

        # בדיקה האם הפרמטרים זהים
        if observation["arguments"] != action["arguments"]:
            return False

    return True



def validate_node(state: GraphState) -> dict:
    """בדיקת הפעולה שנבחרה לפני הפעלת כלי."""

    action = state["action"]

    # בדיקה שנותר תקציב להפעלת כלי נוסף
    if state["step"] >= state["max_steps"]:
        return {
            "status": "STOPPED_BUDGET",
            "event": "BUDGET_EXHAUSTED",
            "trace": ["validate_node"]
        }

    # אימות שם הכלי והפרמטרים שהתקבלו
    args, error = check(
        action["tool_name"],
        action["arguments"]
    )

    # עצירת הפעולה במקרה של קלט לא תקין
    if error is not None:
        return {
            "status": "FAILED",
            "event": "STEP_FAILED",
            "action": {
                "type": "error",
                "tool_name": None,
                "arguments": {},
                "content": err(error[0], error[1])["error"]["message"]
            },
            "trace": ["validate_node"]
        }

    # שמירת הפרמטרים לאחר אימות
    arguments = args.model_dump(
        mode="json",
        exclude_none=True
    )

    validated_action = {
        **action,
        "arguments": arguments
    }

    # בדיקת חזרה מיותרת על אותה פעולה
    if detect_graph_loop({
        **state,
        "action": validated_action
    }):
        return {
            "status": "STOPPED_LOOP",
            "event": "LOOP_DETECTED",
            "trace": ["validate_node"]
        }

    # בדיקה האם הפעולה דורשת אישור משתמש
    if action["tool_name"] in {
        "manage_subscriptions",
        "delete_subscription"
    }:
        return {
            "action": validated_action,
            "status": "AWAIT_APPROVAL",
            "event": "NEEDS_APPROVAL",
            "trace": ["validate_node"]
        }

    # הפעולה תקינה וניתן להתקדם לביצוע
    return {
        "action": validated_action,
        "status": "EXECUTE",
        "event": "PLAN_READY",
        "trace": ["validate_node"]
    }


def remove_reviewed_candidate(state: GraphState) -> list:
    """הסרת מועמד שטופל מרשימת המועמדים."""

    pending = state.get("pending_action")

    if pending is None:
        return state["pending_candidates"]

    index = pending.get("candidate_index")

    # החזרת רשימה ללא המועמד שטופל
    return [
        item
        for i, item in enumerate(state["pending_candidates"])
        if i != index
    ]


def execute_node(state: GraphState) -> dict:
    """הפעלת כלי ושמירת תוצאת הביצוע."""

    action = state["action"]

    # בדיקה שהפעולה מוכנה לביצוע
    if state["status"] != "EXECUTE":
        raise ValueError("Action is not ready for execution")

    # בדיקת תקציב הצעדים
    if state["step"] >= state["max_steps"]:
        return {
            "status": "STOPPED_BUDGET",
            "event": "BUDGET_EXHAUSTED",
            "trace": ["execute_node"]
        }

    # הגדרת אישור עבור פעולות כתיבה
    approval = None

    if action["tool_name"] in {
        "manage_subscriptions",
        "delete_subscription"
    }:

        if state.get("approval") is None:
            return {
                "status": "AWAIT_APPROVAL",
                "event": "NEEDS_APPROVAL",
                "trace": ["execute_node"]
            }

        approval = UserApproval.model_validate(
            state["approval"]
        )

    # הפעלת הכלי
    result = run_tool(
        action["tool_name"],
        action["arguments"],
        retries=0,
        user_id=state["user_id"],
        thread_id=state["thread_id"],
        approval=approval
    )

    # הגדלת מונה הצעדים
    step = state["step"] + 1

    # תיעוד תוצאת הכלי
    observation = {
        "step": step,
        "tool_name": action["tool_name"],
        "arguments": action["arguments"],
        "result": result
    }

    # הכנת עדכון למצב הגרף
    updates = {
        "step": step,
        "observations": [observation],
        "approval": None,
        "trace": ["execute_node"]
    }

    # טיפול בהפעלה מוצלחת
    if result["status"] == "ok":
        updates["event"] = "STEP_OK"
        updates["retry_count"] = 0

        # טיפול בתוצאות ייבוא עסקאות
        if action["tool_name"] == "import_transactions":

            candidates = result["data"]["candidates"]

            updates["pending_candidates"] = candidates
            updates["pending_action"] = None

            if candidates:
                updates["event"] = "CANDIDATES_FOUND"
                updates["status"] = "ASK_USER"

            else:
                updates["event"] = "PLAN_DONE"
                updates["action"] = {
                    "type": "final",
                    "tool_name": None,
                    "arguments": {},
                    "content": "No recurring payments were detected."
                }

        # טיפול בפעולת כתיבה שאושרה
        elif approval is not None:

            pending = state.get("pending_action")

            # המשך סקירת מועמדים לאחר הוספה מוצלחת
            if pending is not None and "candidate_index" in pending:

                updates["pending_candidates"] = remove_reviewed_candidate(state)
                updates["pending_action"] = None
                updates["event"] = "CANDIDATES_FOUND"
                updates["status"] = "ASK_USER"
                updates["messages"] = [
                    {
                        "role": "assistant",
                        "content": "Subscription saved successfully."
                    }
                ]

            # סיום פעולת כתיבה רגילה
            else:
                updates["event"] = "PLAN_DONE"
                updates["action"] = {
                    "type": "final",
                    "tool_name": None,
                    "arguments": {},
                    "content": "Subscription action completed successfully."
                }

    # טיפול בכשל בהפעלת הכלי
    else:
        error = result["error"]

        can_retry = (
            approval is None
            and error.get("retryable", False)
            and state["retry_count"] < state["max_retries"]
        )

        # ניסיון חוזר כאשר נותר תקציב
        if can_retry and step < state["max_steps"]:
            updates["event"] = "STEP_RETRY"
            updates["status"] = "EXECUTE"
            updates["retry_count"] = state["retry_count"] + 1

        # עצירה כאשר נגמר התקציב
        elif can_retry and step >= state["max_steps"]:
            updates["event"] = "BUDGET_EXHAUSTED"
            updates["status"] = "STOPPED_BUDGET"

        # עצירה כאשר לא ניתן לנסות שוב
        else:
            updates["event"] = "STEP_FAILED"
            updates["status"] = "FAILED"

    return updates

def clarify_node(state: GraphState) -> dict:
    """בקשת מידע חסר מהמשתמש וחידוש ההרצה."""

    # שליפת שאלת ההבהרה
    question = state["action"]["content"]

    # עצירת ההרצה עד לקבלת תשובה תקינה
    answer = interrupt(question)

    while not isinstance(answer, str) or not answer.strip():
        answer = interrupt("Please provide a valid answer.")

    # שמירת שאלת הסוכן ותשובת המשתמש
    return {
        "messages": [
            {
                "role": "assistant",
                "content": question
            },
            {
                "role": "user",
                "content": answer.strip()
            }
        ],
        "status": "CLASSIFY",
        "event": "USER_REPLIED",
        "trace": ["clarify_node"]
    }


def candidate_node(state: GraphState) -> dict:
    """הצגת מועמדים וקבלת בחירת המשתמש."""

    candidates = state["pending_candidates"]

    # הכנת רשימת המועמדים להצגה
    lines = [
        f"{i + 1}. {item['merchant']} - "
        f"{float(item['monthly_price']):.2f} NIS/month"
        for i, item in enumerate(candidates)
    ]

    if candidates:
        question = (
            "Detected recurring payments:\n"
            + "\n".join(lines)
            + "\nChoose a candidate and provide its category."
            + "\nFormat: number | category"
            + "\nOptional editing: number | category | price | name"
            + "\nTo reject a candidate: skip number"
            + "\nTo finish: done"
        )
    else:
        question = "No candidates remaining. Type done."

    # עצירת ההרצה עד לקבלת בחירת המשתמש
    answer = interrupt(question)

    # ניתוח הבחירה
    if isinstance(answer, str):
        choice = parse_candidate_reply(candidates, answer)
    else:
        choice = {"type": "invalid"}

    # תיעוד השיחה
    updates = {
        "messages": [
            {"role": "assistant", "content": question},
            {"role": "user", "content": str(answer)}
        ],
        "trace": ["candidate_node"]
    }

    # סיום סקירת המועמדים
    if choice["type"] == "done":
        updates["pending_candidates"] = []
        updates["pending_action"] = None
        updates["event"] = "PLAN_DONE"
        updates["status"] = "RESPOND"
        updates["action"] = {
            "type": "final",
            "tool_name": None,
            "arguments": {},
            "content": "Import review completed."
        }

    # דילוג על מועמד
    elif choice["type"] == "skip":
        updates["pending_candidates"] = [
            item for i, item in enumerate(candidates)
            if i != choice["index"]
        ]
        updates["event"] = "SLOTS_MISSING"
        updates["status"] = "ASK_USER"

    # בחירת מועמד להוספה
    elif choice["type"] == "select":
        updates["pending_action"] = {
            "candidate_index": choice["index"]
        }
        updates["action"] = {
            "type": "tool",
            "tool_name": "manage_subscriptions",
            "arguments": choice["arguments"],
            "content": None
        }
        updates["event"] = "SLOTS_OK"
        updates["status"] = "PLAN"

    # טיפול בבחירה לא תקינה
    else:
        updates["messages"].append({
            "role": "assistant",
            "content": "Invalid selection. Please try again."
        })
        updates["event"] = "SLOTS_MISSING"
        updates["status"] = "ASK_USER"

    return updates


def approval_node(state: GraphState) -> dict:
    """בקשת אישור מפורש מהמשתמש לפני פעולת כתיבה."""

    action = state["action"]

    # הכנת פרטי הפעולה לאישור
    request = {
        "question": "Do you approve this action?",
        "tool_name": action["tool_name"],
        "arguments": action["arguments"]
    }

    # עצירת ההרצה עד לקבלת תשובה
    answer = interrupt(request)

    approved = {
        "yes", "approve", "כן",
        "מאשר", "מאשרת", "אני מאשרת"
    }

    rejected = {
        "no", "reject", "לא",
        "דוחה", "לא מאשרת", "לא מאשר"
    }

    # המתנה לתשובה מפורשת
    while (
        not isinstance(answer, str)
        or answer.strip().casefold() not in approved | rejected
    ):
        answer = interrupt({
            **request,
            "question": "Please explicitly approve or reject."
        })

    decision = answer.strip().casefold()

    # יצירת אישור המקושר לפעולה ולמשתמש
    if decision in approved:
        approval = UserApproval(
            user_id=state["user_id"],
            thread_id=state["thread_id"],
            tool_name=action["tool_name"],
            arguments=action["arguments"],
            approved=True
        )

        return {
            "approval": approval.model_dump(mode="json"),
            "status": "EXECUTE",
            "event": "APPROVED",
            "trace": ["approval_node"]
        }

    # טיפול בדחיית מועמד מתוך רשימת הייבוא
    pending = state.get("pending_action")

    if pending is not None and "candidate_index" in pending:
        return {
            "status": "ASK_USER",
            "event": "CANDIDATES_FOUND",
            "pending_candidates": remove_reviewed_candidate(state),
            "pending_action": None,
            "approval": None,
            "messages": [
                {
                    "role": "assistant",
                    "content": "Candidate rejected by the user."
                }
            ],
            "trace": ["approval_node"]
        }

    # טיפול בדחיית פעולה רגילה
    return {
        "status": "DONE",
        "event": "REJECTED",
        "pending_action": None,
        "approval": None,
        "messages": [
            {
                "role": "assistant",
                "content": "Action cancelled by the user."
            }
        ],
        "trace": ["approval_node"]
    }


def respond_node(state: GraphState) -> dict:
    """שמירת התשובה הסופית וסיום המשימה."""

    # שליפת תוכן התשובה מההחלטה האחרונה
    content = state["action"]["content"]

    # יצירת הודעה מטעם הסוכן
    message = {
        "role": "assistant",
        "content": content
    }

    # שמירת התשובה ועדכון מצב ההרצה
    return {
        "messages": [message],
        "status": "DONE",
        "event": "ANSWER_SENT",
        "pending_action": None,
        "pending_candidates": [],
        "trace": ["respond_node"]
    }


def stop_node(state: GraphState) -> dict:
    """סיום מבוקר בעקבות חריגה מתקציב או זיהוי לולאה."""

    # בדיקת סיבת העצירה
    if state["event"] == "BUDGET_EXHAUSTED":
        content = (
            "Step limit reached. "
            "Please try a simpler request."
        )

    elif state["event"] == "LOOP_DETECTED":
        content = (
            "Repeated tool calls detected. "
            "The request was stopped."
        )

    else:
        content = "The request was stopped."

    # תיעוד העצירה וניקוי אישור פעיל
    return {
        "approval": None,
        "pending_action": None,
        "messages": [
            {
                "role": "assistant",
                "content": content
            }
        ],
        "trace": ["stop_node"]
    }


def failed_node(state: GraphState) -> dict:
    """סיום מבוקר של ההרצה במקרה של כשל."""

    content = "Unable to complete the request."

    action = state.get("action")

    # טיפול בשגיאה שהתקבלה בשלב קבלת ההחלטות או האימות
    if action and action["type"] == "error":
        content = action["content"]

    # טיפול בכשל בהפעלת כלי
    elif state["step"] > 0 and state["observations"]:
        last_result = state["observations"][-1]["result"]

        if last_result["status"] == "error":
            content = last_result["error"]["message"]

    # תיעוד הכשל ושמירת הודעה למשתמש
    return {
        "status": "FAILED",
        "event": "STEP_FAILED",
        "approval": None,
        "messages": [
            {
                "role": "assistant",
                "content": content
            }
        ],
        "trace": ["failed_node"]
    }




def route_validation(state: GraphState) -> str:
    """בחירת המשך המסלול לאחר אימות הפעולה."""

    return state["event"]


def route_execution(state: GraphState) -> str:
    """בחירת המשך המסלול בהתאם לתוצאת הכלי."""

    return state["event"]

def route_candidate(state: GraphState) -> str:
    """בחירת המשך המסלול לאחר טיפול במועמד."""

    return state["event"]



def build_graph(checkpointer=None):
    """בניית הגרף והגדרת מסלולי ההרצה."""

    builder = StateGraph(GraphState)

    # רישום הצמתים
    builder.add_node("start_node", start_node)
    builder.add_node("decide_node", decide_node)
    builder.add_node("validate_node", validate_node)
    builder.add_node("execute_node", execute_node)
    builder.add_node("clarify_node", clarify_node)
    builder.add_node("candidate_node", candidate_node)
    builder.add_node("approval_node", approval_node)
    builder.add_node("respond_node", respond_node)
    builder.add_node("failed_node", failed_node)
    builder.add_node("stop_node", stop_node)

    # התחלת ההרצה
    builder.add_edge(START, "start_node")
    builder.add_edge("start_node", "decide_node")

    # ניתוב לפי סוג הפעולה
    builder.add_conditional_edges(
        "decide_node",
        route_action,
        {
            "tool": "validate_node",
            "clarify": "clarify_node",
            "final": "respond_node",
            "error": "failed_node"
        }
    )

    # ניתוב בהתאם לתוצאות האימות
    builder.add_conditional_edges(
        "validate_node",
        route_validation,
        {
            "PLAN_READY": "execute_node",
            "STEP_FAILED": "failed_node",
            "NEEDS_APPROVAL": "approval_node",
            "BUDGET_EXHAUSTED": "stop_node",
            "LOOP_DETECTED": "stop_node"
        }
    )

    # ניתוב בהתאם לתוצאת הפעלת הכלי
    builder.add_conditional_edges(
        "execute_node",
        route_execution,
        {
            "STEP_OK": "decide_node",
            "STEP_RETRY": "execute_node",
            "STEP_FAILED": "failed_node",
            "NEEDS_APPROVAL": "approval_node",
            "BUDGET_EXHAUSTED": "stop_node",
            "PLAN_DONE": "respond_node",
            "CANDIDATES_FOUND": "candidate_node"
        }
    )

    # ניתוב בהתאם לבחירת המועמד
    builder.add_conditional_edges(
        "candidate_node",
        route_candidate,
        {
            "SLOTS_OK": "validate_node",
            "SLOTS_MISSING": "candidate_node",
            "PLAN_DONE": "respond_node"
        }
    )

    # ניתוב בהתאם להחלטת המשתמש
    builder.add_conditional_edges(
        "approval_node",
        route_execution,
        {
            "APPROVED": "execute_node",
            "REJECTED": END,
            "CANDIDATES_FOUND": "candidate_node"
        }
    )

    # המשך לאחר קבלת הבהרה
    builder.add_edge("clarify_node", "decide_node")

    # סיום ההרצה
    builder.add_edge("respond_node", END)
    builder.add_edge("failed_node", END)
    builder.add_edge("stop_node", END)

    return builder.compile(checkpointer=checkpointer)
