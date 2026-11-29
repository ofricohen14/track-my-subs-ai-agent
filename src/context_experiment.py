import json
import re
from pathlib import Path

from src.state import (
    AgentState,
    Message,
    build_context,
    context_size
)


# מודל מדומה שמקבל רק את ההקשר
def mock_context_answer(context):

    history = " ".join(
        message["content"]
        for message in context["messages"]
        if message["role"] == "user"
    )
    text = history + " " + context["summary"]

    # חיפוש העובדות רק במידע שהועבר למודל המדומה
    match = re.search(r"Netflix costs (\d+(?:\.\d+)?) NIS", text)
    price = match.group(1) + " NIS" if match else "Unknown"

    preference = context["user_notes"].get("streaming_preference", "Unknown")
    if "without ads" in text:
        preference = "No ads"

    return {
        "netflix_price": price,
        "streaming_preference": preference
    }


# הרצת ניסוי השוואת ההקשר
def run_experiment():

    state = AgentState(
        user_id="DEMO",
        thread_id="CONTEXT_TEST",
        messages=[
            Message(
                role="user",
                content="Netflix costs 69.90 NIS"
            ),
            Message(
                role="assistant",
                content="Understood."
            ),
            Message(
                role="user",
                content="I prefer streaming without ads."
            ),
            Message(
                role="assistant",
                content="Preference noted."
            ),
            Message(
                role="user",
                content="I also have a gym subscription."
            ),
            Message(
                role="assistant",
                content="Understood."
            ),
            Message(
                role="user",
                content="Spotify is another subscription."
            ),
            Message(
                role="assistant",
                content="Understood."
            ),
            Message(
                role="user",
                content=(
                    "How much do I pay for Netflix, "
                    "and what is my streaming preference?"
                )
            )
        ]
    )

    # סיכום ידני של ההודעות הישנות לצורך הניסוי
    state.summary = "Netflix costs 69.90 NIS. User prefers streaming without ads."

    # הדמיית העדפה מהזיכרון המתמשך
    notes = {
        "streaming_preference": "No ads"
    }

    # תשובה נכונה לצורך הערכת התוצאות
    expected = {
        "netflix_price": "69.90 NIS",
        "streaming_preference": "No ads"
    }

    results = []

    # הרצת אותה שאלה בארבעה מצבי הקשר
    for mode in ["full", "last_n", "notes", "summary"]:

        context = build_context(
            state,
            notes,
            mode=mode,
            last_n=4
        )

        size = context_size(context)

        answer = mock_context_answer(context)

        missing_information = [
            key
            for key in expected
            if answer[key] == "Unknown"
        ]

        results.append({
            "mode": mode,
            "model": "mock",
            "message_count": size["message_count"],
            "character_count": size["character_count"],
            "answer": answer,
            "correct": answer == expected,
            "missing_information": missing_information
        })

    # הצגת התוצאות
    print(json.dumps(
        results,
        indent=4,
        ensure_ascii=False
    ))

    # שמירת התוצאות לצורך התיעוד
    output_path = (
        Path(__file__).resolve().parent.parent
        / "docs"
        / "context_comparison.json"
    )

    output_path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    output_path.write_text(
        json.dumps(results, indent=4),
        encoding="utf-8"
    )

    return results


if __name__ == "__main__":
    run_experiment()