from unittest.mock import patch
from google.genai import errors

from src.llm import llm_decide
from src.state import AgentState, Message


# בדיקת התמודדות עם שירות AI שאינו זמין
def test_llm_server_error(monkeypatch):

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

    # בדיקה שהסוכן מחזיר הודעה במקום לקרוס
    assert result.type == "final"
    assert "temporarily unavailable" in result.content