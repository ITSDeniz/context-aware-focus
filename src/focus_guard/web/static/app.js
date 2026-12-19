const statusBadge = document.getElementById("status-badge");
const statusDot = document.getElementById("status-dot");
const modelInfo = document.getElementById("model-info");
const togglePauseBtn = document.getElementById("toggle-pause-btn");
const runGuardBtn = document.getElementById("run-guard-btn");
const runAutopsyBtn = document.getElementById("run-autopsy-btn");
const goalForm = document.getElementById("goal-form");
const goalInput = document.getElementById("goal-input");
const feedbackEl = document.getElementById("action-feedback");
const reportSelect = document.getElementById("report-select");
const reportContent = document.getElementById("report-content");

let currentPaused = false;

function escapeHtml(value) {
    return String(value ?? "")
        .replaceAll("&", "&amp;")
        .replaceAll("<", "&lt;")
        .replaceAll(">", "&gt;")
        .replaceAll('"', "&quot;")
        .replaceAll("'", "&#39;");
}

function formatDuration(totalSeconds) {
    if (!totalSeconds) return "0m";
    const hours = Math.floor(totalSeconds / 3600);
    const minutes = Math.round((totalSeconds % 3600) / 60);
    return hours > 0 ? `${hours}h ${minutes}m` : `${minutes}m`;
}

function showFeedback(message) {
    feedbackEl.textContent = message;
    setTimeout(() => {
        if (feedbackEl.textContent === message) {
            feedbackEl.textContent = "";
        }
    }, 4000);
}

async function fetchJson(url, options = {}) {
    const response = await fetch(url, options);
    if (!response.ok) {
        const err = await response.json().catch(() => ({}));
        throw new Error(err.detail || `Request failed (${response.status})`);
    }
    return response.json();
}

async function refreshStatus() {
    const status = await fetchJson("/api/status");
    currentPaused = status.is_paused;

    statusBadge.textContent = currentPaused ? "Paused" : "Active";
    statusBadge.classList.toggle("paused", currentPaused);
    statusDot.classList.toggle("paused", currentPaused);
    togglePauseBtn.textContent = currentPaused ? "Resume" : "Pause";
    modelInfo.textContent = `Guard: ${status.guard_model} | Autopsy: ${status.autopsy_model} (${status.autopsy_time})`;

    if (document.activeElement !== goalInput) {
        goalInput.value = status.goal;
    }
}

async function refreshSummary() {
    const summary = await fetchJson("/api/summary/today");
    document.getElementById("kpi-total").textContent = formatDuration(summary.total_tracked_seconds);
    document.getElementById("kpi-longest").textContent = formatDuration(summary.longest_focus_block_seconds);
    document.getElementById("kpi-longest-app").textContent = summary.longest_focus_process || "—";
    document.getElementById("kpi-switches").textContent = String(summary.context_switch_count);

    const container = document.getElementById("app-breakdown");
    if (!summary.app_breakdown.length) {
        container.innerHTML = '<p class="empty-state">No activity recorded today yet.</p>';
        return;
    }

    const maxSeconds = Math.max(...summary.app_breakdown.map((item) => item.total_seconds), 1);
    container.innerHTML = summary.app_breakdown
        .map((item) => {
            const pct = Math.round((item.total_seconds / maxSeconds) * 100);
            return `
        <div>
          <div class="app-item-top">
            <span>${escapeHtml(item.process_name)}</span>
            <span>${formatDuration(item.total_seconds)}</span>
          </div>
          <div class="bar-track"><div class="bar-fill" style="width: ${pct}%"></div></div>
        </div>
      `;
        })
        .join("");
}

async function refreshChecks() {
    const checks = await fetchJson("/api/checks/recent?limit=15");
    const rateEl = document.getElementById("kpi-focus-rate");

    if (!checks.length) {
        rateEl.textContent = "—";
        document.getElementById("checks-list").innerHTML =
            '<p class="empty-state">No focus checks recorded yet.</p>';
        return;
    }

    const focusedCount = checks.filter((c) => !c.is_distracted).length;
    rateEl.textContent = `${Math.round((focusedCount / checks.length) * 100)}%`;

    document.getElementById("checks-list").innerHTML = checks
        .map((check) => {
            const time = new Date(check.timestamp).toLocaleTimeString([], {
                hour: "2-digit",
                minute: "2-digit",
            });
            const pillClass = check.is_distracted ? "pill-distracted" : "pill-focused";
            const label = check.is_distracted ? "Distracted" : "Focused";
            const pct = Math.round(check.confidence * 100);
            return `
        <div class="check-item">
          <div class="check-meta">
            <span class="${pillClass}">${label} (${pct}%)</span>
            <span>${time}</span>
          </div>
          <div>${escapeHtml(check.reason)}</div>
        </div>
      `;
        })
        .join("");
}

async function refreshReports() {
    const reports = await fetchJson("/api/reports");
    if (!reports.length) {
        reportSelect.innerHTML = '<option value="">No reports available</option>';
        reportContent.textContent = "No Daily Autopsy reports generated yet.";
        return;
    }

    const previous = reportSelect.value;
    reportSelect.innerHTML = reports
        .map((r) => {
            const safeDate = escapeHtml(r.report_date);
            return `<option value="${safeDate}">${safeDate}</option>`;
        })
        .join("");

    if (previous && reports.some((r) => r.report_date === previous)) {
        reportSelect.value = previous;
    }
    await loadSelectedReport();
}

async function loadSelectedReport() {
    const selected = reportSelect.value;
    if (!selected) return;
    const detail = await fetchJson(`/api/reports/${selected}`);
    reportContent.textContent = detail.content;
}

async function refreshAll() {
    await Promise.all([refreshStatus(), refreshSummary(), refreshChecks(), refreshReports()]);
}

goalForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
        await fetchJson("/api/goal", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ goal: goalInput.value }),
        });
        showFeedback("Focus goal updated.");
        await refreshStatus();
    } catch (err) {
        showFeedback(err.message);
    }
});

togglePauseBtn.addEventListener("click", async () => {
    const endpoint = currentPaused ? "/api/tracking/resume" : "/api/tracking/pause";
    await fetchJson(endpoint, { method: "POST" });
    showFeedback(currentPaused ? "Tracking resumed." : "Tracking paused.");
    await refreshStatus();
});

runGuardBtn.addEventListener("click", async () => {
    runGuardBtn.disabled = true;
    showFeedback("Running Focus Guard check...");
    try {
        const res = await fetchJson("/api/actions/guard", { method: "POST" });
        showFeedback(res.executed ? "Focus check complete." : "No recent logs to evaluate.");
        await refreshChecks();
    } finally {
        runGuardBtn.disabled = false;
    }
});

runAutopsyBtn.addEventListener("click", async () => {
    runAutopsyBtn.disabled = true;
    showFeedback("Generating Daily Autopsy report...");
    try {
        const res = await fetchJson("/api/actions/autopsy", { method: "POST" });
        showFeedback(res.generated ? "Daily report generated." : "No tracked activity for today.");
        await refreshReports();
    } finally {
        runAutopsyBtn.disabled = false;
    }
});

reportSelect.addEventListener("change", loadSelectedReport);

refreshAll();
setInterval(refreshAll, 15000);