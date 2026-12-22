import json
import os
import subprocess
import sys
import threading
import urllib.request
import zipfile
from pathlib import Path
from datetime import datetime

from PySide6.QtCore import Qt, QTimer, QThread, Signal
from PySide6.QtGui import QPainter, QColor, QPen, QBrush, QFont
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QLabel, QPushButton, QLineEdit,
    QVBoxLayout, QHBoxLayout, QGridLayout, QStackedWidget, QListWidget,
    QFileDialog, QMessageBox, QFrame, QDialog, QFormLayout, QDialogButtonBox,
    QProgressBar
)

try:
    import sounddevice as sd
    from vosk import Model, KaldiRecognizer
except Exception:
    sd = None
    Model = None
    KaldiRecognizer = None

STORE = Path(os.getenv("LOCALAPPDATA", str(Path.home()))) / "JARVIS"
STORE.mkdir(parents=True, exist_ok=True)
DB = STORE / "commands.json"
MODEL_DIR = STORE / "vosk-model-small-ru-0.22"
MODEL_URL = "https://alphacephei.com/vosk/models/vosk-model-small-ru-0.22.zip"

STYLE = """
QWidget { background:#071321; color:#eaf6ff; font-family:'Segoe UI'; font-size:15px; }
QFrame#panel { background:#10243a; border:1px solid #244967; border-radius:20px; }
QFrame#soft { background:#0b1c2d; border:1px solid #1d3d59; border-radius:16px; }
QLabel#brand { color:#8ce7ff; font-size:24px; font-weight:800; letter-spacing:2px; }
QLabel#title { font-size:32px; font-weight:750; color:#f2f9ff; }
QLabel#section { font-size:27px; font-weight:750; }
QLabel#muted { color:#9bb6cb; font-size:14px; }
QLabel#clock { color:#8ce7ff; font-size:58px; font-weight:800; }
QPushButton { background:#183b59; border:1px solid #315e7e; border-radius:13px; padding:13px 18px; font-size:15px; }
QPushButton:hover { background:#205477; border-color:#83e5ff; }
QPushButton#primary { background:#087eae; border:1px solid #23b6e8; font-weight:700; }
QPushButton#primary:hover { background:#0a99ce; }
QPushButton#danger { background:#4a2632; border-color:#8b4052; }
QLineEdit, QListWidget { background:#091a2b; border:1px solid #31516b; border-radius:12px; padding:14px; selection-background-color:#176d91; }
QListWidget { font-size:15px; }
QProgressBar { background:#091a2b; border:0; border-radius:5px; height:8px; }
QProgressBar::chunk { background:#26b9e8; border-radius:5px; }
"""

def make_label(text, name=None):
    widget = QLabel(text)
    if name:
        widget.setObjectName(name)
    return widget

