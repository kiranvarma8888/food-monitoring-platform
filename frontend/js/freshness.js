// FreshGuard AI Freshness Scanning Controller (Real ML Pipeline + Inventory Ownership)

let currentAnalysisReport = null;
let userInventoryList = [];

document.addEventListener("DOMContentLoaded", async () => {
  const user = await Auth.ready();
  if (!user) return;

  const urlParams = new URLSearchParams(window.location.search);
  const paramCategory = urlParams.get("category");
  const paramName = urlParams.get("name");
  const paramInventoryId = urlParams.get("inventory_id");

  if (paramCategory && document.getElementById("scan-category")) {
    document.getElementById("scan-category").value = paramCategory;
  }
  if (paramName && document.getElementById("scan-food-name")) {
    document.getElementById("scan-food-name").value = paramName;
  }

  await loadUserInventorySelector(paramInventoryId);
  await loadPredictionHistory();

  const dropzone = document.getElementById("analysis-dropzone");
  const fileInput = document.getElementById("scan-file-input");
  const placeholder = document.getElementById("scan-placeholder");
  const previewFrame = document.getElementById("scan-preview-frame");
  const previewImg = document.getElementById("scan-preview-img");
  const removeBtn = document.getElementById("scan-remove-trigger");

  if (dropzone && fileInput) {
    dropzone.addEventListener("click", (e) => {
      if (removeBtn && !removeBtn.contains(e.target)) {
        fileInput.click();
      }
    });

    ["dragenter", "dragover"].forEach((eventName) => {
      dropzone.addEventListener(
        eventName,
        (e) => {
          e.preventDefault();
          dropzone.classList.add("dragover");
        },
        false
      );
    });

    ["dragleave", "drop"].forEach((eventName) => {
      dropzone.addEventListener(
        eventName,
        (e) => {
          e.preventDefault();
          dropzone.classList.remove("dragover");
        },
        false
      );
    });

    dropzone.addEventListener("drop", (e) => {
      const files = e.dataTransfer.files;
      if (files.length > 0) {
        fileInput.files = files;
        displayPreview(files[0]);
      }
    });

    fileInput.addEventListener("change", () => {
      if (fileInput.files.length > 0) {
        displayPreview(fileInput.files[0]);
      }
    });
  }

  function displayPreview(file) {
    const reader = new FileReader();
    reader.onload = (e) => {
      if (previewImg) previewImg.src = e.target.result;
      if (placeholder) placeholder.style.display = "none";
      if (previewFrame) previewFrame.style.display = "block";
    };
    reader.readAsDataURL(file);
  }

  if (removeBtn) {
    removeBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      if (fileInput) fileInput.value = "";
      if (previewImg) previewImg.src = "#";
      if (previewFrame) previewFrame.style.display = "none";
      if (placeholder) placeholder.style.display = "block";
    });
  }

  const setupForm = document.getElementById("analysis-setup-form");
  const runBtn = document.getElementById("run-analysis-btn");
  const laser = document.getElementById("analysis-laser-light");
  const loaderState = document.getElementById("analysis-loader");
  const placeholderState = document.getElementById("analysis-placeholder-state");
  const resultCard = document.getElementById("analysis-result-card");

  if (setupForm) {
    setupForm.addEventListener("submit", async (e) => {
      e.preventDefault();

      const file = fileInput && fileInput.files && fileInput.files.length > 0 ? fileInput.files[0] : null;
      if (!file) {
        alert("Please upload a food image first to run AI freshness analysis.");
        return;
      }

      const category = document.getElementById("scan-category").value;
      const foodName = document.getElementById("scan-food-name").value.trim();
      const invSelect = document.getElementById("scan-inventory-select");
      let selectedInventoryId = invSelect ? invSelect.value : "__new__";

      if (placeholderState) placeholderState.style.display = "none";
      if (resultCard) resultCard.style.display = "none";
      if (loaderState) loaderState.style.display = "block";
      if (laser) laser.style.display = "block";
      if (runBtn) runBtn.disabled = true;

      try {
        // If user has no batch selected or chose "Create new batch automatically", create one owned by them
        if (!selectedInventoryId || selectedInventoryId === "__new__") {
          const todayStr = new Date().toISOString().split("T")[0];
          const created = await API.createFood({
            food_name: foodName || "Scanned Produce",
            category: category || "Fruits",
            quantity: 1,
            manufacture_date: todayStr,
          });
          selectedInventoryId = created.food.inventory_id;
          await loadUserInventorySelector(selectedInventoryId);
        }

        const report = await API.analyzeFreshness(file, Number(selectedInventoryId), { category, foodName });
        currentAnalysisReport = report;

        renderAnalysisResult(report, foodName);

        if (loaderState) loaderState.style.display = "none";
        if (laser) laser.style.display = "none";
        if (resultCard) resultCard.style.display = "block";

        await loadPredictionHistory();
        if (typeof refreshNavbarNotifications === "function") {
          await refreshNavbarNotifications();
        }
      } catch (err) {
        alert(`Visual analysis failed: ${err.message}`);
        if (placeholderState) placeholderState.style.display = "flex";
        if (loaderState) loaderState.style.display = "none";
        if (laser) laser.style.display = "none";
      } finally {
        if (runBtn) runBtn.disabled = false;
      }
    });
  }

  const saveReportBtn = document.getElementById("res-action-save");
  const viewDeepBtn = document.getElementById("res-action-view");

  if (saveReportBtn) {
    saveReportBtn.addEventListener("click", () => {
      if (!currentAnalysisReport) return;
      window.location.href = `food-details.html?id=${encodeURIComponent(currentAnalysisReport.inventoryId)}`;
    });
  }

  if (viewDeepBtn) {
    viewDeepBtn.addEventListener("click", () => {
      if (!currentAnalysisReport) return;
      sessionStorage.setItem("fg_temp_analysis", JSON.stringify(currentAnalysisReport));
      const pid = currentAnalysisReport.predictionId;
      window.location.href = pid ? `freshness-details.html?prediction_id=${encodeURIComponent(pid)}` : "freshness-details.html";
    });
  }
});

