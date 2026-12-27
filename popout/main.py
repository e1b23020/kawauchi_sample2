
import re
import sys
from datetime import datetime

from PySide6.QtCore import Qt,Signal
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QFrame,
    QCheckBox,
)

import asyncio
import qasync
from qasync import QEventLoop
from receiver import start_bot, close_bot, reconnect_bot, send_message


def allow_break_anywhere(text):
    # ファイルパスやURLなど、スペースのない長い英数字・記号の並びは折り返せず横にはみ出すため、
    # 文字の間にゼロ幅スペース（見えない折り返し位置）を入れて、どこでも折り返せるようにする
    return re.sub(
        r"[\x21-\x7e]{16,}",
        lambda m: "\u200b".join(m.group(0)),
        text,
    )


class WrapLabel(QLabel):
    # 折り返し表示用のラベル
    # 上詰め（AlignTop）のレイアウトでは折り返し後の高さが正しく計算されず、
    # 長文の下部が見切れる（縦スクロールも出ない）ため、
    # 現在の幅で必要な高さを最低高さとして設定する
    def resizeEvent(self, event):
        super().resizeEvent(event)
        # heightForWidth は最低高さより小さい値を返さないため、一度リセットしてから計算する
        current = self.minimumHeight()
        self.setMinimumHeight(0)
        needed = self.heightForWidth(self.width())
        self.setMinimumHeight(needed if needed > 0 else current)


