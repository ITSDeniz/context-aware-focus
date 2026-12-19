"""System tray icon and menu controller using pystray and Pillow."""

import logging
import threading
import webbrowser
from collections.abc import Callable
from typing import Any

from PIL import Image, ImageDraw

from focus_guard.runtime import FocusGuardRuntime

try:
    import pystray as _pystray
except Exception:  # pragma: no cover - headless Linux CI without display server
    _pystray = None

logger = logging.getLogger(__name__)


def create_tray_image(is_paused: bool = False) -> Image.Image:
    """Render a 64x64 circular tray icon (green when active, amber when paused)."""
    size = 64
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    fill_color = (245, 158, 11, 255) if is_paused else (16, 185, 129, 255)
    draw.ellipse((4, 4, size - 4, size - 4), fill=fill_color)
    draw.ellipse((18, 18, size - 18, size - 18), outline=(255, 255, 255, 230), width=5)
    return image


class FocusGuardTray:
    """Manages the Windows system tray icon and quick-action menu."""

    def __init__(
        self,
        runtime: FocusGuardRuntime,
        dashboard_url: str,
        on_quit: Callable[[], None] | None = None,
        browser_opener: Callable[[str], bool] = webbrowser.open,
    ) -> None:
        self._runtime = runtime
        self._dashboard_url = dashboard_url
        self._on_quit = on_quit
        self._browser_opener = browser_opener
        self._icon: Any = None
        self._stopped = False
        if hasattr(self._runtime, "add_pause_listener"):
            self._runtime.add_pause_listener(self.sync_icon_state)

    def sync_icon_state(self, is_paused: bool) -> None:
        """Refresh the tray icon color and menu when tracking state changes."""
        if self._icon is not None:
            self._icon.icon = create_tray_image(is_paused=is_paused)
            self._icon.update_menu()

    def open_dashboard(self) -> None:
        """Open the local web dashboard in the user's default browser."""
        logger.info("Opening FocusGuard dashboard at %s", self._dashboard_url)
        self._browser_opener(self._dashboard_url)

    def toggle_pause(self) -> None:
        """Pause or resume tracking and refresh the tray icon."""
        if self._runtime.get_status().is_paused:
            self._runtime.resume()
        else:
            self._runtime.pause()
        self.sync_icon_state(self._runtime.get_status().is_paused)

    def trigger_guard(self) -> None:
        """Run a Focus Guard check in a background thread."""
        threading.Thread(target=self._runtime.trigger_guard_now, daemon=True).start()

    def trigger_autopsy(self) -> None:
        """Run a Daily Autopsy report in a background thread."""
        threading.Thread(target=self._runtime.trigger_autopsy_now, daemon=True).start()

    def quit(self) -> None:
        """Stop the tray icon and invoke the shutdown callback once."""
        if self._stopped:
            return
        self._stopped = True
        if self._icon is not None:
            self._icon.stop()
        if self._on_quit is not None:
            self._on_quit()

    def run(self) -> None:
        """Start the system tray event loop on the current thread."""
        if _pystray is None:
            raise RuntimeError("pystray is unavailable in the current environment.")

        status = self._runtime.get_status()
        menu = _pystray.Menu(
            _pystray.MenuItem("Open Dashboard", lambda: self.open_dashboard(), default=True),
            _pystray.MenuItem(
                lambda _item: (
                    "Resume Tracking" if self._runtime.get_status().is_paused else "Pause Tracking"
                ),
                lambda: self.toggle_pause(),
            ),
            _pystray.MenuItem("Check Focus Now", lambda: self.trigger_guard()),
            _pystray.MenuItem("Generate Daily Autopsy", lambda: self.trigger_autopsy()),
            _pystray.Menu.SEPARATOR,
            _pystray.MenuItem("Quit", lambda: self.quit()),
        )

        self._icon = _pystray.Icon(
            "FocusGuard",
            create_tray_image(is_paused=status.is_paused),
            "FocusGuard",
            menu,
        )
        self._icon.run()
