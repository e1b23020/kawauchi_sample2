
import os
import discord
from dotenv import load_dotenv
from datetime import timezone, timedelta

# .envファイルを読み込む
load_dotenv()
# 連携用変数
window = None
# アプリ終了中かどうか（再接続と終了を区別する）
shutting_down = False
# 再同期による切断中かどうか
reconnecting = False

# Discordの設定
def get_int_env(name):
    # .envの値を数値IDとして読み込む（DiscordのIDはint、os.getenvはstrを返すため変換が必要）
    value = os.getenv(name, "").strip()
    return int(value) if value.isdigit() else None


TOKEN = os.getenv("DISCORD_BOT_TOKEN")
TEAM_CHANNEL_ID = get_int_env("DISCORD_TEAM_CHANNEL_ID")
PERSONAL_CHANNEL_ID = get_int_env("DISCORD_PERSONAL_CHANNEL_ID")

# ポップアウトに表示するメッセージの送信者（ユーザID）
ALLOWED_USER_IDS = {
    user_id
    for user_id in (get_int_env("ADMIN_ID"), get_int_env("NANO_ID"))
    if user_id is not None
}

# メッセージ受信の設定
intents = discord.Intents.default()
intents.message_content = True

# 現在のクライアント（discord.Client は一度 close() すると再利用できないため、接続ごとに作り直す）
client = None


def notify_status(status):
    # GUIに接続状態を通知する
    if window is not None:
        window.connection_status_changed.emit(status)


async def on_ready():
    print(f"ログインしました: {client.user}")
    print("メッセージの受信を待っています...")
    notify_status("connected")


async def on_resumed():
    # 一時的な切断から復帰したとき
    print("Discordへの接続が再開されました")
    notify_status("connected")


async def on_disconnect():
    # Discordとの接続が切れたとき（discord.pyが自動で再接続を試みる）
    print("Discordから切断されました。")
    notify_status("connecting")


async def on_message(message):
    # 自分自身の投稿は無視
    if message.author == client.user:
        return

    # 指定したチャンネル以外は無視
    if message.channel.id != TEAM_CHANNEL_ID and message.channel.id != PERSONAL_CHANNEL_ID:
        return

    # 個人用チャンネルでは ADMIN_ID / NANO_ID 以外のユーザのメッセージは無視
    if message.channel.id == PERSONAL_CHANNEL_ID and message.author.id not in ALLOWED_USER_IDS:
        return

    JST = timezone(timedelta(hours=9))

    created_at_jst = message.created_at.astimezone(JST)

    if message.channel.id == TEAM_CHANNEL_ID:
        message_type = "team"
    elif message.channel.id == PERSONAL_CHANNEL_ID:
        message_type = "personal"
    else:
        return

    window.message_received.emit(# 送信用に渡すデータ
        message.content,
        created_at_jst.strftime("%Y-%m-%d %H:%M:%S"),
        message_type
    )


def create_client():
    # 新しいクライアントを作り、イベントを登録する
    new_client = discord.Client(intents=intents)
    for handler in (on_ready, on_resumed, on_disconnect, on_message):
        new_client.event(handler)
    return new_client


async def send_message(messgae):
    if client is None:
        print("Discordに接続されていません")
        return

    channel = client.get_channel(PERSONAL_CHANNEL_ID)

    if channel is None:
        print("チャンネルが見つかりません")
        return

    await channel.send(messgae)

#client.run(TOKEN)
async def start_bot(gui):
    global window, client, reconnecting
    window = gui
    # 再同期で切断された場合は、新しいクライアントでもう一度接続する
    while not shutting_down:
        reconnecting = False
        client = create_client()
        notify_status("connecting")
        try:
            await client.start(TOKEN)
        except Exception:
            # 自分で切断したときに出る終了時のエラーは無視する
            if not (shutting_down or reconnecting):
                raise

async def reconnect_bot():
    # 再同期：いったん切断して start_bot のループで接続し直す
    global reconnecting
    if client is None or client.is_closed() or shutting_down:
        return
    print("Discordに再接続します...")
    reconnecting = True
    notify_status("connecting")
    await client.close()

async def close_bot():
    global shutting_down
    shutting_down = True
    if client is not None:
        await client.close()
