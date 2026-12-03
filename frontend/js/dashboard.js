// FreshGuard Dashboard Controller (Real Backend Data Only)

document.addEventListener("DOMContentLoaded", async () => {
  const user = await Auth.ready();
  if (!user) return;

  const titleEl = document.getElementById("welcome-title");
  if (titleEl) {
    const hours = new Date().getHours();
    let salutation = "Good Morning";
    if (hours >= 12 && hours < 17) salutation = "Good Afternoon";
    if (hours >= 17) salutation = "Good Evening";
    titleEl.textContent = `${salutation}, ${user.full_name || "User"}`;
  }

  try {
    const [summary, foods, alerts] = await Promise.all([
      API.getDashboardSummary(),
      API.getFoods(),
      API.getAlerts(),
    ]);

    populateSummaryCards(summary);
    populateActivityLog(alerts);

    let analytics = null;
    if (["Retail Manager", "Food Quality Inspector", "Administrator"].includes(user.role)) {
      try {
        analytics = await API.getAnalytics();
      } catch (_e) {
        analytics = null;
      }
    }
    renderDashboardCharts(summary, foods, analytics);
    populateStorageDiagnostics(analytics, alerts);
  } catch (err) {
    console.error("Dashboard load error:", err);
    const activityList = document.getElementById("dashboard-activity-list");
    if (activityList) {
      activityList.innerHTML = `<div style="color: var(--spoiled); font-size: 0.85rem;">Failed to load dashboard data: ${escapeHtml(err.message)}</div>`;
    }
  }
});

function populateSummaryCards(summary) {
  document.getElementById("stat-total-items").textContent = summary.total_items ?? 0;
  document.getElementById("stat-fresh-items").textContent = summary.fresh_items ?? 0;
  document.getElementById("stat-warning-items").textContent =
    (summary.near_spoilage_items ?? 0) + (summary.acceptable_items ?? 0);
  document.getElementById("stat-spoiled-items").textContent = summary.spoiled_items ?? 0;
  document.getElementById("stat-avg-freshness").textContent = `${summary.average_freshness ?? 0}%`;
  document.getElementById("stat-avg-shelf-life").textContent = `${summary.average_shelf_life ?? 0}d`;
}

