"""Secret Santa Bot using Telegram Bot API"""
import os

import telebot

import db
from messages import Language, MessageSanta, MessageSantaSucks
from model import RegisterResult, SecretSantaModel, User


def read_token() -> str:
    """Reads token from the token.txt file in the root"""
    with open("./token.txt", "rt") as file:
        return file.read().strip()


# Initialize bot
TOKEN = read_token()
bot = telebot.TeleBot(TOKEN, threaded=False)

# Storage
DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "santa.db")
conn = db.connect(DB_PATH)
model = SecretSantaModel(conn)

GROUP_CHAT_TYPES = ("supergroup", "channel", "group")


def _args(message) -> list[str]:
    """Arguments after the command: '/register 123456' -> ['123456']"""
    return message.text.split()[1:]


def _messages_for(user: User):
    if user.language_code == Language.SANTA_SUCKS:
        return MessageSantaSucks
    return MessageSanta


def _require_chat_type(message, private: bool) -> bool:
    """Sends a hint and returns False if the command is used in the wrong kind of chat."""
    is_private = message.chat.type == "private"
    if is_private == private:
        return True
    text = MessageSanta.PRIVATE_ONLY if private else MessageSanta.GROUP_ONLY
    bot.send_message(message.chat.id, text)
    return False


@bot.message_handler(commands=['start'])
def start(message):
    """Handles the /start command"""
    if message.chat.type in GROUP_CHAT_TYPES:
        bot.send_message(message.chat.id, MessageSanta.GROUP_CHAT_NOTICE)
    else:
        bot.send_message(message.chat.id, MessageSanta.WELCOME.format(message.from_user.first_name))


@bot.message_handler(commands=['session'])
def session(message):
    """Handles the /session command: starts a game in this group chat"""
    if not _require_chat_type(message, private=False):
        return

    chat_id = message.chat.id
    token = model.start_session(chat_id)
    if token is None:
        bot.send_message(chat_id, MessageSanta.SESSION_ALREADY_ACTIVE)
        return

    bot.send_message(chat_id, MessageSanta.SESSION_STARTED.format(token))
    print(f"[INFO] Session started in chat {chat_id}.")


@bot.message_handler(commands=['stop'])
def stop(message):
    """Handles the /stop command: cancels the game in this group chat"""
    if not _require_chat_type(message, private=False):
        return

    chat_id = message.chat.id
    if model.stop_session(chat_id):
        bot.send_message(chat_id, MessageSanta.SESSION_STOPPED)
        print(f"[INFO] Session in chat {chat_id} cancelled.")
    else:
        bot.send_message(chat_id, MessageSanta.NO_SESSION)


@bot.message_handler(commands=['register'])
def register(message):
    """Handles the /register <token> command (private chat only)"""
    if not _require_chat_type(message, private=True):
        return

    chat_id = message.chat.id
    args = _args(message)
    if not args:
        bot.send_message(chat_id, MessageSanta.REGISTER_USAGE)
        return

    username = message.from_user.first_name
    result = model.register(args[0], user_id=message.from_user.id, username=username)

    if result == RegisterResult.INVALID_TOKEN:
        bot.send_message(chat_id, MessageSanta.INVALID_TOKEN)
    elif result == RegisterResult.ALREADY_REGISTERED:
        bot.send_message(chat_id, MessageSanta.ALREADY_REGISTERED)
    else:
        bot.send_message(chat_id, MessageSanta.REGISTERED.format(username))
        print(f"[INFO] User {username} ({message.from_user.id}) registered for the game.")


@bot.message_handler(commands=['name'])
def change_name(message):
    """Handles the /name command (private chat only)"""
    if not _require_chat_type(message, private=True):
        return

    chat_id = message.chat.id
    args = _args(message)
    if not args:
        bot.send_message(chat_id, MessageSanta.NAME_USAGE)
        return

    new_name = " ".join(args)
    if not model.rename(message.from_user.id, new_name):
        bot.send_message(chat_id, MessageSanta.NOT_REGISTERED)
        return

    bot.send_message(chat_id, MessageSanta.NAME_CHANGED.format(new_name))
    print(f"[INFO] User {message.from_user.id} changed name to {new_name}.")


@bot.message_handler(commands=['participants'])
def participants(message):
    """Handles the /participants command (group chat only)"""
    if not _require_chat_type(message, private=False):
        return

    chat_id = message.chat.id
    users = model.participants(chat_id)
    if not users:
        bot.send_message(chat_id, MessageSanta.NO_SESSION)
        return

    msg = "Учасники гри:\n"
    for user in users:
        msg += "\n- " + user.username
    bot.send_message(chat_id, msg)


@bot.message_handler(commands=['leave'])
def leave(message):
    """Handles the /leave command (private chat only)"""
    if not _require_chat_type(message, private=True):
        return

    chat_id = message.chat.id
    user = model.get_registration(message.from_user.id)
    if user is None:
        bot.send_message(chat_id, MessageSanta.NOT_REGISTERED)
        return

    model.leave(message.from_user.id)
    bot.send_message(chat_id, _messages_for(user).LEFT)
    print(f"[INFO] User {user.username} ({message.from_user.id}) left the game.")


@bot.message_handler(commands=['santa_sucks'])
def santa_sucks(message):
    """Handles the /santa_sucks command (private chat only)"""
    if not _require_chat_type(message, private=True):
        return

    chat_id = message.chat.id
    if not model.set_language(message.from_user.id, Language.SANTA_SUCKS):
        bot.send_message(chat_id, MessageSanta.NOT_REGISTERED)
        return

    bot.send_message(chat_id, MessageSanta.SANTA_SUCKS_ON)
    print(f"[INFO] User {message.from_user.id} switched to SANTA_SUCKS mode.")


@bot.message_handler(commands=['assign'])
def assign(message):
    """Handles the /assign command (group chat only)"""
    if not _require_chat_type(message, private=False):
        return

    chat_id = message.chat.id
    if not model.has_active_session(chat_id):
        bot.send_message(chat_id, MessageSanta.NO_SESSION)
        return

    if len(model.participants(chat_id)) < 2:
        bot.send_message(chat_id, MessageSanta.NOT_ENOUGH_PLAYERS)
        return

    bot.send_message(chat_id, MessageSanta.ASSIGN_START)

    santa_mappings = model.assign(chat_id)

    for mapping in santa_mappings:
        giver: User = mapping.giver
        receiver: User = mapping.receiver
        # In a private chat the chat id equals the Telegram user id.
        bot.send_message(
            giver.user_id,
            _messages_for(giver).ASSIGNMENT.format(giver.username, receiver.username),
        )

    bot.send_message(chat_id, MessageSanta.ASSIGN_DONE)
    generate_result_file(santa_mappings)


def generate_result_file(santa_mappings: list) -> str:
    """Generates a text file with the Santa assignments and returns the file path"""

    file_path = "secret_results.txt"
    with open(file_path, "w", encoding="utf-8") as file:
        for mapping in santa_mappings:
            giver: User = mapping.giver
            receiver: User = mapping.receiver
            file.write(f"{giver.username} -> {receiver.username}\n")
    return file_path


# Start polling
bot.infinity_polling()