async function loadUserInventorySelector(preselectId = null) {
  const invSelect = document.getElementById("scan-inventory-select");
  if (!invSelect) return;

  try {
    userInventoryList = await API.getFoods();
    let optionsHtml = `<option value="__new__">+ Create New Inventory Batch for This Scan</option>`;
    userInventoryList.forEach((item) => {
      const selected = preselectId && Number(preselectId) === Number(item.id) ? "selected" : "";
      optionsHtml += `<option value="${item.id}" ${selected}>#${item.id} - ${escapeHtml(item.name)} (${escapeHtml(item.category)}, Batch ${escapeHtml(item.batchId)})</option>`;
    });
    invSelect.innerHTML = optionsHtml;

    if (!preselectId && userInventoryList.length > 0) {
      invSelect.value = String(userInventoryList[0].id);
      syncFormFromSelectedInventory(userInventoryList[0]);
    } else if (preselectId) {
      const matched = userInventoryList.find((i) => Number(i.id) === Number(preselectId));
      if (matched) syncFormFromSelectedInventory(matched);
    }

    invSelect.onchange = () => {
      const matched = userInventoryList.find((i) => String(i.id) === String(invSelect.value));
      if (matched) syncFormFromSelectedInventory(matched);
    };
  } catch (err) {
    invSelect.innerHTML = `<option value="__new__">+ Create New Inventory Batch for This Scan</option>`;
  }
}

function syncFormFromSelectedInventory(item) {
  const catEl = document.getElementById("scan-category");
  const nameEl = document.getElementById("scan-food-name");
  if (catEl && !catEl.value) catEl.value = item.category;
  if (nameEl && !nameEl.value) nameEl.value = item.name;
}

