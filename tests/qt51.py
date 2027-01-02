"""The page in the Qt that the unit has, 5.1.0, on a PC with Linux.

Another Qt is not the same: 5.1 calls onXChanged where 6 does not, and lays text out in its own way. So Qt's own build of that version is used. The
two parts of its installer that are needed (166 MB) are downloaded once, into ~/.cache/carplay-qt-5.1.0; nothing is installed.

Needs g++, 7z, Xvfb and the libraries that are named in .github/workflows/tests.yml. page51.cpp is the program that has the page."""
import concurrent.futures
import hashlib
import json
import os
import shutil
import subprocess
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
BUILD = os.path.join(os.path.dirname(HERE), "build", "qt51")
HOME = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "carplay-qt-5.1.0")
QT = os.path.join(HOME, "5.1.0", "gcc_64")
FROM = "https://download.qt.io/archive/qt/5.1/5.1.0/qt-linux-opensource-5.1.0-x86_64-offline.run"
PARTS = ((82139772, 167834565, "20de392e159a31adfc24202ea0f529890063a2432819b44058105bd29dab702f"),      # where in it, how long, SHA-256: Qt
         (249974377, 6436981, "fdc4d240b3e605e26334267a4d4042af30e2be9fac28b7f3e4cdaebbc06e0998"))       # and ICU, which it needs
WANTED = ["5.1.0/gcc_64/" + p for p in ("lib/*.so*", "include/*", "plugins/platforms/*", "plugins/imageformats/*", "qml/QtQuick.2/*", "bin/moc")]
AT_ONCE = 8 << 20


def piece(start, size):
    with urllib.request.urlopen(urllib.request.Request(FROM, headers={"Range": "bytes=%d-%d" % (start, start + size - 1)}), timeout=60) as r:
        data = r.read()
    if r.status != 206 or len(data) != size:
        sys.exit("%s gave no part of it: %d, %d bytes" % (FROM, r.status, len(data)))
    return data


def fetch():
    """Complete or not there at all: it is unpacked beside its place"""
    if os.path.exists(QT):
        return
    new = HOME + ".new-%d" % os.getpid()
    os.makedirs(new)
    try:
        for start, size, sha in PARTS:
            print("Qt 5.1.0: downloading %d MB" % (size >> 20), flush=True)
            with concurrent.futures.ThreadPoolExecutor(6) as pool:
                data = b"".join(pool.map(lambda at: piece(start + at, min(AT_ONCE, size - at)), range(0, size, AT_ONCE)))
            if hashlib.sha256(data).hexdigest() != sha:
                sys.exit("Qt 5.1.0: this is another file than the one that was looked at")
            path = os.path.join(new, "part.7z")
            with open(path, "wb") as f:
                f.write(data)
            subprocess.run(["7z", "x", "-y", "-o" + new, path] + WANTED, check=True, stdout=subprocess.DEVNULL)
            os.remove(path)
        os.rename(new, HOME)
    finally:
        shutil.rmtree(new, ignore_errors=True)


def build():
    """page51.cpp, if it is newer than the program"""
    source, program = os.path.join(HERE, "page51.cpp"), os.path.join(BUILD, "page51")
    if os.path.exists(program) and os.path.getmtime(program) > os.path.getmtime(source):
        return program
    os.makedirs(BUILD, exist_ok=True)
    subprocess.run([os.path.join(QT, "bin", "moc"), source, "-o", os.path.join(BUILD, "page51.moc")], check=True, env=dict(os.environ, LD_LIBRARY_PATH=os.path.join(QT, "lib")))
    subprocess.run(["g++", "-std=gnu++11", "-O1", "-fPIC", "-fpermissive", "-w", source, "-o", program, "-I" + BUILD, "-isystem", os.path.join(QT, "include")]
                   + [x for m in ("Core", "Gui", "Qml", "Quick", "Test", "Network") for x in ("-isystem", os.path.join(QT, "include", "Qt" + m))]
                   + ["-L" + os.path.join(QT, "lib"), "-Wl,-rpath," + os.path.join(QT, "lib"), "-Wl,-rpath-link," + os.path.join(QT, "lib"), "-Wl,--allow-shlib-undefined"]
                   + ["-lQt5" + m for m in ("Quick", "Qml", "Test", "Gui", "Core")], check=True)
    return program


class Item:
    def __init__(self, page, key):
        self.page, self.key = page, key

    def property(self, name): return self.page.ask("get", item=self.key, name=name)
    def isVisible(self): return self.page.ask("visible", item=self.key)
    def tree(self): return self.page.ask("tree", item=self.key)
    def middle(self): return self.page.ask("middle", item=self.key)


