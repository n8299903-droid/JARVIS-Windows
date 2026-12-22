import json, os, subprocess, sys, webbrowser
from pathlib import Path
from datetime import datetime
from PySide6.QtCore import Qt, QTimer, QPropertyAnimation, QEasingCurve
from PySide6.QtWidgets import QApplication,QMainWindow,QWidget,QLabel,QPushButton,QLineEdit,QVBoxLayout,QHBoxLayout,QGridLayout,QStackedWidget,QListWidget,QFileDialog,QMessageBox,QFrame,QInputDialog

STORE=Path(os.getenv("APPDATA",str(Path.home())))/"JARVIS"; STORE.mkdir(parents=True,exist_ok=True)
DB=STORE/"commands.json"
STYLE="""
QWidget{background:#061525;color:#e9f8ff;font-family:'Segoe UI';font-size:14px}
QFrame#panel{background:#0d2943;border:1px solid #1e5276;border-radius:20px}
QLabel#logo{font-size:25px;font-weight:800;color:#70ddff}
QLabel#heading{font-size:30px;font-weight:700}
QLabel#clock{font-size:64px;font-weight:800;color:#70ddff}
QLabel#muted{color:#91b5ce}
QPushButton{background:#123d5e;border:1px solid #2878a4;border-radius:12px;padding:12px 16px}
QPushButton:hover{background:#19577e;border-color:#70ddff}
QPushButton#primary{background:#087ebd;font-weight:700}
QLineEdit,QListWidget{background:#081c30;border:1px solid #285878;border-radius:11px;padding:12px}
"""
def load():
 try:return json.loads(DB.read_text(encoding="utf-8"))
 except:return []