function renderDashboardCharts(summary, foods, analytics) {
  const isDark = document.body.getAttribute("data-theme") === "dark";
  const gridColor = isDark ? "#374151" : "#e2e8f0";
  const textColor = isDark ? "#9ca3af" : "#64748b";

  Chart.defaults.color = textColor;
  Chart.defaults.borderColor = gridColor;

  // 1. Freshness Score Trend
  const trendData = analytics && analytics.freshness_trend && analytics.freshness_trend.length > 0
    ? analytics.freshness_trend
    : [{ date: "Current", score: summary.average_freshness || 0 }];
  const ctxTrend = document.getElementById("chart-freshness-trend").getContext("2d");
  new Chart(ctxTrend, {
    type: "line",
    data: {
      labels: trendData.map((d) => d.date),
      datasets: [
        {
          label: "Avg Freshness Score (%)",
          data: trendData.map((d) => d.score),
          borderColor: "#10b981",
          backgroundColor: "rgba(16, 185, 129, 0.1)",
          tension: 0.35,
          fill: true,
          borderWidth: 3,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: { y: { min: 0, max: 100 } },
    },
  });

  // 2. Food Quality Distribution
  const dist = summary.quality_distribution || {};
  const ctxQual = document.getElementById("chart-quality-dist").getContext("2d");
  new Chart(ctxQual, {
    type: "doughnut",
    data: {
      labels: ["Fresh", "Good/Acceptable", "Near Spoilage", "Spoiled", "Not Scanned"],
      datasets: [
        {
          data: [
            dist.Fresh || 0,
            (dist.Good || 0) + (dist.Acceptable || 0),
            dist["Near Spoilage"] || 0,
            dist.Spoiled || 0,
            dist["Not Scanned"] || 0,
          ],
          backgroundColor: ["#10b981", "#eab308", "#f97316", "#ef4444", "#94a3b8"],
          borderWidth: isDark ? 2 : 1,
          borderColor: isDark ? "#1f2937" : "#ffffff",
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { position: "bottom", labels: { boxWidth: 12 } } },
    },
  });

  // 3. Spoilage Risk by Category (from analytics or computed directly from user's foods)
  let riskRows = analytics && analytics.spoilage_risk ? analytics.spoilage_risk : null;
  if (!riskRows || riskRows.length === 0) {
    const byCat = {};
    foods.forEach((f) => {
      byCat[f.category] = byCat[f.category] || { total: 0, risky: 0 };
      byCat[f.category].total += 1;
      if (f.status === "Spoiled" || f.status === "Near Spoilage") byCat[f.category].risky += 1;
    });
    riskRows = Object.keys(byCat).map((cat) => ({
      category: cat,
      risk: Math.round((byCat[cat].risky / byCat[cat].total) * 100),
    }));
  }
  const ctxRisk = document.getElementById("chart-spoilage-risk").getContext("2d");
  new Chart(ctxRisk, {
    type: "bar",
    data: {
      labels: riskRows.length > 0 ? riskRows.map((r) => r.category) : ["No Scanned Categories"],
      datasets: [
        {
          label: "Spoilage Risk (%)",
          data: riskRows.length > 0 ? riskRows.map((r) => r.risk) : [0],
          backgroundColor: riskRows.map((r) => (r.risk >= 50 ? "#ef4444" : r.risk >= 20 ? "#eab308" : "#10b981")),
          borderRadius: 6,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: { y: { min: 0, max: 100 } },
    },
  });

  // 4. Shelf-Life Distribution
  let shelfCounts = { "0-2 Days": 0, "3-5 Days": 0, "6-10 Days": 0, "11+ Days": 0 };
  if (analytics && analytics.shelf_life_distribution && analytics.shelf_life_distribution.length > 0) {
    analytics.shelf_life_distribution.forEach((s) => {
      if (shelfCounts[s.range] !== undefined) shelfCounts[s.range] = s.count;
    });
  } else {
    foods.forEach((f) => {
      if (f.shelfLifeRemainingDays == null) return;
      if (f.shelfLifeRemainingDays <= 2) shelfCounts["0-2 Days"] += 1;
      else if (f.shelfLifeRemainingDays <= 5) shelfCounts["3-5 Days"] += 1;
      else if (f.shelfLifeRemainingDays <= 10) shelfCounts["6-10 Days"] += 1;
      else shelfCounts["11+ Days"] += 1;
    });
  }
  const ctxShelf = document.getElementById("chart-shelf-life-dist").getContext("2d");
  new Chart(ctxShelf, {
    type: "bar",
    indexAxis: "y",
    data: {
      labels: Object.keys(shelfCounts),
      datasets: [
        {
          label: "Batches Count",
          data: Object.values(shelfCounts),
          backgroundColor: ["#ef4444", "#f97316", "#eab308", "#10b981"],
          borderRadius: 4,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false } },
    },
  });

  // 5 & 6. Storage Zone Temperature & Humidity (from DB storage_zones or user's inventory)
  const zones = analytics && analytics.storage_zones ? analytics.storage_zones : [];
  const zoneLabels = zones.length > 0 ? zones.map((z) => z.zone_name) : foods.slice(0, 6).map((f) => f.batchId);
  const tempVals = zones.length > 0 ? zones.map((z) => z.current_temp) : foods.slice(0, 6).map((f) => f.temperature ?? 4.0);
  const humVals = zones.length > 0 ? zones.map((z) => z.current_humidity) : foods.slice(0, 6).map((f) => f.humidity ?? 70.0);

  const ctxTemp = document.getElementById("chart-storage-temp").getContext("2d");
  new Chart(ctxTemp, {
    type: "bar",
    data: {
      labels: zoneLabels.length > 0 ? zoneLabels : ["No Data"],
      datasets: [
        {
          label: "Temperature (°C)",
          data: tempVals.length > 0 ? tempVals : [0],
          backgroundColor: "#10b981",
          borderRadius: 4,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { position: "bottom", labels: { boxWidth: 12 } } },
    },
  });

  const ctxHum = document.getElementById("chart-storage-humidity").getContext("2d");
  new Chart(ctxHum, {
    type: "bar",
    data: {
      labels: zoneLabels.length > 0 ? zoneLabels : ["No Data"],
      datasets: [
        {
          label: "Humidity (%)",
          data: humVals.length > 0 ? humVals : [0],
          backgroundColor: "#6366f1",
          borderRadius: 4,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { position: "bottom", labels: { boxWidth: 12 } } },
      scales: { y: { min: 0, max: 100 } },
    },
  });
}

function populateActivityLog(alerts) {
  const container = document.getElementById("dashboard-activity-list");
  if (!container) return;

  const displayAlerts = (alerts || []).slice(0, 4);
  if (displayAlerts.length === 0) {
    container.innerHTML = `<div style="text-align: center; color: var(--text-muted); font-size: 0.85rem; padding: 1rem 0;">No recent activities recorded yet.</div>`;
    return;
  }

  container.innerHTML = displayAlerts
    .map((alert) => {
      let dotColor = "var(--primary)";
      if (alert.level === "Critical") dotColor = "var(--spoiled)";
      else if (alert.level === "Warning") dotColor = "var(--warning)";

      return `
      <div class="activity-item">
        <span class="activity-dot" style="background-color: ${dotColor};"></span>
        <div class="activity-text-wrapper">
          <div class="activity-desc"><strong>${escapeHtml(alert.target)}</strong>: ${escapeHtml(alert.title)}</div>
          <div class="activity-time">${escapeHtml(alert.timestamp)}</div>
        </div>
      </div>
    `;
    })
    .join("");
}

function populateStorageDiagnostics(analytics, alerts) {
  const diagContainer = document.getElementById("dashboard-storage-diagnostics");
  if (!diagContainer) return;

  const zones = analytics && analytics.storage_zones ? analytics.storage_zones : [];
  const flaggedZones = zones.filter((z) => z.temp_status !== "Optimal" || z.humidity_status !== "Optimal");

  if (flaggedZones.length > 0) {
    diagContainer.innerHTML = flaggedZones
      .slice(0, 3)
      .map((z) => {
        const isCrit = z.temp_status === "Critical" || z.humidity_status === "Critical";
        const borderCol = isCrit ? "var(--spoiled)" : "var(--warning)";
        return `
          <div style="padding: 8px 12px; border-left: 3px solid ${borderCol}; background-color: var(--bg-input); border-radius: 0 var(--radius-sm) var(--radius-sm) 0; font-size: 0.8rem;">
            <span style="font-weight: 700; color: ${borderCol}; text-transform: uppercase; font-size: 0.68rem; display: block;">${isCrit ? "Critical" : "Warning"}</span>
            <span style="color: var(--text-main); font-weight: 500;">${escapeHtml(z.zone_name)} (${z.current_temp}°C, ${z.current_humidity}%)</span>
          </div>
        `;
      })
      .join("");
    return;
  }

  const criticalAlerts = (alerts || []).filter((a) => a.level === "Critical" || a.level === "Warning");
  if (criticalAlerts.length > 0) {
    diagContainer.innerHTML = criticalAlerts
      .slice(0, 2)
      .map((a) => {
        const borderCol = a.level === "Critical" ? "var(--spoiled)" : "var(--warning)";
        return `
          <div style="padding: 8px 12px; border-left: 3px solid ${borderCol}; background-color: var(--bg-input); border-radius: 0 var(--radius-sm) var(--radius-sm) 0; font-size: 0.8rem;">
            <span style="font-weight: 700; color: ${borderCol}; text-transform: uppercase; font-size: 0.68rem; display: block;">${escapeHtml(a.level)}</span>
            <span style="color: var(--text-main); font-weight: 500;">${escapeHtml(a.title)} - ${escapeHtml(a.target)}</span>
          </div>
        `;
      })
      .join("");
    return;
  }

  diagContainer.innerHTML = `
    <div style="display: flex; align-items: center; gap: 10px; color: var(--primary); font-size: 0.85rem;">
      <i class="fa-solid fa-circle-check" style="font-size: 1.25rem;"></i>
      <span>All monitored parameters are within normal range.</span>
    </div>
  `;
}
