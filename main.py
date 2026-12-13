"""Seedster entry point."""
import os
import sys

from PySide6.QtCore import QByteArray
from PySide6.QtGui import QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

from seedster import APP_NAME, config
from seedster.app import MainWindow, resource_path
from seedster.engine import Engine

# SEEDSTER_INSTANCE lets tests run a second copy next to a real one.
SERVER_NAME = os.environ.get("SEEDSTER_INSTANCE", "Seedster-single-instance")


def forward_to_running_instance(args: list[str]) -> bool:
    sock = QLocalSocket()
    sock.connectToServer(SERVER_NAME)
    if not sock.waitForConnected(300):
        return False
    sock.write(QByteArray(("\n".join(args) + "\n").encode("utf-8")))
    sock.waitForBytesWritten(1000)
    sock.disconnectFromServer()
    return True


def selftest_media(wav: str, out: str) -> int:
    """Used by the build check: can the packaged app decode and play audio?"""
    from PySide6.QtCore import QUrl
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
    import time
    p, a = QMediaPlayer(), QAudioOutput()
    a.setVolume(0.0)
    p.setAudioOutput(a)
    p.setSource(QUrl.fromLocalFile(wav))
    p.play()
    end = time.time() + 8
    while time.time() < end and p.position() < 700:
        QApplication.processEvents()
        time.sleep(0.02)
    with open(out, "w", encoding="utf-8") as f:
        f.write(f"position={p.position()} duration={p.duration()} error={p.errorString()!r}\n")
    return 0


def main() -> int:
    args = sys.argv[1:]
    if args[:1] == ["--selftest-media"]:
        QApplication(sys.argv)
        return selftest_media(args[1], args[2])
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    if forward_to_running_instance(args):
        return 0

    icon = resource_path("assets/seedster.ico")
    if icon.exists():
        app.setWindowIcon(QIcon(str(icon)))

    from seedster.automation import migrate_autostart
    migrate_autostart()
    cfg = config.load()
    engine = Engine(cfg["engine"], config.app_dir() / "state", config.default_save_path())
    win = MainWindow(cfg, engine)

    server = QLocalServer()
    QLocalServer.removeServer(SERVER_NAME)
    server.listen(SERVER_NAME)

    def on_connection():
        conn = server.nextPendingConnection()

        def read():
            data = bytes(conn.readAll()).decode("utf-8", "replace")
            win.handle_args([l for l in data.splitlines() if l.strip()])

        conn.readyRead.connect(read)

    server.newConnection.connect(on_connection)
    hidden = (cfg.get("start_in_tray") and cfg.get("close_to_tray") and cfg.get("setup_done")
              and win.tray is not None and not args)
    if not hidden:
        win.show()
    win.first_run()
    if args:
        win.handle_args(args)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
