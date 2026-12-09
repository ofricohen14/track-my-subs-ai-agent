
from langgraph.graph import StateGraph, START, END

from src.graph_state import GraphState


def start_node(state: GraphState) -> dict:
    """הכנת מצב הסוכן בתחילת ההרצה."""

    return {
        "status": "CLASSIFY",
        "trace": ["start_node"]
    }


def build_graph():
    """בניית הגרף והגדרת המעברים בין הצמתים."""

    # יצירת גרף המבוסס על מבנה המצב שהגדרנו
    builder = StateGraph(GraphState)

    # הוספת צומת לגרף
    builder.add_node("start_node", start_node)

    # הגדרת מסלול ההרצה
    builder.add_edge(START, "start_node")
    builder.add_edge("start_node", END)

    # הפיכת הגדרת הגרף לגרף שניתן להריץ
    return builder.compile()
