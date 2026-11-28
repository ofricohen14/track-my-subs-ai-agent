import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from src import database, tools
from src.agent import run
from src.state import ThreadStore


# שמירת תוצאות ההרצה בקובץ
def save_trace(state, filename, attempts=None):

    trace = {
        "decision_mode": "mock",
        "final_status": state.status.value,
        "messages": [
            message.model_dump(mode="json")
            for message in state.messages
        ],
        "steps": [
            observation.model_dump(mode="json")
            for observation in state.observations
        ],
        "search_attempts": attempts
    }

    folder = (
        Path(__file__).resolve().parent.parent
        / "docs"
        / "traces"
    )

    folder.mkdir(parents=True, exist_ok=True)

    path = folder / filename

    path.write_text(
        json.dumps(trace, indent=4, ensure_ascii=False),
        encoding="utf-8"
    )

    print(f"Saved: {path.name}")
    print(f"Status: {state.status.value}")


# הרצת שני התרחישים
def run_experiment():

    # שימוש במסד נתונים זמני
    with TemporaryDirectory() as folder:

        db_path = Path(folder) / "trace.db"

        with patch.object(database, "DB_PATH", db_path):

            database.init_db()

            database.add_subscription(
                "DEMO", "Netflix", "Streaming", 6990
            )

            question = "Find cheaper alternatives to Netflix"

            # תרחיש ראשון - הרצה תקינה
            normal = run(
                ThreadStore(),
                "DEMO",
                "T001",
                question
            )

            save_trace(normal, "normal_run.json")

            # תרחיש שני - הדמיית כשל זמני מתמשך
            with patch.object(
                tools,
                "load_alternatives",
                side_effect=TimeoutError("Simulated timeout")
            ) as mock_load:

                failure = run(
                    ThreadStore(),
                    "DEMO",
                    "T002",
                    question
                )

                save_trace(
                    failure,
                    "transient_failure.json",
                    attempts=mock_load.call_count
                )


if __name__ == "__main__":
    run_experiment()