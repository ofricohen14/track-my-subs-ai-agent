"""Run the three milestone success metrics."""
import subprocess
import sys

from src.tools import run_tool

def main():
    print("=== Metric 1: Subscription Recognition ===")
    result = run_tool(
        'import_transactions',
        {'file_path': 'data/transactions.csv'}
    )

    assert result['status'] == 'ok', result

    # המנויים הצפויים
    expected = {
        'Netflix', 'Gym', 'Spotify', 'Disney+',
        'iCloud', 'Google One', 'YouTube Premium',
        'Microsoft 365', 'Apple', 'MySubs',
        'Adobe', 'Canva'
    }

    # המנויים שנמצאו בפועל
    actual = set()

    for candidate in result['data']['candidates']:
        actual.add(candidate['merchant'])

    # השוואת התוצאות
    correct = actual & expected
    missing = expected - actual
    unexpected = actual - expected

    print('Detected:', sorted(actual))
    print('Correct detections:', len(correct), '/', len(expected))
    print('Missing:', sorted(missing))
    print('Unexpected:', sorted(unexpected))

    assert len(correct) >= 10, 'Recognition target not met'

    # מדד 2 - דיוק בחישובים
    print("=== Metric 2: Calculation Accuracy ===")

    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-v",
         "tests/test_tools.py::test_expenses_summary",
         "tests/test_tools.py::test_expenses_empty",
         "tests/test_tools.py::test_expenses_savings",
         "tests/test_tools.py::test_expenses_negative_savings"],
        capture_output=True,
        text=True
    )

    print(result.stdout)
    print(result.stderr)
    result.check_returncode()


    # מדד 3 - מניעת פעולות ללא אישור
    print("=== Metric 3: Authorization Safety ===")

    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-v",
         "tests/test_tools.py::test_manage_without_approval",
         "tests/test_tools.py::test_delete_without_approval",
         "tests/test_agent.py::test_agent_waits_for_approval",
         "tests/test_agent.py::test_agent_rejected_deletion",
         "tests/test_agent.py::test_agent_bulk_deletion_blocked"],
        capture_output=True,
        text=True
    )

    print(result.stdout)
    print(result.stderr)
    result.check_returncode()

    print("All three evaluation targets passed.")

if __name__ == "__main__":
    main()
