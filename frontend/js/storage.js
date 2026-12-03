// FreshGuard Storage Sensors Controller (Real Database Storage Zones + User Inventory)

let tempChartInstance = null;
let humChartInstance = null;
let zonesCache = [];
let foodsCache = [];

document.addEventListener("DOMContentLoaded", async () => {
  const user = await Auth.ready();
  if (!user) return;

  const zoneSelector = document.getElementById("storage-zone-selector");
  const detailBtn = document.getElementById("view-zone-details-btn");

  try {
    const [zones, foods] = await Promise.all([API.getStorageZones(), API.getFoods()]);
    zonesCache = zones;
    foodsCache = foods;

    if (zoneSelector && zones.length > 0) {
      zoneSelector.innerHTML = zones
        .map((z) => `<option value="${escapeHtml(z.zone_name)}">${escapeHtml(z.zone_name)}</option>`)
        .join("");
      zoneSelector.addEventListener("change", (e) => loadZoneData(e.target.value));
      loadZoneData(zoneSelector.value);
    }
  } catch (err) {
    console.error("Failed to load storage monitoring data:", err);
  }

  if (detailBtn && zoneSelector) {
    detailBtn.addEventListener("click", () => {
      window.location.href = `storage-details.html?zone=${encodeURIComponent(zoneSelector.value)}`;
    });
  }
});

function loadZoneData(zoneName) {
  const zone = zonesCache.find((z) => z.zone_name === zoneName) || zonesCache[0];
  if (!zone) return;

  const zoneFoods = foodsCache.filter((f) => f.storageLocation === zone.zone_name);

  document.getElementById("sens-val-temp").textContent = `${zone.current_temp}°C`;
  document.getElementById("sens-val-humidity").textContent = `${zone.current_humidity}%`;
  document.getElementById("sens-val-air").textContent = zone.air_circulation;
  document.getElementById("sens-val-light").textContent = zone.light_exposure;
  document.getElementById("sens-val-batches").textContent = `${zoneFoods.length} Batches`;

  setStatusStyle("sens-status-temp", zone.temp_status);
  setStatusStyle("sens-status-humidity", zone.humidity_status);
  setStatusStyle("sens-status-air", "Optimal");
  setStatusStyle("sens-status-light", "Optimal");

  const recsBox = document.getElementById("storage-recs-box");
  if (recsBox) {
    const recs = [];
    if (zone.temp_status !== "Optimal") {
      recs.push({
        type: zone.temp_status === "Critical" ? "spoiled" : "warning",
        icon: "fa-triangle-exclamation",
        title: `${zone.temp_status.toUpperCase()}: Temperature Out of Range`,
        desc: `Current ${zone.current_temp}°C (Target ${zone.target_temp_min}°C – ${zone.target_temp_max}°C).`,
      });
    }
    if (zone.humidity_status !== "Optimal") {
      recs.push({
        type: zone.humidity_status === "Critical" ? "spoiled" : "warning",
        icon: "fa-circle-exclamation",
        title: `${zone.humidity_status.toUpperCase()}: Humidity Out of Range`,
        desc: `Current ${zone.current_humidity}% (Target ${zone.target_humidity_min}% – ${zone.target_humidity_max}%).`,
      });
    }
    if (recs.length === 0) {
      recs.push({
        type: "fresh",
        icon: "fa-circle-check",
        title: "Zone Within Target Bounds",
        desc: `Temperature (${zone.current_temp}°C) and humidity (${zone.current_humidity}%) are optimal.`,
      });
    }

    recsBox.innerHTML = recs
      .map((rec) => {
        let borderCol = "var(--primary)";
        if (rec.type === "warning") borderCol = "var(--warning)";
        if (rec.type === "spoiled") borderCol = "var(--spoiled)";
        return `
          <div style="padding: 10px 12px; border-left: 4px solid ${borderCol}; background-color: var(--bg-app); border-radius: 0 var(--radius-md) var(--radius-md) 0; font-size: 0.85rem;">
            <strong style="display: block; margin-bottom: 2px; color: ${borderCol};"><i class="fa-solid ${rec.icon}"></i> ${escapeHtml(rec.title)}</strong>
            <span style="color: var(--text-muted);">${escapeHtml(rec.desc)}</span>
          </div>
        `;
      })
      .join("");
  }

  const tableBody = document.getElementById("zone-batches-table-body");
  if (tableBody) {
    if (zoneFoods.length === 0) {
      tableBody.innerHTML = `
        <tr>
          <td colspan="4" style="text-align: center; color: var(--text-muted); padding: 1.5rem 0;">No active food batches assigned to this storage zone.</td>
        </tr>
      `;
    } else {
      tableBody.innerHTML = zoneFoods
        .map((food) => {
          let statusClass = "fresh";
          if (food.status === "Warning" || food.status === "Not Scanned") statusClass = "warning";
          else if (food.status === "Near Spoilage") statusClass = "near-spoilage";
          else if (food.status === "Spoiled") statusClass = "spoiled";
          const scoreLabel = food.freshnessScore != null ? `${food.freshnessScore}%` : "N/A";
          return `
          <tr style="cursor: pointer;" onclick="window.location.href='food-details.html?id=${encodeURIComponent(food.id)}'">
            <td><code>${escapeHtml(food.batchId)}</code></td>
            <td style="font-weight: 600;">${escapeHtml(food.name)}</td>
            <td style="font-weight: 700;">${scoreLabel}</td>
            <td><span class="badge-status ${statusClass}">${escapeHtml(food.status)}</span></td>
          </tr>
        `;
        })
        .join("");
    }
  }

  renderStorageCharts(zone);
}

