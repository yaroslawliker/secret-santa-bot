import sqlite3
import unittest

import db


class TestDb(unittest.TestCase):

    def setUp(self):
        self.conn = db.connect(":memory:")

    def tearDown(self):
        self.conn.close()

    def test_tables_created(self):
        tables = {row[0] for row in self.conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'")}
        self.assertIn("session", tables)
        self.assertIn("user", tables)

    def test_create_session_returns_six_digit_token(self):
        session_id, token = db.create_session(self.conn, chat_id=-100)

        self.assertEqual(len(token), 6)
        self.assertTrue(token.isdigit())
        row = db.find_waiting_session_by_token(self.conn, token)
        self.assertEqual(row["id"], session_id)
        self.assertEqual(row["chat_id"], -100)
        self.assertEqual(row["status"], db.WAITING)

    def test_only_one_waiting_session_per_chat(self):
        self.assertIsNotNone(db.create_session(self.conn, chat_id=-100))
        self.assertIsNone(db.create_session(self.conn, chat_id=-100))

    def test_other_chat_can_start_its_own_session(self):
        self.assertIsNotNone(db.create_session(self.conn, chat_id=-100))
        self.assertIsNotNone(db.create_session(self.conn, chat_id=-200))

    def test_cancelled_session_allows_new_one(self):
        session_id, _ = db.create_session(self.conn, chat_id=-100)
        db.set_session_status(self.conn, session_id, db.CANCELLED)

        self.assertIsNotNone(db.create_session(self.conn, chat_id=-100))

    def test_cancelled_token_is_not_found(self):
        session_id, token = db.create_session(self.conn, chat_id=-100)
        db.set_session_status(self.conn, session_id, db.CANCELLED)

        self.assertIsNone(db.find_waiting_session_by_token(self.conn, token))

    def test_add_and_list_users(self):
        session_id, _ = db.create_session(self.conn, chat_id=-100)
        db.add_user(self.conn, session_id, -100, user_id=1, username="Alice")
        db.add_user(self.conn, session_id, -100, user_id=2, username="Bob")

        names = [row["username"] for row in db.list_users(self.conn, session_id)]
        self.assertEqual(names, ["Alice", "Bob"])

    def test_same_user_twice_in_session_rejected(self):
        session_id, _ = db.create_session(self.conn, chat_id=-100)
        db.add_user(self.conn, session_id, -100, user_id=1, username="Alice")

        with self.assertRaises(sqlite3.IntegrityError):
            db.add_user(self.conn, session_id, -100, user_id=1, username="Alice")

    def test_find_waiting_registration(self):
        session_id, _ = db.create_session(self.conn, chat_id=-100)
        row_id = db.add_user(self.conn, session_id, -100, user_id=1, username="Alice")

        row = db.find_waiting_registration(self.conn, user_id=1)
        self.assertEqual(row["id"], row_id)

        self.assertIsNone(db.find_waiting_registration(self.conn, user_id=99))

    def test_registration_in_finished_session_not_found(self):
        session_id, _ = db.create_session(self.conn, chat_id=-100)
        db.add_user(self.conn, session_id, -100, user_id=1, username="Alice")
        db.set_session_status(self.conn, session_id, db.FINISHED)

        self.assertIsNone(db.find_waiting_registration(self.conn, user_id=1))

    def test_rename_user(self):
        session_id, _ = db.create_session(self.conn, chat_id=-100)
        row_id = db.add_user(self.conn, session_id, -100, user_id=1, username="Alice")

        db.rename_user(self.conn, row_id, "Alicia")

        self.assertEqual(db.list_users(self.conn, session_id)[0]["username"], "Alicia")

    def test_set_language(self):
        session_id, _ = db.create_session(self.conn, chat_id=-100)
        row_id = db.add_user(self.conn, session_id, -100, user_id=1, username="Alice")

        db.set_language(self.conn, row_id, "santa_sucks")

        self.assertEqual(db.list_users(self.conn, session_id)[0]["language_code"], "santa_sucks")

    def test_default_language_is_santa(self):
        session_id, _ = db.create_session(self.conn, chat_id=-100)
        db.add_user(self.conn, session_id, -100, user_id=1, username="Alice")

        self.assertEqual(db.list_users(self.conn, session_id)[0]["language_code"], "santa")

    def test_delete_user(self):
        session_id, _ = db.create_session(self.conn, chat_id=-100)
        row_id = db.add_user(self.conn, session_id, -100, user_id=1, username="Alice")

        db.delete_user(self.conn, row_id)

        self.assertEqual(db.list_users(self.conn, session_id), [])

    def test_finish_session_saves_pairs(self):
        session_id, _ = db.create_session(self.conn, chat_id=-100)
        a = db.add_user(self.conn, session_id, -100, user_id=1, username="Alice")
        b = db.add_user(self.conn, session_id, -100, user_id=2, username="Bob")
        c = db.add_user(self.conn, session_id, -100, user_id=3, username="Charlie")

        db.finish_session(self.conn, session_id, [(a, b), (b, c), (c, a)])

        users = {row["id"]: row for row in db.list_users(self.conn, session_id)}
        self.assertEqual(users[a]["secret_santa_for_user_id"], b)
        self.assertEqual(users[b]["secret_santa_for_user_id"], c)
        self.assertEqual(users[c]["secret_santa_for_user_id"], a)
        status = self.conn.execute(
            "SELECT status FROM session WHERE id = ?", (session_id,)).fetchone()["status"]
        self.assertEqual(status, db.FINISHED)

    def test_receiver_must_exist(self):
        session_id, _ = db.create_session(self.conn, chat_id=-100)
        a = db.add_user(self.conn, session_id, -100, user_id=1, username="Alice")

        with self.assertRaises(sqlite3.IntegrityError):
            db.finish_session(self.conn, session_id, [(a, 999)])

    def test_invalid_status_rejected(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(
                "INSERT INTO session (token, chat_id, created_at, status) "
                "VALUES ('123456', -100, 'now', 'BROKEN')")


if __name__ == "__main__":
    unittest.main()