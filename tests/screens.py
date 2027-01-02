"""Pictures of every view, to look at after changing the window. No test, so it only runs when asked:

    python -m pytest tests/screens.py

They are put in build/screens. The servers are made up, and nothing real is connected.
"""

import os
from pathlib import Path

import pytest
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QScrollArea

from immersionvpn.core import updates
from immersionvpn.ui.dialogs import AboutDialog
from immersionvpn.ui.settings import SettingsDialog
from immersionvpn.vpn import engine

if os.name == "nt":  # Without a real screen, Qt does not look for the computer's fonts itself.
    os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ["WINDIR"], "Fonts"))
pytest_plugins = ["desk"]  # The window.
FOLDER = Path(__file__).parent.parent / "build" / "screens"
# German has long words, and Chinese another font.
LOOKS = [("light", "en"), ("dark", "en"), ("light", "de"), ("dark", "zh_CN")]


@pytest.mark.parametrize(("look", "language"), LOOKS)
def test_pictures(win, look, language):
    from desk import connect, run_test, until

    FOLDER.mkdir(parents=True, exist_ok=True)

    def take(name, widget=win):
        QTest.qWait(500)  # Until nothing moves.
        assert widget.grab().save(str(FOLDER / f"{name}-{look}-{language}.png"))

    win.storage.settings.language, win.storage.settings.theme = language, look
    win._rebuild()
    take("start")
    run_test(win)
    take("offers")
    win.set_view("advanced")
    win.resize(1100, 720)  # The screen that is not there is smaller than this.
    take("advanced")
    win.set_view("host")
    take("host")
    dialog = SettingsDialog(win.storage, win)
    dialog.show()
    take("settings", dialog)
    dialog.tabs.setCurrentIndex(1)
    page = dialog.tabs.currentWidget()
    area = page if isinstance(page, QScrollArea) else page.findChild(QScrollArea)
    area.ensureWidgetVisible(dialog._boxes["share_checks"])
    take("settings-netflix", dialog)
    dialog.use_account.setChecked(False)
    take("settings-netflix-off", dialog)
    dialog.close()
    about = AboutDialog(updates.Release("9.9.9", ""), lambda release: None, win)
    about.show()
    take("about", about)
    about.close()
    win.set_view("simple")
    connect(win).on_state(engine.CONNECTED, "")
    until(lambda: win.state == engine.CONNECTED)
    take("connected")