class Page:
    """An open page. commands, full and warnings grow as it says something"""

    def __init__(self, qml):
        self.commands, self.full, self.warnings, self.items = [], [], [], {}
        fetch()
        program = build()
        env = dict(os.environ, QT_QPA_PLATFORM="xcb", QT_QPA_PLATFORM_PLUGIN_PATH=os.path.join(QT, "plugins", "platforms"), QT_PLUGIN_PATH=os.path.join(QT, "plugins"),
                   QML2_IMPORT_PATH=os.path.join(QT, "qml"), LIBGL_ALWAYS_SOFTWARE="1", LC_ALL="C.UTF-8")
        ours, theirs = os.pipe()                       # a screen of its own, which nobody sees: the window is not to come up on somebody's desktop
        self.screen = subprocess.Popen(["Xvfb", "-displayfd", str(theirs), "-screen", "0", "1024x1100x24", "-nolisten", "tcp"], pass_fds=[theirs], stderr=subprocess.DEVNULL)
        os.close(theirs)
        with os.fdopen(ours) as f:
            number = f.readline().strip()
        if not number:
            sys.exit("Xvfb did not start")
        env["DISPLAY"] = ":" + number
        self.program = subprocess.Popen([program, qml], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")
        if self.ask("version") != "5.1.0":
            sys.exit("this is not Qt 5.1.0")

    def ask(self, what, **more):
        try:
            self.program.stdin.write(json.dumps(dict(more, do=what)) + "\n")
            self.program.stdin.flush()
        except BrokenPipeError:
            pass
        line = self.program.stdout.readline()
        if not line:
            raise RuntimeError("the program with the page has ended: %s, at %s %s" % (self.program.wait(), what, more))
        answer = json.loads(line)
        self.commands += [tuple(int(x) for x in c) for c in answer["commands"]]
        self.full += [1] * int(answer["full"])
        self.warnings += answer["warnings"]
        if "error" in answer:
            raise RuntimeError("%s, at %s %s: %s" % (answer["error"], what, more, self.warnings))
        return answer["is"]

    def part(self, name):
        if name not in self.items:
            key = self.ask("find", name=name)
            if key is None:
                raise RuntimeError("the page has no " + name)
            self.items[name] = Item(self, key)
        return self.items[name]

    def set(self, **values): self.ask("set", values=list(values.items()))
    def get(self, name): return self.ask("get", name=name)
    def wait(self, ms): self.ask("wait", ms=ms)

    def close(self):
        self.program.stdin.close()
        self.program.wait()
        self.screen.terminate()
        self.screen.wait()


if sys.platform == "darwin":
    # The Linux Qt 5.1 binaries cannot run on macOS. Exercise the same page
    # and signals offscreen, using the same Item interface as page51.cpp.
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ.setdefault("QT_QUICK_BACKEND", "software")
    os.environ.setdefault("QML_XHR_ALLOW_FILE_READ", "1")
    from PySide6.QtCore import QLocale, QPoint, QPointF, Qt, QUrl, qInstallMessageHandler, qVersion
    from PySide6.QtGui import QColor, QFont, QGuiApplication
    from PySide6.QtQuick import QQuickView
    from PySide6.QtTest import QTest

    def find(among, name):
        if among.objectName() == name:
            return among
        for child in among.childItems():
            found = find(child, name)
            if found is not None:
                return found

    def tree(item):
        r = item.mapRectToScene(item.boundingRect())
        result = {name: item.property(name) for name in ("text", "label", "size", "contentWidth", "contentHeight", "truncated") if item.property(name) is not None}
        result["rect"] = r.getRect()
        result["children"] = [tree(child) for child in item.childItems() if child.isVisible()]
        return result

    class MacPage(Page):
        def __init__(self, qml):
            self.commands, self.full, self.warnings, self.items = [], [], [], {}
            QLocale.setDefault(QLocale.c())
            self.app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
            self.app.setFont(QFont("Helvetica"))
            self.previous = qInstallMessageHandler(lambda kind, where, text: self.warnings.append(text))
            self.view = QQuickView()
            self.view.setResizeMode(QQuickView.SizeRootObjectToView)
            self.view.resize(768, 1024)
            self.view.setSource(QUrl.fromLocalFile(qml))
            self.root = self.view.rootObject()
            if self.root is None:
                raise RuntimeError(self.warnings)
            self.root.command.connect(lambda what, value: self.commands.append((what, value)))
            self.root.fullScreenAsked.connect(lambda: self.full.append(1))
            self.view.show()

        def ask(self, what, **more):
            item = more.get("item", self.root)
            if what == "find": return find(item, more["name"])
            if what == "get":
                value = item.property(more["name"])
                return value.name(QColor.HexArgb) if isinstance(value, QColor) else value
            if what == "visible": return item.isVisible()
            if what == "tree": return tree(item)
            if what == "set":
                for name, value in more["values"]:
                    if not item.setProperty(name, value):
                        raise RuntimeError("the page does not take " + name)
                return
            if what == "wait": return QTest.qWait(more["ms"])
            if what == "middle":
                p = item.mapToScene(QPointF(int(item.width() / 2), int(item.height() / 2)))
                return int(p.x()), int(p.y())
            if what in ("press", "release", "click"):
                args = self.view, Qt.LeftButton, Qt.NoModifier, QPoint(more["x"], more["y"])
                if what != "release": QTest.mousePress(*args)
                if what != "press": QTest.mouseRelease(*args)
                return
            if what == "grab": return self.view.grabWindow().save(more["file"])
            if what == "pixel": return self.view.grabWindow().pixelColor(more["x"], more["y"]).name()
            if what == "behind": return self.view.setColor(QColor(more["color"]))
            if what == "version": return qVersion()
            raise ValueError(what)

        def close(self):
            self.view.close()
            qInstallMessageHandler(self.previous)

    Page = MacPage
