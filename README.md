# FocusGuard

**FocusGuard** is a local-first, privacy-preserving productivity and distraction-monitoring system for Windows. It tracks your active foreground window locally in SQLite, evaluates context-aware distractions every 5 minutes using a lightweight local LLM via Ollama, and generates an analytical Markdown autopsy report every night at 22:00.

## Key Features

- **100% Local & Privacy-Preserving:** Activity logs stay on your machine in SQLite; LLM inference runs locally via Ollama—no cloud telemetry or third-party tracking.
- **Context-Aware Distraction Detection:** Uses `pywin32` and `psutil` to capture the active process and window title every 15 seconds, then evaluates the last 15 minutes against your stated focus goal every 5 minutes.
- **Native Windows Toast Alerts:** Sends non-intrusive Windows Toast notifications (`winotify`) with a constructive nudge when distraction is detected.
- **Nightly Daily Autopsy Reports:** Aggregates daily logs via SQL (per-app time, longest uninterrupted focus block, context-switching count) and feeds only the aggregated summary to a larger local LLM to generate `reports/YYYY-MM-DD.md`.
- **Optional Telegram Delivery:** Optionally forwards your nightly Markdown report to a Telegram chat via Bot API.
- **Clean Architecture & CI:** Built with a `src/` layout, Repository pattern, Pydantic v2 settings/validation, `ruff`, and mocked `pytest` suites that run cleanly on Linux CI.

## Architecture

```mermaid
flowchart LR
    W["Windows Foreground API (pywin32 + psutil)"] -->|"Every 15s"| T["WindowTracker"]
    T -->|"Persist Snapshot"| DB[("SQLite (ActivityRepository)")]

    S["APScheduler"] -->|"Every 5 min"| GW["FocusGuardWorker"]
    DB -->|"Last 15m Logs"| GW
    GW -->|"JSON Mode (qwen2.5:3b)"| OL["Local Ollama API"]
    OL -->|"DistractionVerdict"| GW
    GW -->|"If Distracted"| TN["Windows Toast (winotify)"]

    S -->|"Daily at 22:00"| AW["DailyAutopsyWorker"]
    DB -->|"SQL Aggregations"| AW
    AW -->|"Summary Prompt (qwen2.5:7b)"| OL
    OL -->|"Markdown Report"| AW
    AW -->|"Save File"| MD["reports/YYYY-MM-DD.md"]
    AW -->|"Optional Webhook"| TG["Telegram Bot API"]
```

## Prerequisites

1. **Windows 10/11** (for active window capture and Toast notifications; unit tests run on both Windows and Linux).
2. **Python 3.11+**
3. **Ollama** installed and running locally (`http://localhost:11434`). Pull the default models:
   ```powershell
   ollama pull qwen2.5:3b
   ollama pull qwen2.5:7b
   ```

## Installation

Clone the repository and install it inside a virtual environment:

```powershell
git clone https://github.com/ITSDeniz/context-aware-focus.git
cd context-aware-focus

python -m venv .venv
.venv\Scripts\activate

pip install -e ".[dev]"
```

*(If you use `uv`: `uv venv .venv && uv pip install -e ".[dev]"`.)*

## Configuration

Copy `.env.example` to `.env` and customize your goal, intervals, models, or optional Telegram credentials:

```powershell
copy .env.example .env
```

| Variable | Default | Description |
| --- | --- | --- |
| `FOCUS_GUARD_GOAL` | `Deep work on focused software engineering tasks` | Active objective used to judge distraction |
| `FOCUS_GUARD_DB_PATH` | `data/focus_guard.db` | SQLite database file path |
| `FOCUS_GUARD_REPORTS_DIR` | `reports` | Output directory for daily Markdown reports |
| `FOCUS_GUARD_TRACKER_INTERVAL_SECONDS` | `15` | Active window polling interval (seconds) |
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
| `FOCUS_GUARD_LOG_LEVEL` | `INFO` | Logging verbosity (`DEBUG`, `INFO`, `WARNING`, etc.) |

## Usage

Make sure Ollama is running (`ollama serve`), then start FocusGuard:

```powershell
# Start the background scheduler (tracker + 5-min guard + 22:00 autopsy)
focus-guard
```

You can also run it via Python module or trigger one-off jobs for testing:

```powershell
# Run via module
python -m focus_guard.main

# Run a single Focus Guard check and exit
focus-guard --once-guard

# Generate today's Daily Autopsy report immediately and exit
focus-guard --once-autopsy
```

## Development & Testing

Run linting, formatting checks, and unit tests:

```powershell
ruff check .
ruff format --check .
pytest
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
│   ├── db/
│   │   ├── models.py
│   │   └── repository.py
│   ├── tracker/
│   │   └── windows.py
│   ├── llm/
│   │   └── ollama_client.py
│   └── workers/
│       ├── guard_worker.py
│       └── autopsy_worker.py
├── tests/
├── .env.example
├── pyproject.toml
└── README.md
```