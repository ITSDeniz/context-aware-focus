# FocusGuard

**FocusGuard** is a local-first, privacy-preserving productivity and distraction-monitoring system for Windows. It captures your active foreground window in SQLite, detects context-aware distractions every 5 minutes using a lightweight local LLM via Ollama, surfaces live analytics in a local Web Dashboard + Windows System Tray, and generates an analytical Markdown autopsy report every night at 22:00.

## Key Features

- **100% Local & Privacy-Preserving:** Activity logs and verdict history stay on your machine in SQLite; LLM inference runs locally via Ollama; sensitive apps can be excluded via `FOCUS_GUARD_IGNORED_PROCESSES`; old raw logs are automatically pruned.
- **Idle-Aware Window Tracking:** Uses `pywin32`, `psutil`, and Windows `GetLastInputInfo` to capture active process/window titles every 15 seconds while automatically skipping AFK/idle periods.
- **Context-Aware Distraction Alerts:** Evaluates the last 15 minutes against your live focus goal every 5 minutes and triggers native Windows Toast notifications (`winotify`) when distracted.
- **Windows System Tray & Offline Web Dashboard:** Manage your active goal, pause/resume tracking, trigger checks on demand, inspect today's app breakdown, and browse past reports from `http://127.0.0.1:8765` or the taskbar tray icon.
- **Nightly Daily Autopsy Reports:** Aggregates daily logs using local timezone boundaries via SQL (per-app time, longest uninterrupted focus block, context-switching count) and generates `reports/YYYY-MM-DD.md` (+ optional Telegram delivery).
- **Clean Architecture & CI:** Built with a `src/` layout, Repository pattern, Pydantic v2 validation, `ruff`, and mocked `pytest` suites with coverage reporting on Linux CI.

## Architecture

```mermaid
flowchart LR
    W["Windows Foreground + Idle API"] -->|"Every 15s (Active & Allowed)"| T["WindowTracker"]
    T -->|"Persist Snapshot"| DB[("SQLite (ActivityRepository)")]

    RT["FocusGuardRuntime (BackgroundScheduler)"] -->|"Every 5 min"| GW["FocusGuardWorker"]
    DB -->|"Last 15m Logs + Live Goal"| GW
    GW -->|"JSON Mode (qwen2.5:3b)"| OL["Local Ollama API"]
    OL -->|"DistractionVerdict"| GW
    GW -->|"Save Verdict"| DB
    GW -->|"If Distracted"| TN["Windows Toast (winotify)"]

    RT -->|"Daily at 22:00"| AW["DailyAutopsyWorker"]
    DB -->|"Local-TZ SQL Aggregations"| AW
    AW -->|"Summary Prompt (qwen2.5:7b)"| OL
    OL -->|"Markdown Report"| AW
    AW -->|"Save File"| MD["reports/YYYY-MM-DD.md"]
    AW -->|"Optional Webhook"| TG["Telegram Bot API"]

    UI["Web Dashboard (127.0.0.1:8765)"] <-->|"FastAPI REST"| RT
    TRAY["Windows System Tray (pystray)"] <-->|"Controls & Open UI"| RT
```

## Prerequisites

1. **Windows 10/11** (for active window capture, idle detection, Toast notifications, and System Tray; unit tests run on both Windows and Linux).
2. **Python 3.11+**
3. **Ollama** installed and running locally (`http://localhost:11434`). Pull the default models:
   ```powershell
   ollama pull qwen2.5:3b
   ollama pull qwen2.5:7b
   ```

## Installation

```powershell
git clone https://github.com/ITSDeniz/context-aware-focus.git
cd context-aware-focus

python -m venv .venv
.venv\Scripts\activate

pip install -e ".[dev]"
```

*(If you use `uv`: `uv venv .venv && uv pip install -e ".[dev]"`.)*

## Configuration

Copy `.env.example` to `.env` and customize your defaults:

```powershell
copy .env.example .env
```

| Variable | Default | Description |
| --- | --- | --- |
| `FOCUS_GUARD_GOAL` | `Deep work on focused software engineering tasks` | Initial focus objective (can be updated live in Dashboard) |
| `FOCUS_GUARD_DB_PATH` | `data/focus_guard.db` | SQLite database file path |
| `FOCUS_GUARD_REPORTS_DIR` | `reports` | Output directory for daily Markdown reports |
| `FOCUS_GUARD_TRACKER_INTERVAL_SECONDS` | `15` | Active window polling interval (seconds) |
| `FOCUS_GUARD_IDLE_THRESHOLD_SECONDS` | `60` | Skip logging after this many idle seconds (`0` disables) |
| `FOCUS_GUARD_IGNORED_PROCESSES` | `["1password.exe", "bitwarden.exe", "keepassxc.exe"]` | Process names excluded for privacy |
| `FOCUS_GUARD_RETENTION_DAYS` | `30` | Days to keep raw activity logs in SQLite |
| `FOCUS_GUARD_GUARD_INTERVAL_MINUTES` | `5` | Distraction check interval (minutes) |
| `FOCUS_GUARD_LOOKBACK_MINUTES` | `15` | Activity window sent to the guard model (minutes) |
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

```powershell
# Start Background Runtime + Local Web Dashboard (http://127.0.0.1:8765) + Windows System Tray
focus-guard
```

Other CLI modes:

```powershell
# Run Background Runtime + Web Dashboard without the System Tray icon
focus-guard --headless

# Run a single Focus Guard check and exit
focus-guard --once-guard

# Generate today's Daily Autopsy report immediately and exit
focus-guard --once-autopsy
```

## Development & Testing

```powershell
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
│   ├── runtime.py
│   ├── db/
│   │   ├── models.py
│   │   └── repository.py
│   ├── tracker/
│   │   └── windows.py
│   ├── llm/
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
