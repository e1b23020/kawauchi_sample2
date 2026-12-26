"""Copilot Chat の userPromptSubmitted フック。

指定したコマンド（/brainstorm など）でプロンプトが送信されたら、
Discord Webhook に通知を送る。標準ライブラリのみで動く。
"""
import builtins
import json
import os
import sys
import urllib.request
from pathlib import Path

HOOK_DIR = Path(__file__).resolve().parent

# 通知したいコマンドと、Discordに送るメッセージ
TARGET_COMMANDS = {
    "/brainstorm": "ブレインストーミングが開始されました",
    "/plan-issues":"issue分割が開始されました",
    "/prepare-pr": "PR本文作成が開始されました",
    "/review-pr": "PRレビューが開始されました",
}


def load_webhook_url():
    # 環境変数を優先し、なければ .github/hooks/.env から読む
    url = os.environ.get("DISCORD_WEBHOOK_URL")
    if url:
        return url
    env_file = HOOK_DIR / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            key, _, value = line.partition("=")
            if key.strip() == "DISCORD_WEBHOOK_URL":
                return value.strip().strip('"')
    return None


def find_command(prompt):
    text = prompt.strip()
    for command in TARGET_COMMANDS:
        if text == command or text.startswith(command + " ") or text.startswith(command + "\n"):
            return command
    return None


def send_discord(url, content):
    body = json.dumps({"content": content, "username": "Copilot Hook"}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json", "User-Agent": "copilot-hook"},
    )
    urllib.request.urlopen(req, timeout=5)


def main():
    raw = sys.stdin.buffer.read().decode("utf-8", errors="replace")

    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        print("フック入力がJSONではありません", file=sys.stderr)
        return

    prompt = data.get("prompt", "")
    command = find_command(prompt)
    if command is None:
        return

    url = load_webhook_url()
    if not url:
        print("DISCORD_WEBHOOK_URL が設定されていません", file=sys.stderr)
        return

    content = TARGET_COMMANDS[command]
    # コマンドの後ろに書いた内容も送る（動作が決まったら有効にする）
    # detail = prompt.strip()[len(command):].strip()
    # if detail:
    #     content += f"\n> {detail[:300]}"
    try:
        send_discord(url, content)
    except Exception as e:  # 通知失敗でチャットを止めない
        print(f"Discord送信に失敗: {e}", file=sys.stderr)


if __name__ == "__main__":
    main()
    # stdout はフックの出力JSONとして扱われるため、空のオブジェクトを返す
    print("{}")
