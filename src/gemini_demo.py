"""Run the real Gemini demonstration with a temporary database."""
from tempfile import TemporaryDirectory
from pathlib import Path
from src import database
from src.agent import run
from src.state import ThreadStore, S
from src.llm import llm_decide


def main():
    # יצירת מסד נתונים זמני
    with TemporaryDirectory() as folder:
        database.DB_PATH = Path(folder) / 'demo.db'
        database.init_db()

        # הוספת מנוי לדוגמה
        database.add_subscription('DEMO', 'Netflix', 'Streaming', 6990)

        # הפעלת הסוכן באמצעות Gemini
        state = run(
            ThreadStore(),
            'DEMO',
            'REAL_DEMO',
            'Find cheaper alternatives to Netflix',
            decide=llm_decide
        )

        # הצגת תוצאות הכלים
        for observation in state.observations:
            print(observation.model_dump_json(indent=2))

        # הצגת התשובה ומצב הסיום
        print('Final status:', state.status.value)
        print('Last message:', state.messages[-1].content)

        # איסוף הכלים שפעלו בהצלחה
        successful_tools = set()

        for observation in state.observations:
            if observation.result.get('status') == 'ok':
                successful_tools.add(observation.tool_name)

        # הכלים הנדרשים להשלמת המשימה
        required = {
            'get_subscriptions',
            'search_alternatives',
            'calculate_expenses'
        }

        # בדיקת השלמת המשימה
        if state.status == S.DONE and required <= successful_tools:
            print('Required tool calls completed. Review the final answer for correctness.')
        else:
            print('Real Gemini scenario NOT fully verified. Review the output.')

if __name__ == "__main__":
    main()
