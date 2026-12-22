# FocusGuard

**FocusGuard** is a local-first, privacy-preserving productivity and distraction-monitoring system for **Windows and macOS**. It captures your active foreground window in SQLite, detects context-aware distractions every 5 minutes using deterministic goal matching plus a local LLM via Ollama, surfaces live analytics in an offline Web Dashboard + System Tray / macOS Menu Bar, and generates an analytical Markdown autopsy report every night at 22:00.

## Key Features

- **100% Local & Privacy-Preserving:** Activity logs and verdict history stay on your machine in SQLite (WAL mode); LLM inference runs locally via Ollama; sensitive apps can be excluded via `FOCUS_GUARD_IGNORED_PROCESSES` (automatically matching both Windows `.exe` and macOS app names); old raw logs are automatically pruned.
- **Cross-Platform Idle & Lock-Aware Tracking:**
  - **Windows:** `pywin32`, `psutil`, and `GetLastInputInfo` for active window and idle detection.
  - **macOS:** Native PyObjC (`NSWorkspace`, `AXUIElement` + `Quartz` fallback, `CGEventSourceSecondsSinceLastEventType`), screen-lock skipping (`loginwindow` / locked session), and `NSProcessInfo` App Nap prevention so background timers never drift.
- **Context-Aware Distraction Alerts:** Combines a fast deterministic goal-keyword pre-check (`goal_matcher.py`) with local Ollama evaluation, clamping lookback windows on live goal changes and sending native **Windows Toast** (`winotify`) or **macOS Notification Center** (`osascript`) alerts when distracted.
- **System Tray / macOS Menu Bar & Offline Web Dashboard:** Manage your active goal, pause/resume tracking, trigger checks on demand, inspect today's app breakdown, and browse past reports from `http://127.0.0.1:8765` or the taskbar / menu bar icon.
- **Nightly Daily Autopsy Reports:** Aggregates daily logs using local timezone boundaries via SQL (per-app time, longest uninterrupted focus block, context-switching count) and generates `reports/YYYY-MM-DD.md` (+ optional Telegram delivery).
- **Clean Architecture & Multi-OS CI:** Built with a `src/` layout, Repository + Platform Adapter patterns, Pydantic v2 validation, `ruff`, and mocked `pytest` suites running on **Ubuntu, macOS, and Windows** in GitHub Actions.

## Architecture

```mermaid
flowchart LR
    W["OS Foreground + Idle API (Win32 / PyObjC)"] -->|"Every 15s (Active & Allowed)"| T["WindowTracker"]
    T -->|"Persist Snapshot"| DB[("SQLite WAL (ActivityRepository)")]

    RT["FocusGuardRuntime (BackgroundScheduler)"] -->|"Every 5 min"| GW["FocusGuardWorker"]
    DB -->|"Recent Logs + Live Goal"| GW
    GW -->|"Fast Keyword Check"| GM["GoalMatcher"]
    GW -->|"Ambiguous Cases (JSON Mode)"| OL["Local Ollama API"]
    OL -->|"DistractionVerdict"| GW
    GW -->|"Save Verdict"| DB
    GW -->|"If Distracted"| TN["Native Alert (winotify / osascript)"]

    RT -->|"Daily at 22:00"| AW["DailyAutopsyWorker"]
    DB -->|"Local-TZ SQL Aggregations"| AW
    AW -->|"Summary Prompt"| OL
    OL -->|"Markdown Report"| AW
    AW -->|"Save File"| MD["reports/YYYY-MM-DD.md"]
    AW -->|"Optional Webhook"| TG["Telegram Bot API"]

    UI["Web Dashboard (127.0.0.1:8765)"] <-->|"FastAPI REST"| RT
    TRAY["System Tray / macOS Menu Bar (pystray)"] <-->|"Controls & Open UI"| RT
```

## Prerequisites

1. **Windows 10/11** or **macOS 12+** (unit tests also run cleanly on Linux).
2. **Python 3.11+**
3. **Ollama** installed and running locally (`http://localhost:11434`). Pull the default models:
   ```bash
   ollama pull qwen2.5:3b
   ollama pull qwen2.5:7b
   ```

## Installation

### Windows (PowerShell)
```powershell
git clone https://github.com/ITSDeniz/context-aware-focus.git
cd context-aware-focus

python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
```

### macOS (zsh / bash)
```bash
git clone https://github.com/ITSDeniz/context-aware-focus.git
cd context-aware-focus

python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```
*(Installing on macOS automatically pulls the native PyObjC frameworks via `sys_platform == 'darwin'` markers.)*

## macOS Permissions Setup

FocusGuard captures active app names (`Discord`, `Google Chrome`, `Code`) on macOS out of the box with no extra permissions. To also capture **window titles** (recommended for accurate browser/editor tracking):

