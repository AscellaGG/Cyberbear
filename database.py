import os
import sqlite3
from pathlib import Path
from quiz_config import QUIZ_QUESTION_COUNT

PROJECT_DIR = Path(__file__).resolve().parent


def get_database_path():
    configured_path = Path(
        os.getenv("CYBERBEAR_DB_PATH", "data/cyberbear-dev.sqlite3")
    )

    if not configured_path.is_absolute():
        configured_path = PROJECT_DIR / configured_path

    configured_path.parent.mkdir(parents=True, exist_ok=True)

    return configured_path


def initialize_database():

    connection = sqlite3.connect(get_database_path())

    try:
        connection.execute("PRAGMA foreign_keys = ON")
        _migrate_questions_constraint(connection)
        connection.executescript(f"""
            CREATE TABLE IF NOT EXISTS quizzes (
                id INTEGER PRIMARY KEY,
                quiz_date TEXT NOT NULL UNIQUE,
                course_name TEXT NOT NULL,
                course_plan_ref TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                generation_model TEXT,
                prompt_version TEXT
            );
            CREATE TABLE IF NOT EXISTS questions (
                id INTEGER PRIMARY KEY,
                quiz_id INTEGER NOT NULL REFERENCES quizzes(id) ON DELETE CASCADE,
                question_number INTEGER NOT NULL CHECK(question_number BETWEEN 1 AND {QUIZ_QUESTION_COUNT}),
                question_text TEXT NOT NULL,
                explanation TEXT NOT NULL,
                UNIQUE (quiz_id, question_number)
            );
            CREATE TABLE IF NOT EXISTS question_options (
                id INTEGER PRIMARY KEY,
                question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
                option_number INTEGER NOT NULL CHECK (option_number BETWEEN 1 AND 4),
                option_text TEXT NOT NULL,
                is_correct INTEGER NOT NULL CHECK (is_correct IN (0, 1)),
                UNIQUE (question_id, option_number)
            );
            CREATE TABLE IF NOT EXISTS answers (
                id INTEGER PRIMARY KEY,
                question_id INTEGER NOT NULL,
                discord_user_id TEXT NOT NULL,
                selected_option_number INTEGER NOT NULL,
                is_correct INTEGER NOT NULL CHECK (is_correct IN (0,1)),
                xp_awarded INTEGER NOT NULL CHECK (xp_awarded >= 0),
                answered_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (question_id, discord_user_id),
                FOREIGN KEY (question_id, selected_option_number)
                    REFERENCES question_options(question_id, option_number)
            );
        """)
        connection.commit()
    finally:
        connection.close()


def _migrate_questions_constraint(connection):
    table_sql = connection.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'questions'"
    ).fetchone()
    option_table = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'question_options'"
    ).fetchone()

    if table_sql is None or option_table is None:
        return

    needs_question_migration = (
        f"BETWEEN 1 AND {QUIZ_QUESTION_COUNT}" not in table_sql[0]
    )
    option_fk_targets = {
        row[2]
        for row in connection.execute("PRAGMA foreign_key_list(question_options)")
    }
    needs_corruption_repair = (
        bool(option_fk_targets) and "questions" not in option_fk_targets
    )

    if not needs_question_migration and not needs_corruption_repair:
        return

    connection.commit()
    connection.execute("PRAGMA foreign_keys = OFF")
    try:
        connection.execute("BEGIN")
        connection.execute(f"""
            CREATE TABLE questions_new (
                id INTEGER PRIMARY KEY,
                quiz_id INTEGER NOT NULL REFERENCES quizzes(id) ON DELETE CASCADE,
                question_number INTEGER NOT NULL CHECK(question_number BETWEEN 1 AND {QUIZ_QUESTION_COUNT}),
                question_text TEXT NOT NULL,
                explanation TEXT NOT NULL,
                UNIQUE (quiz_id, question_number)
            )
        """)
        connection.execute("""
            INSERT INTO questions_new (
                id, quiz_id, question_number, question_text, explanation
            )
            SELECT id, quiz_id, question_number, question_text, explanation
            FROM questions
        """)
        if needs_corruption_repair:
            connection.execute("""
                CREATE TABLE question_options_new (
                    id INTEGER PRIMARY KEY,
                    question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
                    option_number INTEGER NOT NULL CHECK (option_number BETWEEN 1 AND 4),
                    option_text TEXT NOT NULL,
                    is_correct INTEGER NOT NULL CHECK (is_correct IN (0, 1)),
                    UNIQUE (question_id, option_number)
                )
            """)
            connection.execute("""
                INSERT INTO question_options_new (
                    id, question_id, option_number, option_text, is_correct
                )
                SELECT id, question_id, option_number, option_text, is_correct
                FROM question_options
            """)

        connection.execute("""
            DROP TABLE questions
        """)
        connection.execute("ALTER TABLE questions_new RENAME TO questions")

        if needs_corruption_repair:
            connection.execute("DROP TABLE question_options")
            connection.execute(
                "ALTER TABLE question_options_new RENAME TO question_options"
            )

        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.execute("PRAGMA foreign_keys = ON")

