from unittest.mock import Mock

import pytest

from backend.infrastructure.files.windows_window_activation import activate_window_foreground


def test_disappeared_window_cannot_become_foreground(monkeypatch: pytest.MonkeyPatch) -> None:
    win32gui = pytest.importorskip("win32gui")
    set_foreground = Mock()
    monkeypatch.setattr(win32gui, "IsWindow", lambda _: False)
    monkeypatch.setattr(win32gui, "SetForegroundWindow", set_foreground)

    assert activate_window_foreground(123) is False
    set_foreground.assert_not_called()