1. Open **System Settings → Privacy & Security → Accessibility**.
2. Click **`+`** and enable your terminal app (e.g., **Terminal**, **iTerm2**, or **VS Code**).
3. Restart `focus-guard`.
4. *(Optional)* If macOS prompts to allow notifications from **Script Editor** or your terminal the first time an alert fires, click **Allow**.

## Configuration

Copy `.env.example` to `.env` and customize your defaults:

```bash
# Windows: copy .env.example .env
# macOS:   cp .env.example .env
```

| Variable | Default | Description |
| --- | --- | --- |
| `FOCUS_GUARD_GOAL` | `Deep work on focused software engineering tasks` | Initial focus objective (can be updated live in Dashboard) |
| `FOCUS_GUARD_DB_PATH` | `data/focus_guard.db` | SQLite database file path |
| `FOCUS_GUARD_REPORTS_DIR` | `reports` | Output directory for daily Markdown reports |
| `FOCUS_GUARD_TRACKER_INTERVAL_SECONDS` | `15` | Active window polling interval (seconds) |
| `FOCUS_GUARD_IDLE_THRESHOLD_SECONDS` | `300` | Skip logging after this many idle seconds (`0` disables) |
| `FOCUS_GUARD_IGNORED_PROCESSES` | `["1password.exe", "bitwarden.exe", "keepassxc.exe"]` | Process names excluded for privacy (matches with or without `.exe`) |
| `FOCUS_GUARD_RETENTION_DAYS` | `30` | Days to keep raw activity logs in SQLite |
| `FOCUS_GUARD_GUARD_INTERVAL_MINUTES` | `5` | Distraction check interval (minutes) |
| `FOCUS_GUARD_LOOKBACK_MINUTES` | `5` | Activity window sent to the guard model (minutes) |
| `FOCUS_GUARD_AUTOPSY_HOUR` | `22` | Hour (0–23) for the nightly autopsy job |
| `FOCUS_GUARD_AUTOPSY_MINUTE` | `0` | Minute (0–59) for the nightly autopsy job |
| `FOCUS_GUARD_OLLAMA_BASE_URL` | `http://localhost:11434` | Local Ollama REST API URL |
| `FOCUS_GUARD_OLLAMA_GUARD_MODEL` | `qwen2.5:3b` | Lightweight model for 5-minute checks |
| `FOCUS_GUARD_OLLAMA_AUTOPSY_MODEL` | `qwen2.5:7b` | Larger model for nightly Markdown reports |
| `FOCUS_GUARD_OLLAMA_TIMEOUT_SECONDS` | `60` | HTTP timeout for Ollama requests |
| `FOCUS_GUARD_TELEGRAM_BOT_TOKEN` | `""` | Optional Telegram bot token |
| `FOCUS_GUARD_TELEGRAM_CHAT_ID` | `""` | Optional Telegram chat ID |
| `FOCUS_GUARD_WEB_HOST` | `127.0.0.1` | Bind host for the local Web Dashboard |
| `FOCUS_GUARD_WEB_PORT` | `8765` | Bind port for the local Web Dashboard |
| `FOCUS_GUARD_LOG_LEVEL` | `INFO` | Logging verbosity (`DEBUG`, `INFO`, `WARNING`, etc.) |

## Usage

Make sure Ollama is running (`ollama serve`), then launch FocusGuard:

```bash
# Start Background Runtime + Local Web Dashboard (http://127.0.0.1:8765) + System Tray / Menu Bar
focus-guard
```

Other CLI modes:

```bash
# Run Background Runtime + Web Dashboard without the Tray / Menu Bar icon
focus-guard --headless

# Run a single Focus Guard check and exit
focus-guard --once-guard

# Generate today's Daily Autopsy report immediately and exit
focus-guard --once-autopsy
```

## Development & Testing

```bash
ruff check .
ruff format --check .
pytest --cov=focus_guard --cov-report=term-missing
```

## Project Structure

```text
focus-guard/
├── .github/
│   ├── workflows/ci.yml
│   └── PULL_REQUEST_TEMPLATE.md
├── src/focus_guard/
│   ├── config.py
│   ├── main.py
│   ├── notifications.py
│   ├── runtime.py
│   ├── db/
│   │   ├── models.py
│   │   └── repository.py
│   ├── tracker/
│   │   ├── __init__.py
│   │   ├── base.py
│   │   ├── macos.py
│   │   └── windows.py
│   ├── llm/
│   │   ├── goal_matcher.py
│   │   └── ollama_client.py
│   ├── tray/
│   │   └── app.py
│   ├── web/
│   │   ├── api.py
│   │   └── static/
│   └── workers/
│       ├── guard_worker.py
│       └── autopsy_worker.py
├── tests/
├── .env.example
├── LICENSE
├── pyproject.toml
└── README.md
```