def save(x):DB.write_text(json.dumps(x,ensure_ascii=False,indent=2),encoding="utf-8")
class Main(QMainWindow):
 def __init__(self):
  super().__init__();self.setWindowTitle("J.A.R.V.I.S.");self.resize(1120,760);self.setMinimumSize(900,650);self.items=load()
  self.stack=QStackedWidget();self.setCentralWidget(self.stack)
  self.stack.addWidget(self.home());self.stack.addWidget(self.commands());self.stack.addWidget(self.settings())
  self.setStyleSheet(STYLE);self.timer=QTimer(self);self.timer.timeout.connect(self.clock_update);self.timer.start(1000);self.clock_update();self.refresh()
 def panel(self):
  f=QFrame();f.setObjectName("panel");return f
 def nav(self):
  row=QHBoxLayout()
  for name,i in [("Главная",0),("Мои команды",1),("Настройки",2)]:
   b=QPushButton(name);b.clicked.connect(lambda _,n=i:self.stack.setCurrentIndex(n));row.addWidget(b)
  return row
 def home(self):
  w=QWidget();l=QVBoxLayout(w);top=QHBoxLayout();logo=QLabel("J.A.R.V.I.S.");logo.setObjectName("logo");status=QLabel("● SYSTEM ONLINE");status.setStyleSheet("color:#6be6b1;font-weight:700");top.addWidget(logo);top.addStretch();top.addWidget(status);l.addLayout(top)
  p=self.panel();v=QVBoxLayout(p);v.setContentsMargins(30,26,30,26)
  sub=QLabel("PERSONAL DESKTOP ASSISTANT");sub.setObjectName("muted");v.addWidget(sub)
  h=QLabel("Добро пожаловать.");h.setObjectName("heading");v.addWidget(h)
  self.clock=QLabel();self.clock.setObjectName("clock");v.addWidget(self.clock)
  self.date=QLabel();self.date.setObjectName("muted");v.addWidget(self.date)
  self.pulse=QLabel("◉   СИСТЕМА ГОТОВА");self.pulse.setAlignment(Qt.AlignCenter);self.pulse.setStyleSheet("font-size:20px;color:#70ddff;padding:22px");v.addWidget(self.pulse)
  a=QPropertyAnimation(self.pulse,b"windowOpacity",self);a.setDuration(1400);a.setStartValue(.45);a.setEndValue(1);a.setEasingCurve(QEasingCurve.InOutSine);a.setLoopCount(-1);a.start();self.pulse_anim=a
  l.addWidget(p,1)
  grid=QGridLayout();weather=self.panel();wv=QVBoxLayout(weather);wv.addWidget(QLabel("ПОГОДА",objectName="muted"));wv.addWidget(QLabel("Подключение геолокации и прогноза — следующий этап."));wv.addWidget(QLabel("Доступ к местоположению будет запрашиваться явно.",objectName="muted"));grid.addWidget(weather,0,0)
  quick=self.panel();q=QVBoxLayout(quick);q.addWidget(QLabel("БЫСТРЫЕ ДЕЙСТВИЯ",objectName="muted"));r=QHBoxLayout()
  for title,cmd in [("Блокнот","открой блокнот"),("Калькулятор","открой калькулятор"),("Мои команды",None)]:
   b=QPushButton(title);b.clicked.connect((lambda _,c=cmd:self.execute(c)) if cmd else (lambda:self.stack.setCurrentIndex(1)));r.addWidget(b)
  q.addLayout(r);grid.addWidget(quick,0,1);l.addLayout(grid)
  row=QHBoxLayout();self.input=QLineEdit();self.input.setPlaceholderText("Введите команду…");self.input.returnPressed.connect(self.submit);go=QPushButton("Выполнить");go.setObjectName("primary");go.clicked.connect(self.submit);row.addWidget(self.input,1);row.addWidget(go);l.addLayout(row);l.addLayout(self.nav());return w
 def commands(self):
  w=QWidget();l=QVBoxLayout(w);t=QLabel("МОИ КОМАНДЫ");t.setObjectName("heading");l.addWidget(t);l.addWidget(QLabel("Добавляй свои приложения и фразы запуска.",objectName="muted"));self.list=QListWidget();l.addWidget(self.list,1)
  row=QHBoxLayout()
  for title,fn in [("＋ Добавить EXE",self.add),("Запустить",self.run_selected),("Удалить",self.remove)]:
   b=QPushButton(title);b.clicked.connect(fn);row.addWidget(b)
  l.addLayout(row);l.addLayout(self.nav());return w
 def settings(self):
  w=QWidget();l=QVBoxLayout(w);t=QLabel("НАСТРОЙКИ");t.setObjectName("heading");l.addWidget(t)
  l.addWidget(QLabel("Windows 11 • Русский интерфейс • Тёмная футуристическая тема\nГолосовое распознавание, озвучка, геолокация и погода пока не подключены.\nМузыкального раздела нет."));l.addStretch();l.addLayout(self.nav());return w
 def clock_update(self):
  n=datetime.now();self.clock.setText(n.strftime("%H:%M:%S"));self.date.setText(n.strftime("%d.%m.%Y"))
 def refresh(self):
  self.list.clear()
  for x in self.items:self.list.addItem(x["phrase"]+"  →  "+x["path"])
 def add(self):
  path,_=QFileDialog.getOpenFileName(self,"Выбери программу",str(Path.home()),"Программы (*.exe)")
  if not path:return
  phrase,ok=QInputDialog.getText(self,"Новая команда","Фраза запуска:")
  if ok and phrase.strip():self.items.append({"phrase":phrase.strip().lower(),"path":path});save(self.items);self.refresh()
 def run_selected(self):
  i=self.list.currentRow()
  if i>=0:self.launch(self.items[i]["path"])
 def remove(self):
  i=self.list.currentRow()
  if i>=0:self.items.pop(i);save(self.items);self.refresh()
 def launch(self,path):
  try:os.startfile(path)
  except Exception as e:QMessageBox.warning(self,"Ошибка",str(e))
 def submit(self):
  s=self.input.text().strip().lower();self.input.clear();self.execute(s)
 def execute(self,s):
  for x in self.items:
   if s==x["phrase"]:self.launch(x["path"]);return
  if s in ("открой блокнот","открой notepad"):subprocess.Popen(["notepad.exe"]);return
  if s in ("открой калькулятор","открой калькулятор windows"):subprocess.Popen(["calc.exe"]);return
  if s in ("открой браузер","открой chrome","найди в интернете"):
   webbrowser.open("https://www.google.com");return
  ops={"выключи компьютер":"shutdown /s /t 30","перезагрузи компьютер":"shutdown /r /t 30","отмени выключение":"shutdown /a"}
  if s in ops:
   if QMessageBox.question(self,"Подтверждение",f"Выполнить команду «{s}»?",QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes:subprocess.Popen(ops[s].split(),creationflags=subprocess.CREATE_NO_WINDOW)
   return
  if s=="спящий режим":
   if QMessageBox.question(self,"Подтверждение","Перевести компьютер в спящий режим?",QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes:subprocess.Popen(["rundll32.exe","powrprof.dll,SetSuspendState","0,1,0"])
   return
  QMessageBox.information(self,"J.A.R.V.I.S.","Команда не распознана. Добавь программу во вкладке «Мои команды».")
if __name__=="__main__":
 app=QApplication(sys.argv);win=Main();win.show();sys.exit(app.exec())
