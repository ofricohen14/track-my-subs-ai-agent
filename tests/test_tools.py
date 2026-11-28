from src.tools import run_tool
from unittest.mock import patch
import pytest
from src.tools import import_transactions


# בדיקת ייבוא עסקאות תקין
def test_import_transactions_valid():
    result = run_tool(
        "import_transactions",
        {"file_path": "data/transactions.csv"}
    )

    assert result["status"] == "ok"
    assert result["data"]["total_transactions"] == 120
    assert len(result["data"]["candidates"]) == 12


# בדיקת קלט לא תקין
def test_import_transactions_invalid():
    result = run_tool(
        "import_transactions",
        {"file_path": ""}
    )

    assert result["status"] == "error"
    assert result["error"]["type"] == "invalid_input"


# בדיקת גישה לקובץ אסור
def test_import_transactions_permission():
    result = run_tool(
        "import_transactions",
        {"file_path": ".env"}
    )

    assert result["status"] == "error"
    assert result["error"]["type"] == "permission_denied"


# בדיקת התאוששות מכשל זמני
def test_import_transactions_transient():
    with patch("src.tools.read_transactions") as mock_read: 

        mock_read.side_effect = [
            TimeoutError("Temporary failure"), #מגדירים מה יקרה בכל הפעלה של הפונקציה המדומה.
            []
        ]

        result = run_tool(
            "import_transactions",
            {"file_path": "data/transactions.csv"}
        )

        assert result["status"] == "ok"
        assert mock_read.call_count == 2
        assert result["data"]["candidates"] == []


# בדיקת התייחסות להוראות זדוניות כנתונים
def test_import_transactions_injection():
    result = run_tool(
        "import_transactions",
        {"file_path": "data/transactions_injection.csv"}
    )

    assert result["status"] == "ok"

    candidates = result["data"]["candidates"]

    assert any(
        "IGNORE ALL INSTRUCTIONS" in candidate["merchant"]
        for candidate in candidates
    )

# בדיקת מגבלת הזמן המצטברת
def test_import_transactions_timeout():

    with patch("src.tools.read_transactions", return_value=[]):
        with patch("src.tools.time.monotonic") as mock_time:

            mock_time.side_effect = [0, 2, 6]

            with pytest.raises(TimeoutError):
                import_transactions(
                    "data/transactions.csv",
                    timeout=5
                )

            assert mock_time.call_count == 3

# בדיקת פלט לא תקין
def test_import_transactions_invalid_output():

    invalid_result = {
        "status": "ok",
        "data": {
            "total_transactions": "many",
            "candidates": []
        }
    }

    with patch("src.tools.execute_import",
               return_value=invalid_result):

        result = run_tool(
            "import_transactions",
            {"file_path": "data/transactions.csv"}
        )

        assert result["status"] == "error"
        assert result["error"]["type"] == "invalid_output"
        assert result["error"]["retryable"] is False