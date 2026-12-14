"""Secret Santa game logic. All storage goes through db.py."""
from dataclasses import dataclass
import random

import db
from messages import Language


@dataclass
class User:
    id: int | None = None                        # row id in the user table
    session_id: int | None = None
    chat_id: int | None = None                   # group chat the game belongs to
    user_id: int | None = None                   # Telegram user id (= private chat id)
    username: str = ""
    language_code: str = Language.SANTA
    secret_santa_for_user_id: int | None = None  # row id of the receiver


@dataclass
class SantaMapping:
    giver: User
    receiver: User


class LastSantaIsLastRecieverException(Exception):
    pass


class RegisterResult:
    OK = "OK"
    INVALID_TOKEN = "INVALID_TOKEN"
    ALREADY_REGISTERED = "ALREADY_REGISTERED"


def _row_to_user(row) -> User:
    return User(
        id=row["id"],
        session_id=row["session_id"],
        chat_id=row["chat_id"],
        user_id=row["user_id"],
        username=row["username"],
        language_code=row["language_code"],
        secret_santa_for_user_id=row["secret_santa_for_user_id"],
    )


class SecretSantaModel:

    def __init__(self, conn):
        self.conn = conn

    # --- sessions -----------------------------------------------------------

    def start_session(self, chat_id: int) -> str | None:
        """Starts a session for the chat. Returns the token, or None if one is already active."""
        result = db.create_session(self.conn, chat_id)
        return None if result is None else result[1]

    def has_active_session(self, chat_id: int) -> bool:
        return db.find_waiting_session_by_chat(self.conn, chat_id) is not None

    def stop_session(self, chat_id: int) -> bool:
        """Cancels the active session of the chat. Returns False if there was none."""
        session = db.find_waiting_session_by_chat(self.conn, chat_id)
        if session is None:
            return False
        db.set_session_status(self.conn, session["id"], db.CANCELLED)
        return True

    # --- participants -------------------------------------------------------

    def register(self, token: str, user_id: int, username: str) -> str:
        """Adds a Telegram user to the session with this token. Returns a RegisterResult."""
        session = db.find_waiting_session_by_token(self.conn, token)
        if session is None:
            return RegisterResult.INVALID_TOKEN
        if db.find_waiting_registration(self.conn, user_id) is not None:
            return RegisterResult.ALREADY_REGISTERED
        db.add_user(self.conn, session["id"], session["chat_id"], user_id, username)
        return RegisterResult.OK

    def get_registration(self, user_id: int) -> User | None:
        row = db.find_waiting_registration(self.conn, user_id)
        return None if row is None else _row_to_user(row)

    def participants(self, chat_id: int) -> list[User]:
        session = db.find_waiting_session_by_chat(self.conn, chat_id)
        if session is None:
            return []
        return [_row_to_user(row) for row in db.list_users(self.conn, session["id"])]

    def rename(self, user_id: int, new_name: str) -> bool:
        user = self.get_registration(user_id)
        if user is None:
            return False
        db.rename_user(self.conn, user.id, new_name)
        return True

    def set_language(self, user_id: int, language_code: str) -> bool:
        user = self.get_registration(user_id)
        if user is None:
            return False
        db.set_language(self.conn, user.id, language_code)
        return True

    def leave(self, user_id: int) -> bool:
        user = self.get_registration(user_id)
        if user is None:
            return False
        db.delete_user(self.conn, user.id)
        return True

    # --- assignment ---------------------------------------------------------

    def assign(self, chat_id: int) -> list[SantaMapping] | None:
        """Runs the draw for the chat's session and saves it.

        Returns None if the chat has no active session. The caller must check
        that there are at least 2 participants first.
        """
        session = db.find_waiting_session_by_chat(self.conn, chat_id)
        if session is None:
            return None

        users = [_row_to_user(row) for row in db.list_users(self.conn, session["id"])]
        mappings = SecretSantaModel.assign_santas(users)
        db.finish_session(
            self.conn,
            session["id"],
            [(m.giver.id, m.receiver.id) for m in mappings],
        )
        return mappings

    @staticmethod
    def assign_santas(users: list[User]) -> list[SantaMapping]:
        """Retries until a valid draw is found."""
        while True:
            try:
                return SecretSantaModel._try_map_santas_to_recievers(users)
            except LastSantaIsLastRecieverException:
                continue

    @staticmethod
    def _try_map_santas_to_recievers(users):
        """Tries to map santas to recievers. Raises LastSantaIsLastRecieverException if fails."""

        santas = users.copy()
        recievers = users.copy()

        random.shuffle(santas)
        random.shuffle(recievers)

        santa_mappings = []

        for santa in santas:
            reciever = SecretSantaModel._try_assign_santa(santa, recievers)
            santa_mappings.append(SantaMapping(giver=santa, receiver=reciever))

        return santa_mappings

    @staticmethod
    def _try_assign_santa(santa, recievers):
        """Chooses a reciever and removes it from the list. Raises LastSantaIsLastRecieverException if only reciever is santa himself."""

        # Compare Telegram user ids: chat_id is the group chat and is shared by everyone.
        if len(recievers) == 1 and recievers[0].user_id == santa.user_id:
            raise LastSantaIsLastRecieverException()

        while True:
            potential_reciever = random.choice(recievers)

            if potential_reciever.user_id != santa.user_id:
                recievers.remove(potential_reciever)
                return potential_reciever