def get_options(connection, question_id):
    rows = connection.execute(
        """
        SELECT option_number, option_text, is_correct
        FROM question_options
        WHERE question_id = ?
        ORDER BY option_number
        """,
        (question_id,)
    ).fetchall()

    return [
        {
            "option_number": row[0],
            "option_text": row[1],
            "is_correct": bool(row[2]),
        }
        for row in rows
    ]


def get_questions(connection, quiz_id):
    rows = connection.execute(
        """
        SELECT id, question_number, question_text, explanation
        FROM questions
        WHERE quiz_id = ?
        ORDER BY question_number
        """,
        (quiz_id,)
    ).fetchall()

    return [
        {
            "id": row[0],
            "question_number": row[1],
            "question_text": row[2],
            "explanation": row[3],
            "options": get_options(connection, row[0]),
        }
        for row in rows
    ]


def get_todays_quiz(quiz_date):
    connection = sqlite3.connect(get_database_path())

    try:
        row = connection.execute(
            "SELECT id, quiz_date, course_name, course_plan_ref "
            "FROM quizzes WHERE quiz_date = ?",
            (quiz_date,)
        ).fetchone()

        if row is None:
            return None

        return {
            "id": row[0],
            "quiz_date": row[1],
            "course_name": row[2],
            "course_plan_ref": row[3],
            "questions": get_questions(connection, row[0]),
        }
    finally:
        connection.close()