function renderAnalysisResult(report, foodName) {
  const titleEl = document.getElementById("res-food-title");
  if (titleEl) titleEl.textContent = `${report.foodName} Diagnostic`;

  const statusBadge = document.getElementById("res-badge-status");
  if (statusBadge) {
    statusBadge.textContent = report.status.toUpperCase();
    statusBadge.className = `badge-status ${report.status.toLowerCase().replace(" ", "-")}`;
  }

  const scoreVal = document.getElementById("res-score-val");
  if (scoreVal) scoreVal.textContent = `${report.freshnessScore}%`;

  const confVal = document.getElementById("res-confidence");
  if (confVal) confVal.textContent = `${report.confidence}%`;

  const spoilageVal = document.getElementById("res-spoilage");
  if (spoilageVal) {
    spoilageVal.textContent = `${report.spoilageProbability}%`;
    spoilageVal.className = `metric-detail-value text-${report.status.toLowerCase().replace(" ", "-")}`;
  }

  const userFoodEl = document.getElementById("res-user-food");
  if (userFoodEl) userFoodEl.textContent = report.userFoodName || foodName || report.foodName;

  const mlCategoryEl = document.getElementById("res-ml-category");
  if (mlCategoryEl) mlCategoryEl.textContent = report.mlFoodCategory || report.category;

  const rottenRegionsEl = document.getElementById("res-rotten-regions");
  if (rottenRegionsEl) rottenRegionsEl.textContent = report.rottenRegions;

  const rottenAreaEl = document.getElementById("res-rotten-area");
  if (rottenAreaEl) rottenAreaEl.textContent = `${report.rottenAreaPercent}%`;

  const colorEl = document.getElementById("res-color");
  if (colorEl) colorEl.textContent = report.visualAnalysis.colorCondition;

  const textureEl = document.getElementById("res-texture");
  if (textureEl) textureEl.textContent = report.visualAnalysis.textureCondition;

  const surfaceEl = document.getElementById("res-surface");
  if (surfaceEl) surfaceEl.textContent = report.visualAnalysis.surfaceCondition;

  const maskContainer = document.getElementById("res-mask-container");
  const maskImg = document.getElementById("res-mask-img");
  if (maskContainer && maskImg) {
    const displayImg = report.rottenOutputUrl || report.rottenMaskUrl;
    if (displayImg) {
      maskImg.src = displayImg;
      maskContainer.style.display = "block";
    } else {
      maskContainer.style.display = "none";
    }
  }

  setTimeout(() => {
    const circle = document.getElementById("res-score-circle");
    if (circle) {
      const maxOffset = 402.1;
      const offset = maxOffset - (Math.min(100, Math.max(0, report.freshnessScore)) / 100) * maxOffset;
      circle.style.strokeDashoffset = offset;
      if (report.freshnessScore >= 80) circle.style.stroke = "var(--primary)";
      else if (report.freshnessScore >= 65) circle.style.stroke = "var(--warning)";
      else if (report.freshnessScore >= 50) circle.style.stroke = "var(--near-spoilage)";
      else circle.style.stroke = "var(--spoiled)";
    }
  }, 100);
}

async function loadPredictionHistory() {
  const tbody = document.getElementById("prediction-history-body");
  if (!tbody) return;
  try {
    const preds = await API.getPredictions();
    if (preds.length === 0) {
      tbody.innerHTML = `<tr><td colspan="7" style="text-align:center; color: var(--text-muted); padding: 1.5rem;">No predictions recorded yet.</td></tr>`;
      return;
    }
    tbody.innerHTML = preds
      .slice(0, 15)
      .map((p) => {
        const cls = p.freshness_status === "Spoiled" ? "spoiled" : p.freshness_status === "Near Spoilage" ? "near-spoilage" : "fresh";
        const confPct = (Number(p.confidence || 0) * 100).toFixed(1);
        return `
        <tr>
          <td>#${p.prediction_id}</td>
          <td style="font-weight: 600;">${escapeHtml(p.food_name)} (<code>${escapeHtml(p.batch_number || p.inventory_id)}</code>)</td>
          <td>${escapeHtml(p.food_category)}</td>
          <td><span class="badge-status ${cls}">${escapeHtml(p.freshness_status)}</span></td>
          <td>${confPct}%</td>
          <td>${p.rotten_regions} (${p.rotten_area_percent}%)</td>
          <td>
            <button class="table-action-btn" title="View Prediction Details" onclick="window.location.href='freshness-details.html?prediction_id=${encodeURIComponent(p.prediction_id)}'">
              <i class="fa-solid fa-eye"></i>
            </button>
          </td>
        </tr>
      `;
      })
      .join("");
  } catch (err) {
    tbody.innerHTML = `<tr><td colspan="7" style="text-align:center; color: var(--spoiled); padding: 1.5rem;">Failed to load prediction history.</td></tr>`;
  }
}
