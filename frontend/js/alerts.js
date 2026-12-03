// FreshGuard Alerts Page Controller (Real Backend + Persistent User Read/Dismiss State)

let alertsData = [];
let activeAlertFilters = {
  search: "",
  severity: "All",
};

document.addEventListener("DOMContentLoaded", async () => {
  const user = await Auth.ready();
  if (!user) return;

  await loadAlerts();

  const searchInput = document.getElementById("alert-search");
  const severityFilter = document.getElementById("filter-alert-severity");
  const markAllBtn = document.getElementById("alerts-mark-all-btn");

  if (searchInput) {
    searchInput.addEventListener("input", (e) => {
      activeAlertFilters.search = e.target.value.trim().toLowerCase();
      renderAlerts();
    });
  }

  if (severityFilter) {
    severityFilter.addEventListener("change", (e) => {
      activeAlertFilters.severity = e.target.value;
      renderAlerts();
    });
  }

  if (markAllBtn) {
    markAllBtn.addEventListener("click", async () => {
      try {
        await API.markAllAlertsRead();
        alertsData.forEach((a) => (a.read = true));
        renderAlerts();
        if (typeof refreshNavbarNotifications === "function") {
          await refreshNavbarNotifications();
        }
      } catch (err) {
        alert(`Failed to update alerts: ${err.message}`);
      }
    });
  }

  window.AlertsPage = {
    handleSearch: (value) => {
      activeAlertFilters.search = value;
      if (searchInput) searchInput.value = value;
      renderAlerts();
    },
  };
});

async function loadAlerts() {
  const container = document.getElementById("alerts-list-container");
  if (container) {
    container.innerHTML = `<div class="card-freshguard text-center" style="padding: 3rem;">Loading alerts...</div>`;
  }
  try {
    alertsData = await API.getAlerts();
    renderAlerts();
  } catch (err) {
    if (container) {
      container.innerHTML = `<div class="card-freshguard text-center" style="padding: 3rem; color: var(--spoiled);">Failed to load alerts: ${escapeHtml(err.message)}</div>`;
    }
  }
}

function renderAlerts() {
  const container = document.getElementById("alerts-list-container");
  if (!container) return;

  const filtered = alertsData.filter((alert) => {
    const matchesSearch =
      String(alert.target || "").toLowerCase().includes(activeAlertFilters.search) ||
      String(alert.title || "").toLowerCase().includes(activeAlertFilters.search) ||
      String(alert.type || "").toLowerCase().includes(activeAlertFilters.search);

    const matchesSev = activeAlertFilters.severity === "All" || alert.level === activeAlertFilters.severity;
    return matchesSearch && matchesSev;
  });

  if (filtered.length === 0) {
    container.innerHTML = `
      <div class="card-freshguard text-center" style="padding: 4rem 2rem; border-style: dashed;">
        <i class="fa-solid fa-bell-slash text-muted" style="font-size: 3rem; margin-bottom: 1rem; opacity: 0.5;"></i>
        <h4>No Alerts Logged</h4>
        <p class="text-muted" style="font-size: 0.85rem; max-width: 320px; margin: 0.5rem auto 0;">All monitored batches and predictions look clean.</p>
      </div>
    `;
    return;
  }

  container.innerHTML = filtered
    .map((alert) => {
      const isUnread = !alert.read ? "unread" : "";
      const levelClass = (alert.level || "information").toLowerCase();

      let iconClass = "fa-circle-info";
      if (alert.level === "Critical") iconClass = "fa-triangle-exclamation";
      else if (alert.level === "Warning") iconClass = "fa-circle-exclamation";

      const encodedId = encodeURIComponent(alert.id);
      return `
      <div class="alert-item-card ${isUnread} level-${levelClass}">
        <div class="alert-icon-big ${levelClass}">
          <i class="fa-solid ${iconClass}"></i>
        </div>
        <div class="alert-body-text">
          <div class="alert-header-row">
            <span class="alert-title-text">${escapeHtml(alert.title)}</span>
            <span class="alert-meta-tag text-${levelClass}">${escapeHtml(alert.level)}</span>
          </div>
          <div style="font-size: 0.85rem; font-weight: 600; margin-bottom: 2px;">Target: ${escapeHtml(alert.target)}</div>
          <p style="font-size: 0.82rem; color: var(--text-muted); margin-bottom: 6px;">${escapeHtml(alert.details)}</p>
          <span style="font-size: 0.72rem; color: var(--text-muted);"><i class="fa-regular fa-clock"></i> ${escapeHtml(alert.timestamp)}</span>
        </div>
        <div class="alert-action-btn-row">
          ${
            !alert.read
              ? `<button class="table-action-btn" title="Mark as read" onclick="markAlertAsRead(decodeURIComponent('${encodedId}'))"><i class="fa-solid fa-check"></i></button>`
              : `<button class="table-action-btn" title="Mark as unread" onclick="markAlertAsUnread(decodeURIComponent('${encodedId}'))"><i class="fa-solid fa-envelope"></i></button>`
          }
          <button class="table-action-btn delete" title="Dismiss alert" onclick="deleteAlert(decodeURIComponent('${encodedId}'))">
            <i class="fa-solid fa-trash-can"></i>
          </button>
        </div>
      </div>
    `;
    })
    .join("");
}

window.markAlertAsRead = async (id) => {
  try {
    await API.updateAlertState(id, { read: true });
    const a = alertsData.find((item) => item.id === id);
    if (a) a.read = true;
    renderAlerts();
    if (typeof refreshNavbarNotifications === "function") await refreshNavbarNotifications();
  } catch (err) {
    alert(err.message);
  }
};

window.markAlertAsUnread = async (id) => {
  try {
    await API.updateAlertState(id, { read: false });
    const a = alertsData.find((item) => item.id === id);
    if (a) a.read = false;
    renderAlerts();
    if (typeof refreshNavbarNotifications === "function") await refreshNavbarNotifications();
  } catch (err) {
    alert(err.message);
  }
};

window.deleteAlert = async (id) => {
  try {
    await API.updateAlertState(id, { dismissed: true });
    alertsData = alertsData.filter((a) => a.id !== id);
    renderAlerts();
    if (typeof refreshNavbarNotifications === "function") await refreshNavbarNotifications();
  } catch (err) {
    alert(err.message);
  }
};
