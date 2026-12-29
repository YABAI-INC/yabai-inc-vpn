"""Further languages, from the project's page on GitHub."""

import json
from pathlib import Path

import pytest
from desk import app, fake, until, win  # noqa: F401
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QDialog

from immersionvpn.core import backup, i18n, languages, storage, web
from immersionvpn.core.storage import Storage
from immersionvpn.ui.dialogs import LanguagesDialog
from immersionvpn.ui.settings import SettingsDialog

FILES = Path(__file__).parent.parent / "languages"


@pytest.fixture
def github(monkeypatch):
    """The folder of this repository, as GitHub would serve it."""
    pages = {path.name: path.read_bytes() for path in FILES.glob("*.json")}
    monkeypatch.setattr(
        web,
        "get",
        lambda url, *a, **k: web.Page(
            200 if url.rsplit("/")[-1] in pages else 404, url, pages.get(url.rsplit("/")[-1], b"")
        ),
    )
    monkeypatch.setattr(languages, "URL", "https://example.com/")
    yield pages
    for code in list(storage.ADDED):
        del storage.ADDED[code], storage.LANGUAGES[code]
    i18n.load.cache_clear()
    i18n.set_language("en")


def forget():
    """As if the app had been closed."""
    for code in list(storage.ADDED):
        del storage.ADDED[code], storage.LANGUAGES[code]
    i18n.load.cache_clear()


def test_an_added_language_is_there_after_a_restart(github, tmp_path):
    kept = Storage(tmp_path)
    assert languages.available()["it"] == "Italiano"
    languages.add(kept, "it", "Italiano")
    kept.settings.language = "it"
    kept.save_settings()
    forget()
    assert Storage(tmp_path).settings.language == "it" and storage.LANGUAGES["it"] == "Italiano"
    i18n.set_language("it")
    assert i18n.tr("Connect") == "Connetti" and i18n.tr("New text") == "New text"
    i18n.set_language("en")
    languages.remove("it")
    assert "it" not in storage.LANGUAGES and not list(tmp_path.glob("languages/*"))
    assert Storage(tmp_path).settings.language == ""


def test_harmful_or_broken_texts_are_left_out(github, tmp_path):
    github["it.json"] = json.dumps(
        {
            "countries": {"JP": "Giappone", "DE": 5},
            "texts": {
                "Connect": "Connetti",
                "Cancel": "<img src='http://x'>",
                "Save": "Salva {",
                "Close": 3,
                "{n} min": "{n.__class__} min",
                "{n} h": "{m} h",
                "{n} days": "{n} giorni",
            },
        }
    ).encode()
    languages.add(Storage(tmp_path), "it", "Italiano")
    assert i18n.load("it") == {
        **i18n.load("it"),
        "texts": {"Connect": "Connetti", "{n} days": "{n} giorni"},
        "countries": {"JP": "Giappone"},
    }


def test_the_list_cannot_name_other_files(github):
    github["index.json"] = json.dumps({"../it": "A", "de": "B", "it": "", "xx": "C", "yy": 3}).encode()
    assert languages.available() == {"xx": "C"}


def test_a_new_version_of_the_app_renews_them(github, tmp_path, monkeypatch):
    kept = Storage(tmp_path)
    languages.add(kept, "it", "Italiano")
    i18n.set_language("it")
    github["it.json"] = json.dumps({"texts": {"Connect": "Nuovo"}, "countries": {}}).encode()
    assert not languages.renew(kept) and i18n.tr("Connect") == "Connetti"
    monkeypatch.setattr(languages, "__version__", "99.0.0")
    saved = github.pop("it.json")
    assert not languages.renew(kept) and i18n.tr("Connect") == "Connetti"  # Offline.
    github["it.json"] = saved
    assert languages.renew(kept) and i18n.tr("Connect") == "Nuovo"


def test_shared_settings_do_not_take_a_language_that_is_missing_here(github, tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    theirs, mine = Storage(tmp_path / "a"), Storage(tmp_path / "b")
    theirs.settings.language, mine.settings.language = "it", "ja"
    backup.unpack(mine, backup.pack(theirs))
    assert mine.settings.language == "ja"


def test_adding_one_in_the_settings(github, win, monkeypatch):
    dialog = SettingsDialog(win.storage, win)

    def use(more):
        until(lambda: "it" in more.buttons)
        more.buttons["it"].click()
        until(lambda: more.added)
        assert more.buttons["it"].text() == "Remove" and more.buttons["it"].isEnabled()

    monkeypatch.setattr(LanguagesDialog, "exec", use)
    dialog._more_languages()
    assert dialog.language.currentData() == "it" and dialog.language.currentText() == "Italiano"
    monkeypatch.setattr(QDialog, "exec", lambda each: each._save() or True)
    before = win.storage.settings.__class__(**win.storage.settings.__dict__)
    dialog._save()
    win.settings_changed(before)
    assert win.advanced.connect_button.text() == "Connetti al selezionato"
    more = LanguagesDialog(win.storage, win)
    until(lambda: "ru" in more.buttons)
    assert not more.buttons["it"].isEnabled()


def test_right_to_left_languages_mirror_the_window(github, win):
    languages.add(win.storage, "ar", "Arabic")
    for code, direction in (("ar", Qt.LayoutDirection.RightToLeft), ("en", Qt.LayoutDirection.LeftToRight)):
        win.storage.settings.language = code
        win._rebuild()
        assert QApplication.instance().layoutDirection() == direction


def test_without_the_internet_it_can_be_tried_again(github, win):
    saved = github.pop("index.json")
    more = LanguagesDialog(win.storage, win)
    until(lambda: not more.again.isHidden())
    assert "could not be loaded" in more.state.text()
    github["index.json"] = saved
    more.again.click()
    until(lambda: "it" in more.buttons)
    assert more.again.isHidden() and more.state.isHidden()


@pytest.mark.parametrize("language", ["en", "de", "fr", "ja"])
def test_the_settings_are_wide_enough_for_their_texts(github, win, language):
    """Long texts were cut off in German, as only the titles of the pages were measured."""
    i18n.set_language(language)
    dialog = SettingsDialog(win.storage, win)
    dialog.show()
    assert dialog.width() >= dialog.layout().minimumSize().width()
