import sqlite3

import database


def _create_test_quiz(tmp_path, monkeypatch):
    db_path = tmp_path / "cyberbear.sqlite3"
    monkeypatch.setenv("CYBERBEAR_DB_PATH", str(db_path))
    database.initialize_database()
    questions = [
        {
            "question_text": f"Question {number}",
            "explanation": f"Explanation {number}",
            "options": [
                (f"Option {option}", option == 1) for option in range(1, 5)
            ],
        }
        for number in range(1, 6)
    ]
    database.save_quiz(
        "2026-12-30", "Test course", "plan.pdf", questions, "test-model", "v1"
    )
    return database.get_todays_quiz("2026-12-30")


def test_initialize_database_creates_tables_and_can_run_twice(tmp_path, monkeypatch):
    # Startup may initialize an existing database; doing it twice should be safe.
    db_path = tmp_path / "cyberbear.sqlite3"
    monkeypatch.setenv("CYBERBEAR_DB_PATH", str(db_path))

    database.initialize_database()
    database.initialize_database()

    with sqlite3.connect(db_path) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }

    assert {"quizzes", "questions", "question_options", "answers"} <= tables


def test_saved_quiz_can_be_loaded_with_its_questions_and_options(
    tmp_path, monkeypatch
):
    # Saving then loading a quiz should preserve its questions and answer options.
    quiz = _create_test_quiz(tmp_path, monkeypatch)

    assert quiz["course_name"] == "Test course"
    assert len(quiz["questions"]) == 5
    assert quiz["questions"][0]["question_text"] == "Question 1"
    assert len(quiz["questions"][0]["options"]) == 4
    assert sum(option["is_correct"] for option in quiz["questions"][0]["options"]) == 1


def test_recording_same_answer_twice_does_not_duplicate_xp(tmp_path, monkeypatch):
    # A player's answer is unique per question, so retrying it must not add XP again.
    quiz = _create_test_quiz(tmp_path, monkeypatch)
    question_id = quiz["questions"][0]["id"]

    first_award = database.record_answer(question_id, "player-1", 1, True, 10)
    retry_award = database.record_answer(question_id, "player-1", 2, False, 0)
    leaderboard = database.get_leaderboard()

    assert first_award == 10
    assert retry_award == 10
    assert leaderboard == [
        {
            "discord_user_id": "player-1",
            "total_xp": 10,
            "answers_count": 1,
            "correct_answers": 1,
        }
    ]


def test_leaderboard_totals_and_order_follow_recorded_xp(tmp_path, monkeypatch):
    # Players with more total XP should appear first with their counts summarized.
    quiz = _create_test_quiz(tmp_path, monkeypatch)
    question_ids = [question["id"] for question in quiz["questions"]]

    database.record_answer(question_ids[0], "player-a", 1, True, 10)
    database.record_answer(question_ids[1], "player-a", 1, True, 10)
    database.record_answer(question_ids[2], "player-b", 1, True, 10)

    assert database.get_leaderboard() == [
        {
            "discord_user_id": "player-a",
            "total_xp": 20,
            "answers_count": 2,
            "correct_answers": 2,
        },
        {
            "discord_user_id": "player-b",
            "total_xp": 10,
            "answers_count": 1,
            "correct_answers": 1,
        },
    ]


def test_perfect_quiz_bonus_is_awarded_only_once(tmp_path, monkeypatch):
    # A fully correct quiz earns one bonus; retrying the award must not add it again.
    quiz = _create_test_quiz(tmp_path, monkeypatch)
    question_ids = [question["id"] for question in quiz["questions"]]
    for question_id in question_ids:
        database.record_answer(question_id, "player-1", 1, True, 10)

    first_award = database.award_perfect_quiz_bonus(
        question_ids, "player-1", base_xp=10, bonus_xp=5
    )
    second_award = database.award_perfect_quiz_bonus(
        question_ids, "player-1", base_xp=10, bonus_xp=5
    )

    assert first_award is True
    assert second_award is False
    assert database.get_leaderboard()[0]["total_xp"] == 55