class DiscordPopout(QMainWindow):
    # メッセージ受信時のシグナル
    message_received = Signal(str, str, str)  # content, timestamp, message_type
    # 接続状態変化時のシグナル
    connection_status_changed = Signal(str)  # "connecting" / "connected"

    def __init__(self): # 基本画面（下地）
        super().__init__()

        self.setWindowTitle("Discord Popout")
        self.resize(600, 600)
        self.setMinimumSize(320, 350)

        self.messages = []
        self.team_status = {}  # メンバー名 → 現在のフェーズ
        self.notice_card = None  # 見出しなしメッセージのお知らせカード（1枚だけ表示）

        self.setup_ui()
        self.set_connection_status("connecting")
        self.message_received.connect(self.add_message)
        self.connection_status_changed.connect(self.set_connection_status)


    def setup_ui(self): # UIの設定
        central = QWidget()
        self.setCentralWidget(central)

        central.setStyleSheet("""
            QWidget {
                background-color: #17191f;
                color: #eeeeee;
                font-family: "Segoe UI";
            }

            QPushButton {
                background-color: #303540;
                border: none;
                border-radius: 6px;
                padding: 7px 12px;
            }

            QPushButton:hover {
                background-color: #414957;
            }

            QScrollArea {
                border: none;
            }
        """)

        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(12, 12, 12, 12)
        main_layout.setSpacing(10)

        # Header
        header = QHBoxLayout()

        title = QLabel("Discord Popout")
        title.setStyleSheet("font-size: 17px; font-weight: bold;")

        self.connection_label = QLabel("● DEMO MODE")
        self.connection_label.setStyleSheet(
            "color: #e5b454; font-size: 11px;"
        )

        header.addWidget(title)
        header.addStretch()
        header.addWidget(self.connection_label)

        main_layout.addLayout(header)

        # Message area
        # Team area
        team_label = QLabel("チーム用")
        team_label.setStyleSheet(
          "font-size: 14px; font-weight: bold; color: #6da9ff;"
        )
        main_layout.addWidget(team_label)

        self.team_scroll = QScrollArea()
        self.team_scroll.setWidgetResizable(True)
        self.team_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self.team_container = QWidget()
        self.team_layout = QVBoxLayout(self.team_container)
        self.team_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.team_layout.setSpacing(8)

        self.team_scroll.setWidget(self.team_container)
        main_layout.addWidget(self.team_scroll, 1)  # チーム用:個人用 = 1:3 の高さ比


        # Personal area
        personal_header = QHBoxLayout()

        personal_label = QLabel("個人用")
        personal_label.setStyleSheet(
          "font-size: 14px; font-weight: bold; color: #6ed6a0;"
        )

        # 今のフェーズを表示するラベル（受信するまでは「-」）
        self.phase_label = QLabel("フェーズ: -")
        self.phase_label.setStyleSheet(
          "font-size: 12px; color: #e5b454; background-color: #232731;"
          "border-radius: 4px; padding: 2px 8px;"
        )

        personal_header.addWidget(personal_label)
        personal_header.addWidget(self.phase_label)
        personal_header.addStretch()
        main_layout.addLayout(personal_header)

        # 個人用は「やること」「アドバイス」の2ブロックに分ける
        personal_row = QHBoxLayout()
        personal_row.setSpacing(10)

        todo_column, self.todo_layout, self.todo_scroll = self.create_column("やること")
        advice_column, self.advice_layout, self.advice_scroll = self.create_column("アドバイス")

        personal_row.addLayout(todo_column, 1)
        personal_row.addLayout(advice_column, 1)
        main_layout.addLayout(personal_row, 3)

        # Toolbar
        toolbar = QHBoxLayout()

        self.topmost_checkbox = QCheckBox("最前面に固定")
        self.topmost_checkbox.stateChanged.connect(
            self.toggle_topmost
        )

        refresh_button = QPushButton("⟳ 再同期")
        refresh_button.clicked.connect(self.resync)

        send_fin_button = QPushButton("つぎにやること")
        send_fin_button.clicked.connect(
          lambda: self.send_message("つぎにやることを教えて")
        )

        toolbar.addWidget(self.topmost_checkbox)
        toolbar.addStretch()
        toolbar.addWidget(refresh_button)
        toolbar.addWidget(send_fin_button)

        main_layout.addLayout(toolbar)

        # Footer
        footer = QLabel("This software uses PySide6 (Qt for Python) under the LGPLv3 license.")# ライセンス表示
        footer.setStyleSheet(
            "color: #777e8b; font-size: 10px;"
        )

        main_layout.addWidget(footer)

    def create_column(self, title): # 見出し付きのスクロール表示ブロックを作る
        column = QVBoxLayout()
        column.setSpacing(4)

        label = QLabel(title)
        label.setStyleSheet("font-size: 12px; font-weight: bold; color: #a8b0bd;")
        column.addWidget(label)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        # 横スクロールは出さず、長文は折り返して縦スクロールで読む
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        layout.setSpacing(8)

        scroll.setWidget(container)
        column.addWidget(scroll)

        return column, layout, scroll

    @staticmethod
    def split_personal_message(content): # "do" / "advice" の見出し行ごとに振り分け、見出し行は表示しない
        # 1通の中に両方の見出しがあれば、それぞれの欄に表示する
        # 見出し行がない場合は「やること」扱いで全文表示
        # "phase" の見出し行があれば、その下の行を現在のフェーズとして扱う
        sections = {"do": [], "advice": [], "phase": []}
        current = "do"
        for line in content.strip().splitlines():
            label = line.strip().lower()
            if label in ("do", "advice", "phase"):
                current = label
                continue
            sections[current].append(line)
        return {kind: "\n".join(lines).strip() for kind, lines in sections.items()}

    def toggle_topmost(self, state): # 最前面に固定するかどうかを切り替える
        enabled = state == Qt.CheckState.Checked.value

        self.setWindowFlag(
            Qt.WindowType.WindowStaysOnTopHint,
            enabled
        )

        self.show()

    def add_message(self, content, timestamp=None,message_type="team"): # メッセージを追加する

        if timestamp is None:
            timestamp = datetime.now().strftime("%H:%M:%S")

        if message_type == "team":
            # チーム用は「名前:フェーズ」の状況共有。届いた人の行だけ上書きし、他の人の行は残す
            for line in content.strip().splitlines():
                name, sep, phase = line.replace("：", ":").partition(":")  # 全角コロンも許可
                if sep and name.strip():
                    self.team_status[name.strip()] = phase.strip()

            if not self.team_status:
                return

            status_text = "\n".join(
                f"{name}: {phase}" for name, phase in sorted(self.team_status.items())
            )
            self.clear_layout(self.team_layout)
            self.team_layout.addWidget(self.create_card(status_text, f"最終更新 {timestamp}"))
            self.team_scroll.verticalScrollBar().setValue(0)

        elif message_type == "personal":
            # do / advice / phase の見出し行がない（フェーズのルール外の返答など）場合は、
            # 今の表示を消さずに「アドバイス」欄の先頭へお知らせカードを1枚だけ出す
            # 2回目以降は前のお知らせカードだけを差し替える（通常のカードは残す）
            has_header = any(
                line.strip().lower() in ("do", "advice", "phase")
                for line in content.strip().splitlines()
            )
            if not has_header:
                if content.strip():
                    self.remove_notice_card()
                    self.notice_card = self.create_card(content.strip(), timestamp, notice=True)
                    self.advice_layout.insertWidget(0, self.notice_card)
                    self.advice_scroll.verticalScrollBar().setValue(0)
                return

            sections = self.split_personal_message(content)

            # フェーズが含まれているときだけ更新する（ないときは前の表示のまま）
            if sections["phase"]:
                self.phase_label.setText(f"フェーズ: {sections['phase'].splitlines()[0]}")

            # 「アドバイス」欄はリセットする（お知らせカードも一緒に消える）
            self.clear_layout(self.advice_layout)
            self.notice_card = None
            # advice だけのメッセージ（個人チャットでの質問への回答）では「やること」は残す
            if sections["do"] or sections["phase"]:
                self.clear_layout(self.todo_layout)

            # 中身がある欄にだけ表示する
            targets = (
                ("do", self.todo_layout, self.todo_scroll),
                ("advice", self.advice_layout, self.advice_scroll),
            )
            for kind, target_layout, target_scroll in targets:
                if sections[kind]:
                    target_layout.addWidget(self.create_card(sections[kind], timestamp))
                    target_scroll.verticalScrollBar().setValue(0)

    def remove_notice_card(self): # 表示中のお知らせカードがあれば消す
        if self.notice_card is not None:
            self.advice_layout.removeWidget(self.notice_card)
            self.notice_card.deleteLater()
            self.notice_card = None

    def create_card(self, content, timestamp, notice=False): # メッセージ1件分のカードを作る
        card = QFrame()
        # お知らせカード（見出しなしのメッセージ）は左に色線を付けて通常のカードと区別する
        # QLabel も QFrame の一種なので、名前で指定してカード本体にだけ適用する
        border = "border-left: 3px solid #e5b454;" if notice else ""
        card.setObjectName("card")
        card.setStyleSheet(f"""
            QFrame#card {{
                background-color: #232731;
                border-radius: 8px;
                {border}
            }}
            QLabel {{
                background-color: transparent;
            }}
        """)

        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 10, 5, 5)
        layout.setSpacing(2)

        header = QHBoxLayout()

        time_label = QLabel(timestamp)
        time_label.setStyleSheet(
            "color: #777e8b; font-size: 10px;"
        )

        header.addWidget(time_label)

        content_label = WrapLabel(allow_break_anywhere(content))
        content_label.setWordWrap(True)
        content_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )

        layout.addLayout(header)
        layout.addWidget(content_label)

        return card

    def clear_layout(self, layout): # レイアウト内のウィジェットをすべて削除する
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()


    # 送信用
    def send_message(self,message):
        asyncio.create_task(send_message(message))

    def set_connection_status(self, status):
    # 接続状態に応じて表示を変更する
        if status == "connected":
          text = "● CONNECTED"
          color = "#4caf50"
        elif status == "connecting":
          text = "● CONNECTING..."
          color = "#ff9800"
        else:
          text = "● DEMO MODE"
          color = "#e5b454"

        self.connection_label.setText(text)
        self.connection_label.setStyleSheet(
            f"color: {color}; font-size: 11px;"
        )

    def resync(self):
      # Discordに再接続する（状態表示は receiver 側から通知される）
      asyncio.create_task(reconnect_bot())

    def set_shutdown_callback(self, callback):
        self.shutdown_callback = callback

    def closeEvent(self, event):
        if getattr(self, "allow_close", False):
            event.accept()
            return

        # いったんウィンドウを閉じるのを止める
        event.ignore()

        # 終了処理を開始
        asyncio.create_task(self.shutdown_callback())

async def main():# 2つのタスクを同時に実行するやつ
    # GUIを作成
    window = DiscordPopout()
    window.allow_close = False
    window.show()

    # Botを起動
    bot_task = asyncio.create_task(start_bot(window))

    async def shutdown():
        print("終了処理を開始します...")

        # Botを終了させる
        await close_bot()

        # Botの終了を待つ
        await bot_task

        print("Botを終了しました")

        # ウィンドウを閉じることを許可
        window.allow_close = True
        window.close()

    window.set_shutdown_callback(shutdown)

    # Botが終了するまで待機
    await bot_task

if __name__ == "__main__":
    # GUIアプリケーションの起動
    app = QApplication(sys.argv)

    loop = QEventLoop(app) # 合体
    asyncio.set_event_loop(loop)

    with loop:
        loop.run_until_complete(main()) # 合体したやつを動かす
