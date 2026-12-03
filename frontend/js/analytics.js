// FreshGuard Analytics Controller (Real Database Analytics)

document.addEventListener("DOMContentLoaded", async () => {
  const user = await Auth.ready();
  if (!user) return;

  try {
    const [foods, analytics] = await Promise.all([API.getFoods(), API.getAnalytics()]);
    calculateStats(foods, analytics);
    renderAnalyticsCharts(analytics);
  } catch (err) {
    console.error("Analytics load error:", err);
    document.getElementById("an-fresh-rate").textContent = "N/A";
    document.getElementById("an-spoil-rate").textContent = "N/A";
    document.getElementById("an-waste-rate").textContent = "N/A";
    document.getElementById("an-avg-life").textContent = "N/A";
    document.getElementById("an-compliance").textContent = "N/A";
  }
});

function calculateStats(foods, analytics) {
  const total = foods.length;
  if (total === 0) {
    document.getElementById("an-fresh-rate").textContent = "0%";
    document.getElementById("an-spoil-rate").textContent = "0%";
    document.getElementById("an-waste-rate").textContent = "0%";
    document.getElementById("an-avg-life").textContent = "0 days";
    document.getElementById("an-compliance").textContent = `${analytics.compliance_index ?? 100}%`;
    return;
  }

  const fresh = foods.filter((f) => ["Fresh", "Good", "Acceptable"].includes(f.status)).length;
  const spoiled = foods.filter((f) => f.status === "Spoiled").length;
  const near = foods.filter((f) => f.status === "Near Spoilage").length;

  const freshRate = ((fresh / total) * 100).toFixed(1);
  const spoilRate = ((spoiled / total) * 100).toFixed(1);
  const wasteRate = (((near * 0.5 + spoiled) / total) * 100).toFixed(1);

  const withExp = foods.filter((f) => f.shelfLifeRemainingDays != null);
  const avgLife =
    withExp.length > 0
      ? (withExp.reduce((sum, f) => sum + f.shelfLifeRemainingDays, 0) / withExp.length).toFixed(1)
      : "0.0";

  document.getElementById("an-fresh-rate").textContent = `${freshRate}%`;
  document.getElementById("an-spoil-rate").textContent = `${spoilRate}%`;
  document.getElementById("an-waste-rate").textContent = `${wasteRate}%`;
  document.getElementById("an-avg-life").textContent = `${avgLife} days`;
  document.getElementById("an-compliance").textContent = `${analytics.compliance_index ?? 100}%`;
}

function renderAnalyticsCharts(analytics) {
  const isDark = document.body.getAttribute("data-theme") === "dark";
  const gridColor = isDark ? "#374151" : "#e2e8f0";
  const textColor = isDark ? "#9ca3af" : "#64748b";

  Chart.defaults.color = textColor;
  Chart.defaults.borderColor = gridColor;

  const trend = analytics.freshness_trend || [];
  const trendLabels = trend.length > 0 ? trend.map((t) => t.date) : ["No Scans"];
  const trendScores = trend.length > 0 ? trend.map((t) => t.score) : [0];
  const trendSpoil = trend.length > 0 ? trend.map((t) => t.spoilage_rate) : [0];

  // 1. Freshness Score Trend
  new Chart(document.getElementById("an-chart-fresh-trend").getContext("2d"), {
    type: "line",
    data: {
      labels: trendLabels,
      datasets: [
        {
          label: "Avg Freshness Score (%)",
          data: trendScores,
          borderColor: "#10b981",
          backgroundColor: "rgba(16, 185, 129, 0.08)",
          tension: 0.3,
          borderWidth: 3,
          fill: true,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      scales: { y: { min: 0, max: 100 } },
    },
  });

  // 2. Spoilage Rate Trend
  new Chart(document.getElementById("an-chart-spoil-trend").getContext("2d"), {
    type: "line",
    data: {
      labels: trendLabels,
      datasets: [
        {
          label: "Spoilage Rate (%)",
          data: trendSpoil,
          borderColor: "#ef4444",
          backgroundColor: "rgba(239, 68, 68, 0.1)",
          tension: 0.3,
          borderWidth: 2,
          fill: true,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      scales: { y: { min: 0, max: 100 } },
    },
  });

  // 3. Category Quality Breakdown
  const catRows = analytics.spoilage_risk || [];
  new Chart(document.getElementById("an-chart-cat-quality").getContext("2d"), {
    type: "bar",
    data: {
      labels: catRows.length > 0 ? catRows.map((c) => c.category) : ["No Data"],
      datasets: [
        {
          label: "Fresh / Good (%)",
          data: catRows.length > 0 ? catRows.map((c) => c.good_rate) : [0],
          backgroundColor: "#10b981",
          borderRadius: 4,
        },
        {
          label: "Spoiled / At Risk (%)",
          data: catRows.length > 0 ? catRows.map((c) => c.risk) : [0],
          backgroundColor: "#f97316",
          borderRadius: 4,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      scales: { y: { min: 0, max: 100, stacked: true }, x: { stacked: true } },
    },
  });

  // 4. Shelf-Life Distribution
  const shelfRows = analytics.shelf_life_distribution || [];
  new Chart(document.getElementById("an-chart-waste-reduction").getContext("2d"), {
    type: "bar",
    data: {
      labels: shelfRows.length > 0 ? shelfRows.map((s) => s.range) : ["No Expiry Dates"],
      datasets: [
        {
          label: "Batches by Remaining Shelf Life",
          data: shelfRows.length > 0 ? shelfRows.map((s) => s.count) : [0],
          backgroundColor: "#6366f1",
          borderRadius: 6,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
    },
  });

  // 5. Storage Performance Compliance (Radar)
  const zones = analytics.storage_zones || [];
  new Chart(document.getElementById("an-chart-storage-perf").getContext("2d"), {
    type: "radar",
    data: {
      labels: zones.length > 0 ? zones.map((z) => z.zone_name) : ["No Zones"],
      datasets: [
        {
          label: "Compliance Score (%)",
          data: zones.length > 0 ? zones.map((z) => z.compliance_score) : [0],
          borderColor: "#6366f1",
          backgroundColor: "rgba(99, 102, 241, 0.1)",
          borderWidth: 2,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      scales: {
        r: {
          grid: { color: gridColor },
          angleLines: { color: gridColor },
          pointLabels: { color: textColor },
          min: 0,
          max: 100,
        },
      },
    },
  });

  // 6. Prediction Status Counts
  const qualDist = analytics.quality_distribution || [];
  new Chart(document.getElementById("an-chart-shelf-accuracy").getContext("2d"), {
    type: "bar",
    data: {
      labels: qualDist.length > 0 ? qualDist.map((q) => q.status) : ["No Predictions"],
      datasets: [
        {
          label: "Prediction Scan Count",
          data: qualDist.length > 0 ? qualDist.map((q) => q.count) : [0],
          backgroundColor: "#10b981",
          borderRadius: 6,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
    },
  });
}