def record_answer(question_id, discord_user_id, selected_option_number, is_correct, xp_awarded):
    connection = sqlite3.connect(get_database_path())

    try:
        connection.execute("PRAGMA foreign_keys = ON")
        cursor = connection.execute(
            """
            INSERT OR IGNORE INTO answers (
                question_id,
                discord_user_id,
                selected_option_number,
                is_correct,
                xp_awarded
            )
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                question_id,
                str(discord_user_id),
                selected_option_number,
                int(is_correct),
                xp_awarded,
            ),
        )
        connection.commit()
        if cursor.rowcount == 1:
            return xp_awarded

        existing_row = connection.execute(
            """
            SELECT xp_awarded
            FROM answers
            WHERE question_id = ? AND discord_user_id = ?
            """,
            (question_id, str(discord_user_id)),
        ).fetchone()
        return existing_row[0] if existing_row is not None else 0
    finally:
        connection.close()


def award_perfect_quiz_bonus(
    question_ids, discord_user_id, base_xp, bonus_xp
):
    if len(question_ids) != QUIZ_QUESTION_COUNT:
        return False

    connection = sqlite3.connect(get_database_path())

    try:
        connection.execute("PRAGMA foreign_keys = ON")
        placeholders = ", ".join("?" for _ in question_ids)
        rows = connection.execute(
            f"""
            SELECT a.id, a.is_correct, a.xp_awarded
            FROM answers AS a
            JOIN questions AS q ON q.id = a.question_id
            WHERE a.discord_user_id = ?
              AND a.question_id IN ({placeholders})
            ORDER BY q.question_number
            """,
            (str(discord_user_id), *question_ids),
        ).fetchall()

        if len(rows) != len(question_ids) or not all(row[1] for row in rows):
            return False

        # The bonus is added only while all answers still have their base XP.
        if any(row[2] != base_xp for row in rows):
            return False

        last_answer_id = rows[-1][0]
        connection.execute(
            "UPDATE answers SET xp_awarded = xp_awarded + ? WHERE id = ?",
            (bonus_xp, last_answer_id),
        )
        connection.commit()
        return True
    finally:
        connection.close()


def get_leaderboard(start_time=None, limit=10):
    connection = sqlite3.connect(get_database_path())

    try:
        query = """
            SELECT
                discord_user_id,
                SUM(xp_awarded) AS total_xp,
                COUNT(*) AS answers_count,
                SUM(is_correct) AS correct_answers
            FROM answers
        """
        parameters = []

        if start_time is not None:
            query += " WHERE answered_at >= ?"
            parameters.append(start_time)

        query += """
            GROUP BY discord_user_id
            ORDER BY total_xp DESC, correct_answers DESC, discord_user_id ASC
        """

        if limit is not None:
            limit = max(1, min(int(limit), 25))
            query += " LIMIT ?"
            parameters.append(limit)

        rows = connection.execute(query, parameters).fetchall()
        return [
            {
                "discord_user_id": row[0],
                "total_xp": row[1],
                "answers_count": row[2],
                "correct_answers": row[3],
            }
            for row in rows
        ]
    finally:
        connection.close()


def insert_quiz_row(connection, quiz_date, course_name, course_plan_ref, generation_model, prompt_version):
    cursor = connection.execute("""
        INSERT INTO quizzes (quiz_date, course_name, course_plan_ref, generation_model, prompt_version)
        VALUES (?, ?, ?, ?, ?)
    """,
                                (quiz_date, course_name, course_plan_ref,
                                 generation_model, prompt_version)
                                )
    return cursor.lastrowid


def insert_question_row(connection, quiz_id, question_number, question_text, explanation):
    cursor = connection.execute("""
        INSERT INTO questions (quiz_id, question_number, question_text, explanation)
        VALUES (?, ?, ?, ?)
    """,
                                (quiz_id, question_number,
                                 question_text, explanation)
                                )
    return cursor.lastrowid


def insert_option_row(connection, question_id, option_number, option_text, is_correct):
    cursor = connection.execute("""
        INSERT INTO question_options (question_id, option_number, option_text, is_correct)
        VALUES (?, ?, ?, ?)
    """,
                                (question_id, option_number,
                                 option_text, is_correct)
                                )
    return cursor.lastrowid


def insert_question_with_options(connection, quiz_id, question_number, question_text, explanation, options):
    correct_count = sum(is_correct for _, is_correct in options)

    if correct_count != 1:
        raise ValueError("A question must have exactly one correct option")

    if len(options) != 4:
        raise ValueError("A question must have exactly 4 options")

    question_id = insert_question_row(
        connection, quiz_id, question_number, question_text, explanation)

    for option_number, (option_text, is_correct) in enumerate(options, start=1):
        insert_option_row(connection, question_id,
                          option_number, option_text, is_correct)

    return question_id


def save_quiz(quiz_date, course_name, course_plan_ref, questions, generation_model, prompt_version):
    if len(questions) != QUIZ_QUESTION_COUNT:
        raise ValueError(f"Must have exactly {QUIZ_QUESTION_COUNT} questions")

    connection = sqlite3.connect(get_database_path())

    try:
        connection.execute("PRAGMA foreign_keys = ON")

        quiz_id = insert_quiz_row(
            connection, quiz_date, course_name, course_plan_ref, generation_model, prompt_version)

        for question_number, question in enumerate(questions, start=1):
            insert_question_with_options(
                connection,
                quiz_id,
                question_number,
                question["question_text"],
                question["explanation"],
                question["options"]
            )

        connection.commit()
        return quiz_id
    finally:
        connection.close()