function setStatusStyle(elementId, status) {
  const el = document.getElementById(elementId);
  if (!el) return;
  el.textContent = `● ${status}`;
  if (status === "Optimal") el.className = "sensor-card-status text-fresh";
  else if (status === "Warning") el.className = "sensor-card-status text-warning";
  else el.className = "sensor-card-status text-spoiled";
}

function renderStorageCharts(zone) {
  const isDark = document.body.getAttribute("data-theme") === "dark";
  const gridColor = isDark ? "#374151" : "#e2e8f0";
  const textColor = isDark ? "#9ca3af" : "#64748b";

  Chart.defaults.color = textColor;
  Chart.defaults.borderColor = gridColor;

  if (tempChartInstance) tempChartInstance.destroy();
  tempChartInstance = new Chart(document.getElementById("storage-temp-history").getContext("2d"), {
    type: "bar",
    data: {
      labels: ["Target Min", "Current", "Target Max"],
      datasets: [
        {
          label: `${zone.zone_name} Temperature (°C)`,
          data: [zone.target_temp_min, zone.current_temp, zone.target_temp_max],
          backgroundColor: ["#6366f1", zone.temp_status === "Critical" ? "#ef4444" : "#10b981", "#6366f1"],
          borderRadius: 6,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false } },
    },
  });

  if (humChartInstance) humChartInstance.destroy();
  humChartInstance = new Chart(document.getElementById("storage-humidity-history").getContext("2d"), {
    type: "bar",
    data: {
      labels: ["Target Min", "Current", "Target Max"],
      datasets: [
        {
          label: `${zone.zone_name} Humidity (%)`,
          data: [zone.target_humidity_min, zone.current_humidity, zone.target_humidity_max],
          backgroundColor: ["#6366f1", zone.humidity_status === "Critical" ? "#ef4444" : "#10b981", "#6366f1"],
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

  document.getElementById("temp-chart-title").textContent = `${zone.zone_name} Temperature vs Target Range (°C)`;
  document.getElementById("humidity-chart-title").textContent = `${zone.zone_name} Humidity vs Target Range (%)`;
}