def load_commands():
    try:
        data = json.loads(DB.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []

def save_commands(items):
    DB.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")

class Avatar(QWidget):
    """A small custom-drawn JARVIS holographic portrait; no external image required."""
    def __init__(self, size=150):
        super().__init__()
        self.setFixedSize(size, size)
        self.phase = 0
        self.anim = QTimer(self)
        self.anim.timeout.connect(self.animate)
        self.anim.start(45)

    def animate(self):
        self.phase = (self.phase + 1) % 120
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = self.rect().adjusted(5, 5, -5, -5)
        pulse = 0.5 + 0.5 * __import__("math").sin(self.phase / 120 * 6.28318)
        p.setPen(QPen(QColor(35, 183, 226, int(75 + pulse * 100)), 2))
        p.setBrush(QBrush(QColor("#0b2238")))
        p.drawEllipse(r)
        p.setPen(QPen(QColor(45, 205, 244, int(30 + pulse * 65)), 1))
        p.drawEllipse(r.adjusted(2 + int(pulse * 3), 2 + int(pulse * 3), -2 - int(pulse * 3), -2 - int(pulse * 3)))
        p.setPen(QPen(QColor("#43d6f4"), 2))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(r.adjusted(10, 10, -10, -10))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#123d5c"))
        p.drawEllipse(r.center().x()-34, r.center().y()-38, 68, 78)
        p.setBrush(QColor("#b9efff"))
        p.drawEllipse(r.center().x()-24, r.center().y()-27, 48, 48)
        p.setBrush(QColor("#0b263e"))
        p.drawRoundedRect(r.center().x()-31, r.center().y()+15, 62, 33, 15, 15)
        p.setBrush(QColor("#28c9f0"))
        p.drawEllipse(r.center().x()-17, r.center().y()-7, 9, 6)
        p.drawEllipse(r.center().x()+8, r.center().y()-7, 9, 6)
        p.setPen(QPen(QColor("#43d6f4"), 2))
        p.drawArc(r.adjusted(3, 3, -3, -3), 25*16, 130*16)
        p.end()

class VoiceWorker(QThread):
    status = Signal(str)
    transcript = Signal(str)
    command = Signal(str)
    failed = Signal(str)

    def __init__(self):
        super().__init__()
        self.running = True
        self.awaiting_command = False

    def stop(self):
        self.running = False

    def model_is_valid(self):
        # A folder can remain after an interrupted extraction. Check core Vosk files.
        return (
            MODEL_DIR.is_dir()
            and (MODEL_DIR / "am" / "final.mdl").is_file()
            and (MODEL_DIR / "conf" / "model.conf").is_file()
            and (MODEL_DIR / "graph" / "words.txt").is_file()
        )

    def prepare_model(self):
        import shutil
        import time

        if self.model_is_valid():
            return

        archive = STORE / "vosk-ru.zip"
        staging = STORE / "vosk-model-staging"
        if MODEL_DIR.exists():
            shutil.rmtree(MODEL_DIR, ignore_errors=True)
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)

        last_error = None
        for attempt in range(1, 4):
            try:
                self.status.emit(
                    f"Загрузка русской модели распознавания: попытка {attempt}/3…"
                )
                archive.unlink(missing_ok=True)
                request = urllib.request.Request(
                    MODEL_URL,
                    headers={"User-Agent": "JARVIS-Windows/1.0"}
                )
                with urllib.request.urlopen(request, timeout=30) as response:
                    total = int(response.headers.get("Content-Length", "0") or 0)
                    downloaded = 0
                    with open(archive, "wb") as out:
                        while True:
                            chunk = response.read(1024 * 256)
                            if not chunk:
                                break
                            out.write(chunk)
                            downloaded += len(chunk)
                            if total:
                                percent = min(100, int(downloaded * 100 / total))
                                self.status.emit(
                                    f"Скачиваю русскую модель распознавания… {percent}%"
                                )

                if not zipfile.is_zipfile(archive):
                    raise RuntimeError("Скачанный файл не является ZIP-архивом.")

                self.status.emit("Проверяю и устанавливаю модель…")
                staging.mkdir(parents=True, exist_ok=True)
                with zipfile.ZipFile(archive, "r") as z:
                    root = staging.resolve()
                    for member in z.infolist():
                        target = (staging / member.filename).resolve()
                        if target != root and root not in target.parents:
                            raise RuntimeError("В архиве обнаружен недопустимый путь.")
                    z.extractall(staging)

                extracted = staging / MODEL_DIR.name
                if not (
                    (extracted / "am" / "final.mdl").is_file()
                    and (extracted / "conf" / "model.conf").is_file()
                    and (extracted / "graph" / "words.txt").is_file()
                ):
                    raise RuntimeError("Архив распакован не полностью: файлы модели не найдены.")

                extracted.replace(MODEL_DIR)
                archive.unlink(missing_ok=True)
                shutil.rmtree(staging, ignore_errors=True)
                if self.model_is_valid():
                    return
                raise RuntimeError("Проверка установленной модели не пройдена.")
            except Exception as exc:
                last_error = exc
                archive.unlink(missing_ok=True)
                shutil.rmtree(staging, ignore_errors=True)
                if attempt < 3:
                    self.status.emit("Загрузка не удалась. Повторяю…")
                    time.sleep(2)

        raise RuntimeError(
            "Не удалось загрузить русскую модель после 3 попыток. "
            "Проверь подключение к интернету и свободное место на диске. "
            f"Подробности: {last_error}"
        )

    def run(self):
        if sd is None or Model is None:
            self.failed.emit("Голосовые библиотеки не установлены. Пересобери приложение из актуальной версии.")
            return
        try:
            self.prepare_model()
            model = Model(str(MODEL_DIR))
            rec = KaldiRecognizer(model, 16000)
            self.status.emit("Слушаю. Скажи «Джарвис».")
            with sd.RawInputStream(samplerate=16000, blocksize=8000, dtype="int16", channels=1) as stream:
                while self.running:
                    data, overflowed = stream.read(4000)
                    if rec.AcceptWaveform(bytes(data)):
                        text = json.loads(rec.Result()).get("text", "").strip().lower()
                        if not text:
                            continue
                        self.transcript.emit(text)
                        words = text.split()
                        wake_index = next((i for i, word in enumerate(words) if word.startswith("джарвис")), -1)
                        if wake_index >= 0:
                            rest = " ".join(words[wake_index+1:]).strip()
                            if rest:
                                self.command.emit(rest)
                                self.status.emit("Команда принята.")
                            else:
                                self.awaiting_command = True
                                self.status.emit("Слушаю команду…")
                        elif self.awaiting_command:
                            self.command.emit(text)
                            self.awaiting_command = False
                            self.status.emit("Слушаю. Скажи «Джарвис».")
        except Exception as exc:
            self.failed.emit("Не удалось запустить микрофон или модель: " + str(exc))

class AddCommandDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Добавить приложение")
        self.setMinimumWidth(560)
        self.path = ""
        layout = QVBoxLayout(self)
        intro = QLabel("Выбери программу или ярлык из меню «Пуск», затем придумай фразу, которой будешь её запускать.")
        intro.setWordWrap(True)
        intro.setObjectName("muted")
        layout.addWidget(intro)
        form = QFormLayout()
        self.app_name = QLineEdit()
        self.app_name.setPlaceholderText("Например: Telegram")
        self.phrase = QLineEdit()
        self.phrase.setPlaceholderText("Например: открой телеграм")
        form.addRow("Название", self.app_name)
        form.addRow("Голосовая фраза", self.phrase)
        layout.addLayout(form)
        self.path_label = QLabel("Файл не выбран")
        self.path_label.setWordWrap(True)
        self.path_label.setObjectName("muted")
        choose = QPushButton("① Выбрать EXE или ярлык приложения")
        choose.clicked.connect(self.choose_file)
        start = QPushButton("② Открыть папку программ меню «Пуск»")
        start.clicked.connect(self.choose_start_menu)
        layout.addWidget(choose)
        layout.addWidget(start)
        layout.addWidget(self.path_label)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def choose_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Выбери приложение", str(Path.home()),
            "Программы и ярлыки (*.exe *.lnk);;Все файлы (*.*)"
        )
        if path:
            self.path = path
            if not self.app_name.text().strip():
                self.app_name.setText(Path(path).stem)
            self.path_label.setText(path)

    def choose_start_menu(self):
        folders = [
            Path(os.getenv("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
            Path(os.getenv("PROGRAMDATA", "")) / "Microsoft/Windows/Start Menu/Programs"
        ]
        start = next((str(p) for p in folders if p.exists()), str(Path.home()))
        path, _ = QFileDialog.getOpenFileName(
            self, "Выбери ярлык из меню «Пуск»", start,
            "Ярлыки Windows (*.lnk);;Программы (*.exe)"
        )
        if path:
            self.path = path
            if not self.app_name.text().strip():
                self.app_name.setText(Path(path).stem)
            self.path_label.setText(path)

    def values(self):
        return {"name": self.app_name.text().strip(), "phrase": self.phrase.text().strip().lower(), "path": self.path}

class Main(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("J.A.R.V.I.S. — Desktop Assistant")
        self.resize(1240, 850)
        self.setMinimumSize(1080, 760)
        self.items = load_commands()
        self.voice = None
        self.stack = QStackedWidget()
        self.setCentralWidget(self.stack)
        self.stack.addWidget(self.home_page())
        self.stack.addWidget(self.commands_page())
        self.stack.addWidget(self.settings_page())
        self.setStyleSheet(STYLE)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_clock)
        self.timer.start(1000)
        self.update_clock()
        self.refresh_commands()

    def panel(self, soft=False):
        frame = QFrame()
        frame.setObjectName("soft" if soft else "panel")
        return frame

    def nav(self):
        row = QHBoxLayout()
        for label, index in [("⌂  Главная", 0), ("▤  Мои команды", 1), ("⚙  Настройки", 2)]:
            b = QPushButton(label)
            b.setMinimumHeight(52)
            b.clicked.connect(lambda _, i=index: self.stack.setCurrentIndex(i))
            row.addWidget(b)
        return row

    def home_page(self):
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(28, 22, 28, 22)
        top = QHBoxLayout()
        brand = QLabel("J.A.R.V.I.S.")
        brand.setObjectName("brand")
        self.online = QLabel("●  ПРИЛОЖЕНИЕ ГОТОВО")
        self.online.setStyleSheet("color:#64dfb2;font-weight:700")
        top.addWidget(brand)
        top.addStretch()
        top.addWidget(self.online)
        layout.addLayout(top)

        hero = self.panel()
        h = QHBoxLayout(hero)
        h.setContentsMargins(30, 25, 30, 25)
        avatar = Avatar(160)
        h.addWidget(avatar)
        info = QVBoxLayout()
        welcome = QLabel("Здравствуйте.")
        welcome.setObjectName("title")
        info.addWidget(welcome)
        info.addWidget(make_label("Я JARVIS — ваш голосовой помощник Windows.", "muted"))
        self.clock = QLabel()
        self.clock.setObjectName("clock")
        info.addWidget(self.clock)
        self.date = QLabel()
        self.date.setObjectName("muted")
        info.addWidget(self.date)
        self.voice_status = QLabel("Голосовой режим выключен")
        self.voice_status.setStyleSheet("color:#f2c879;font-weight:700")
        info.addWidget(self.voice_status)
        h.addLayout(info, 1)
        self.voice_button = QPushButton("🎙  Включить голос")
        self.voice_button.setObjectName("primary")
        self.voice_button.setMinimumSize(190, 62)
        self.voice_button.clicked.connect(self.toggle_voice)
        h.addWidget(self.voice_button)
        layout.addWidget(hero, 1)

        grid = QGridLayout()
        grid.setSpacing(18)
        voice_card = self.panel(True)
        vc = QVBoxLayout(voice_card)
        vc.addWidget(make_label("ГОЛОСОВОЕ УПРАВЛЕНИЕ", "brand"))
        vc.addWidget(make_label("Скажи «Джарвис», затем команду. Распознавание работает локально после первой загрузки русской модели.", "muted"))
        self.last_heard = QLabel("Здесь появится распознанная речь.")
        self.last_heard.setWordWrap(True)
        vc.addWidget(self.last_heard)
        grid.addWidget(voice_card, 0, 0)

        quick = self.panel(True)
        q = QVBoxLayout(quick)
        q.addWidget(make_label("БЫСТРЫЕ КОМАНДЫ", "brand"))
        for title, cmd in [("Открыть Блокнот", "открой блокнот"), ("Открыть калькулятор", "открой калькулятор"), ("Открыть Google", "открой браузер")]:
            b = QPushButton(title)
            b.clicked.connect(lambda _, c=cmd: self.execute(c))
            q.addWidget(b)
        grid.addWidget(quick, 0, 1)
        layout.addLayout(grid)

        row = QHBoxLayout()
        self.command_input = QLineEdit()
        self.command_input.setMinimumHeight(54)
        self.command_input.setPlaceholderText("Можно также написать команду здесь…")
        self.command_input.returnPressed.connect(self.submit)
        go = QPushButton("Выполнить")
        go.setObjectName("primary")
        go.setMinimumHeight(54)
        go.clicked.connect(self.submit)
        row.addWidget(self.command_input, 1)
        row.addWidget(go)
        layout.addLayout(row)
        layout.addLayout(self.nav())
        return w

    def commands_page(self):
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(28, 22, 28, 22)
        title = QLabel("Мои команды")
        title.setObjectName("section")
        layout.addWidget(title)
        desc = QLabel("Добавляй любые программы: обычные EXE-файлы или ярлыки из меню «Пуск». Для каждой программы назначается своя фраза.")
        desc.setWordWrap(True)
        desc.setObjectName("muted")
        layout.addWidget(desc)
        self.command_list = QListWidget()
        self.command_list.setMinimumHeight(390)
        layout.addWidget(self.command_list, 1)
        actions = QHBoxLayout()
        add = QPushButton("＋  Добавить приложение")
        add.setObjectName("primary")
        add.setMinimumHeight(58)
        add.clicked.connect(self.add_command)
        run = QPushButton("▶  Запустить выбранное")
        run.setMinimumHeight(58)
        run.clicked.connect(self.run_selected)
        delete = QPushButton("Удалить")
        delete.setObjectName("danger")
        delete.setMinimumHeight(58)
        delete.clicked.connect(self.remove_command)
        actions.addWidget(add, 2)
        actions.addWidget(run, 1)
        actions.addWidget(delete, 1)
        layout.addLayout(actions)
        tip = QLabel("Подсказка: ярлыки приложений обычно находятся в меню «Пуск» → Все приложения. Нажми вторую кнопку в окне добавления, чтобы открыть папку ярлыков.")
        tip.setWordWrap(True)
        tip.setObjectName("muted")
        layout.addWidget(tip)
        layout.addLayout(self.nav())
        return w

    def settings_page(self):
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(28, 22, 28, 22)
        title = QLabel("Настройки")
        title.setObjectName("section")
        layout.addWidget(title)
        card = self.panel()
        form = QVBoxLayout(card)
        form.setContentsMargins(28, 25, 28, 25)
        form.addWidget(make_label("ГОЛОС И МИКРОФОН", "brand"))
        form.addWidget(make_label("Распознавание: Vosk, русская офлайн-модель. При первом запуске голосового режима модель скачивается один раз, затем работает локально.", "muted"))
        form.addWidget(make_label("Активационная фраза: «Джарвис». Микрофон включается только после нажатия кнопки на главном экране.", "muted"))
        self.settings_voice = QLabel("Статус: выключено")
        self.settings_voice.setStyleSheet("font-weight:700;color:#f2c879")
        form.addWidget(self.settings_voice)
        mic = QPushButton("Включить / выключить голосовой режим")
        mic.clicked.connect(self.toggle_voice)
        form.addWidget(mic)
        form.addSpacing(15)
        form.addWidget(make_label("ОЗВУЧИВАНИЕ ОТВЕТОВ", "brand"))
        form.addWidget(make_label("Используется установленный в Windows голос через системный движок. Наличие русского голоса зависит от языковых компонентов Windows.", "muted"))
        test = QPushButton("Проверить голосовой ответ")
        test.clicked.connect(lambda: self.speak("Здравствуйте. Я Джарвис. Готов к работе."))
        form.addWidget(test)
        form.addSpacing(15)
        form.addWidget(make_label("КОНФИДЕНЦИАЛЬНОСТЬ", "brand"))
        form.addWidget(make_label("После загрузки модели распознавание выполняется на компьютере. Микрофон не активируется сам при запуске приложения.", "muted"))
        layout.addWidget(card, 1)
        layout.addLayout(self.nav())
        return w

    def update_clock(self):
        now = datetime.now()
        self.clock.setText(now.strftime("%H:%M:%S"))
        weekdays = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]
        months = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"]
        self.date.setText(f"{weekdays[now.weekday()]}, {now.day} {months[now.month - 1]} {now.year}")

    def refresh_commands(self):
        self.command_list.clear()
        for item in self.items:
            self.command_list.addItem(f'{item.get("name", "Приложение")}   •   «{item.get("phrase", "")}»')

    def add_command(self):
        dialog = AddCommandDialog(self)
        if dialog.exec() != QDialog.Accepted:
            return
        item = dialog.values()
        if not item["path"] or not item["phrase"]:
            QMessageBox.warning(self, "Не хватает данных", "Выбери файл приложения и укажи фразу запуска.")
            return
        if any(x.get("phrase") == item["phrase"] for x in self.items):
            QMessageBox.warning(self, "Такая команда уже есть", "Измени фразу, чтобы команды не совпадали.")
            return
        self.items.append(item)
        save_commands(self.items)
        self.refresh_commands()

    def run_selected(self):
        i = self.command_list.currentRow()
        if i >= 0:
            self.launch(self.items[i]["path"])

    def remove_command(self):
        i = self.command_list.currentRow()
        if i >= 0:
            self.items.pop(i)
            save_commands(self.items)
            self.refresh_commands()

    def launch(self, path):
        try:
            os.startfile(path)
        except Exception as exc:
            QMessageBox.warning(self, "Не удалось открыть приложение", str(exc))

    def submit(self):
        phrase = self.command_input.text().strip().lower()
        self.command_input.clear()
        self.execute(phrase)

    def handle_voice_command(self, phrase):
        self.last_heard.setText("Распознано: " + phrase)
        self.execute(phrase)

    def execute(self, phrase):
        s = phrase.lower().strip()
        for item in self.items:
            if s == item.get("phrase", ""):
                self.launch(item["path"])
                self.speak("Запускаю " + item.get("name", "приложение"))
                return
        if s in ("открой блокнот", "открой notepad"):
            subprocess.Popen(["notepad.exe"])
            self.speak("Открываю блокнот")
            return
        if s in ("открой калькулятор", "открой калькулятор windows"):
            subprocess.Popen(["calc.exe"])
            self.speak("Открываю калькулятор")
            return
        if s in ("открой браузер", "открой chrome", "открой google"):
            import webbrowser
            webbrowser.open("https://www.google.com")
            self.speak("Открываю браузер")
            return
        if s.startswith(("найди ", "поиск ", "поищи ")):
            import urllib.parse, webbrowser
            query = s.split(" ", 1)[1].strip()
            if query:
                webbrowser.open("https://www.google.com/search?q=" + urllib.parse.quote(query))
                self.speak("Ищу в интернете")
            return
        if s.startswith("открой сайт "):
            import webbrowser
            address = s.removeprefix("открой сайт ").strip()
            if address and " " not in address:
                if not address.startswith(("http://", "https://")):
                    address = "https://" + address
                webbrowser.open(address)
                self.speak("Открываю сайт")
            return
        if s in ("который час", "сколько времени", "сколько сейчас времени"):
            self.speak("Сейчас " + datetime.now().strftime("%H:%M"))
            return
        ops = {
            "выключи компьютер": "shutdown /s /t 30",
            "перезагрузи компьютер": "shutdown /r /t 30",
            "отмени выключение": "shutdown /a"
        }
        if s in ops:
            answer = QMessageBox.question(self, "Подтверждение", f"Выполнить команду «{s}»?", QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer == QMessageBox.Yes:
                subprocess.Popen(ops[s].split(), creationflags=subprocess.CREATE_NO_WINDOW)
                self.speak("Команда принята")
            return
        if s in ("спящий режим", "переведи компьютер в спящий режим"):
            answer = QMessageBox.question(self, "Подтверждение", "Перевести компьютер в спящий режим?", QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer == QMessageBox.Yes:
                subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])
            return
        self.speak("Команда не найдена. Добавь приложение в разделе Мои команды.")

    def speak(self, text):
        def say():
            try:
                import pyttsx3
                engine = pyttsx3.init("sapi5")
                voices = engine.getProperty("voices")
                russian = next((v for v in voices if "ru" in (str(v.id) + " " + str(v.name)).lower() or "russian" in str(v.name).lower()), None)
                if russian:
                    engine.setProperty("voice", russian.id)
                engine.say(text)
                engine.runAndWait()
                engine.stop()
            except Exception:
                pass
        threading.Thread(target=say, daemon=True).start()

    def toggle_voice(self):
        if self.voice and self.voice.isRunning():
            self.voice.stop()
            self.voice.wait(1500)
            self.voice = None
            self.set_voice_state("Голосовой режим выключен", False)
            return
        if sd is None or Model is None:
            QMessageBox.warning(self, "Голосовой модуль", "Голосовые библиотеки не найдены. Установи актуальную сборку JARVIS.")
            return
        self.voice = VoiceWorker()
        self.voice.status.connect(lambda s: self.set_voice_state(s, True))
        self.voice.transcript.connect(lambda s: self.last_heard.setText("Распознано: " + s))
        self.voice.command.connect(self.handle_voice_command)
        self.voice.failed.connect(self.voice_error)
        self.set_voice_state("Запускаю голосовой модуль…", True)
        self.voice.start()

    def set_voice_state(self, text, active):
        self.voice_status.setText(text)
        self.settings_voice.setText("Статус: " + text)
        self.voice_status.setStyleSheet("color:#64dfb2;font-weight:700" if active else "color:#f2c879;font-weight:700")
        self.voice_button.setText("■  Выключить голос" if active else "🎙  Включить голос")
        self.online.setText("●  МИКРОФОН АКТИВЕН" if active else "●  ПРИЛОЖЕНИЕ ГОТОВО")
        self.online.setStyleSheet("color:#64dfb2;font-weight:700" if active else "color:#9bb6cb;font-weight:700")

    def voice_error(self, message):
        self.set_voice_state("Голосовой режим остановлен", False)
        QMessageBox.warning(self, "Ошибка голосового режима", message)
        self.voice = None

    def closeEvent(self, event):
        if self.voice and self.voice.isRunning():
            self.voice.stop()
            self.voice.wait(2000)
        event.accept()

if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = Main()
    window.show()
    sys.exit(app.exec())
