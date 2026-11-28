from unittest.mock import patch
from google.genai import errors

from src.llm import llm_decide
from src.state import AgentState, Message, ThreadStore, S
from src.agent import run
from src import database


# בדיקת התמודדות עם שירות AI שאינו זמין
def test_llm_server_error(monkeypatch, tmp_path):

    monkeypatch.setattr(database, "DB_PATH", tmp_path / "llm_test.db")
    database.init_db()

    monkeypatch.setenv("GEMINI_API_KEY", "mock-key")
    monkeypatch.setenv("GEMINI_MODEL", "mock-model")

    state = AgentState(
        user_id="DEMO",
        thread_id="T001",
        messages=[
            Message(
                role="user",
                content="Find cheaper alternatives to Netflix"
            )
        ]
    )

    # הדמיית כשל בשרת של Gemini
    with patch("src.llm.genai.Client") as mock_client:

        mock_client.return_value.models.generate_content.side_effect = (
            errors.ServerError(
                503,
                {
                    "error": {
                        "code": 503,
                        "message": "Service unavailable",
                        "status": "UNAVAILABLE"
                    }
                }
            )
        )

        result = llm_decide(state)
        final_state = run(
            ThreadStore(), "DEMO", "T001",
            "Find cheaper alternatives to Netflix",
            decide=llm_decide
        )

    # בדיקה שהסוכן מחזיר הודעה במקום לקרוס
    assert result.type == "error"
    assert "temporarily unavailable" in result.content
    assert final_state.status == S.FAILED
    assert "temporarily unavailable" in final_state.messages[-1].content
    assert not final_state.observations
