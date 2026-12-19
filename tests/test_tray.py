"""Unit tests for the FocusGuard system tray controller."""

from unittest.mock import MagicMock

from focus_guard.tray.app import FocusGuardTray, create_tray_image


def test_create_tray_image_renders_rgba_icon() -> None:
    """Verify active and paused tray icons render as 64x64 RGBA images."""
    active_img = create_tray_image(is_paused=False)
    paused_img = create_tray_image(is_paused=True)

    assert active_img.size == (64, 64)
    assert active_img.mode == "RGBA"
    assert paused_img.size == (64, 64)
    assert active_img.tobytes() != paused_img.tobytes()


def test_tray_actions_delegate_to_runtime_and_browser() -> None:
    """Verify tray menu actions invoke runtime controls and browser opener."""
    runtime = MagicMock()
    runtime.get_status.return_value.is_paused = False
    opener = MagicMock(return_value=True)
    on_quit = MagicMock()

    tray = FocusGuardTray(
        runtime=runtime,
        dashboard_url="http://127.0.0.1:8765",
        on_quit=on_quit,
        browser_opener=opener,
    )

    tray.open_dashboard()
    opener.assert_called_once_with("http://127.0.0.1:8765")

    tray.toggle_pause()
    runtime.pause.assert_called_once()

    runtime.get_status.return_value.is_paused = True
    tray.toggle_pause()
    runtime.resume.assert_called_once()

    tray.quit()
    tray.quit()
    on_quit.assert_called_once()
    runtime.add_pause_listener.assert_called_once_with(tray.sync_icon_state)
