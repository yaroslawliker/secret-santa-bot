import unittest

import db
from messages import Language
from model import (LastSantaIsLastRecieverException, RegisterResult,
                   SecretSantaModel, User)


def make_user(i: int) -> User:
    return User(id=i, session_id=1, chat_id=-100, user_id=i * 10, username=f"U{i}")


class TestAlgorithm(unittest.TestCase):

    def test_try_assign_santa(self):
        u2 = make_user(2)
        u3 = make_user(3)
        recievers = [u2, u3]

        reciever = SecretSantaModel._try_assign_santa(u2, recievers)

        self.assertEqual(reciever, u3)
        self.assertEqual(recievers, [u2])

    def test_try_assign_santa_bad_try(self):
        u1 = make_user(1)
        recievers = [u1]

        with self.assertRaises(LastSantaIsLastRecieverException):
            SecretSantaModel._try_assign_santa(u1, recievers)

        self.assertEqual(recievers, [u1])

    def test_try_map_santas_to_recievers(self):
        users_init = [make_user(i) for i in range(1, 7)]
        users = users_init.copy()

        # Retry on the rare failed draw, like assign_santas does
        for _ in range(100):
            try:
                santa_mappings = SecretSantaModel._try_map_santas_to_recievers(users)
                break
            except LastSantaIsLastRecieverException:
                users = users_init.copy()
        else:
            self.fail("No valid draw found in 100 tries")

        self.assertEqual(len(santa_mappings), 6)
        self.assertEqual(users_init, users)
        for mapping in santa_mappings:
            self.assertNotEqual(mapping.giver.user_id, mapping.receiver.user_id)

    def test_assign_santas(self):
        users = [make_user(i) for i in range(1, 6)]

        santa_mappings = SecretSantaModel.assign_santas(users)

        givers = [m.giver for m in santa_mappings]
        receivers = [m.receiver for m in santa_mappings]
        for user in users:
            self.assertIn(user, givers)
            self.assertIn(user, receivers)
        for mapping in santa_mappings:
            self.assertNotEqual(mapping.giver.user_id, mapping.receiver.user_id)

    def test_same_group_chat_does_not_block_assignment(self):
        # Everyone shares one group chat_id; assignment must still work.
        users = [User(id=i, session_id=1, chat_id=-100, user_id=i, username=f"U{i}")
                 for i in range(1, 4)]

        santa_mappings = SecretSantaModel.assign_santas(users)

        self.assertEqual(len(santa_mappings), 3)


class TestModelWithDb(unittest.TestCase):

    def setUp(self):
        self.conn = db.connect(":memory:")
        self.model = SecretSantaModel(self.conn)

    def tearDown(self):
        self.conn.close()

    def test_start_session_returns_token(self):
        token = self.model.start_session(-100)

        self.assertIsNotNone(token)
        self.assertEqual(len(token), 6)
        self.assertIsNone(self.model.start_session(-100))

    def test_register_flow(self):
        token = self.model.start_session(-100)

        self.assertEqual(self.model.register(token, 1, "Alice"), RegisterResult.OK)
        self.assertEqual(self.model.register(token, 1, "Alice"), RegisterResult.ALREADY_REGISTERED)
        self.assertEqual(self.model.register("000000", 2, "Bob"), RegisterResult.INVALID_TOKEN)

    def test_user_cannot_join_two_active_sessions(self):
        token1 = self.model.start_session(-100)
        token2 = self.model.start_session(-200)

        self.assertEqual(self.model.register(token1, 1, "Alice"), RegisterResult.OK)
        self.assertEqual(self.model.register(token2, 1, "Alice"), RegisterResult.ALREADY_REGISTERED)

    def test_stop_then_start_new_session(self):
        self.model.start_session(-100)

        self.assertTrue(self.model.stop_session(-100))
        self.assertFalse(self.model.stop_session(-100))
        self.assertIsNotNone(self.model.start_session(-100))

    def test_stopped_token_is_invalid(self):
        token = self.model.start_session(-100)
        self.model.stop_session(-100)

        self.assertEqual(self.model.register(token, 1, "Alice"), RegisterResult.INVALID_TOKEN)

    def test_rename(self):
        token = self.model.start_session(-100)
        self.model.register(token, 1, "Alice")

        self.assertTrue(self.model.rename(1, "Ann"))
        self.assertEqual([u.username for u in self.model.participants(-100)], ["Ann"])
        self.assertFalse(self.model.rename(99, "Nobody"))

    def test_leave(self):
        token = self.model.start_session(-100)
        self.model.register(token, 1, "Alice")

        self.assertTrue(self.model.leave(1))
        self.assertEqual(self.model.participants(-100), [])
        self.assertFalse(self.model.leave(1))

    def test_set_language(self):
        token = self.model.start_session(-100)
        self.model.register(token, 1, "Alice")

        self.assertTrue(self.model.set_language(1, Language.SANTA_SUCKS))
        self.assertEqual(self.model.get_registration(1).language_code, Language.SANTA_SUCKS)

    def test_assign_without_session_returns_none(self):
        self.assertIsNone(self.model.assign(-100))

    def test_assign_saves_pairs_and_finishes(self):
        token = self.model.start_session(-100)
        for uid, name in [(1, "Alice"), (2, "Bob"), (3, "Charlie")]:
            self.model.register(token, uid, name)

        mappings = self.model.assign(-100)

        self.assertEqual(len(mappings), 3)
        for mapping in mappings:
            self.assertNotEqual(mapping.giver.user_id, mapping.receiver.user_id)

        users = self.model.participants(-100)  # session is FINISHED: nothing active
        self.assertEqual(users, [])
        self.assertFalse(self.model.has_active_session(-100))

        saved = self.conn.execute(
            "SELECT secret_santa_for_user_id FROM user").fetchall()
        self.assertTrue(all(row[0] is not None for row in saved))
        status = self.conn.execute("SELECT status FROM session").fetchone()[0]
        self.assertEqual(status, db.FINISHED)


if __name__ == "__main__":
    unittest.main()