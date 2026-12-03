// FreshGuard Shelf-Life Predictor Controller (Transparent Heuristic Disclosure)

document.addEventListener("DOMContentLoaded", async () => {
  const user = await Auth.ready();
  if (!user) return;

  const tempSlider = document.getElementById("pred-temp");
  const tempLabel = document.getElementById("temp-val-lbl");
  const humSlider = document.getElementById("pred-humidity");
  const humLabel = document.getElementById("humidity-val-lbl");

  if (tempSlider && tempLabel) {
    tempSlider.addEventListener("input", (e) => {
      tempLabel.textContent = `${parseFloat(e.target.value).toFixed(1)}°C`;
    });
  }
  if (humSlider && humLabel) {
    humSlider.addEventListener("input", (e) => {
      humLabel.textContent = `${e.target.value}%`;
    });
  }

  const dropzone = document.getElementById("pred-dropzone");
  const fileInput = document.getElementById("pred-file-input");
  const placeholder = document.getElementById("pred-placeholder");
  const previewFrame = document.getElementById("pred-preview-frame");
  const previewImg = document.getElementById("pred-preview-img");
  const removeBtn = document.getElementById("pred-remove-trigger");

  if (dropzone && fileInput) {
    dropzone.addEventListener("click", (e) => {
      if (removeBtn && !removeBtn.contains(e.target)) {
        fileInput.click();
      }
    });

    fileInput.addEventListener("change", () => {
      if (fileInput.files.length > 0) {
        const reader = new FileReader();
        reader.onload = (e) => {
          previewImg.src = e.target.result;
          placeholder.style.display = "none";
          previewFrame.style.display = "block";
        };
        reader.readAsDataURL(fileInput.files[0]);
      }
    });

    if (removeBtn) {
      removeBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        fileInput.value = "";
        previewImg.src = "#";
        previewFrame.style.display = "none";
        placeholder.style.display = "block";
      });
    }
  }

  const form = document.getElementById("shelf-life-form");
  const loader = document.getElementById("forecast-loader");
  const placeholderState = document.getElementById("forecast-placeholder-state");
  const resultCard = document.getElementById("forecast-result-card");

  form.addEventListener("submit", async (e) => {
    e.preventDefault();

    const category = document.getElementById("pred-category").value;
    const packagingType = document.getElementById("pred-packaging").value;
    const storageDuration = parseInt(document.getElementById("pred-duration").value, 10);
    const temperature = parseFloat(tempSlider.value);
    const humidity = parseInt(humSlider.value, 10);

    placeholderState.style.display = "none";
    resultCard.style.display = "none";
    loader.style.display = "block";

    try {
      const response = await API.predictShelfLife({
        category,
        packagingType,
        storageDuration,
        temperature,
        humidity,
      });

      document.getElementById("out-shelf-days").textContent = `${response.remainingDays} Days`;

      const options = { year: "numeric", month: "long", day: "numeric" };
      const expDateObj = new Date(response.expiryDate);
      document.getElementById("out-expiry-date").textContent = expDateObj.toLocaleDateString("en-US", options);

      const riskEl = document.getElementById("out-risk-level");
      riskEl.textContent = response.riskLevel;
      if (response.riskLevel === "High") riskEl.className = "metric-detail-value text-spoiled";
      else if (response.riskLevel === "Medium") riskEl.className = "metric-detail-value text-near-spoilage";
      else riskEl.className = "metric-detail-value text-fresh";

      const methodEl = document.getElementById("out-method-val");
      const methodNotice = document.getElementById("out-heuristic-notice");
      if (methodEl) {
        methodEl.textContent = response.predictionMethod;
      }
      if (methodNotice) {
        methodNotice.textContent = response.limitations || "";
        methodNotice.style.display = response.limitations ? "block" : "none";
      }

      const instEl = document.getElementById("out-instructions");
      if (temperature > 10 && category !== "Packaged Foods") {
        instEl.textContent = `Lower temperature below 5°C. Storing at ${temperature}°C accelerates spoilage.`;
      } else if (humidity > 80) {
        instEl.textContent = `High moisture risk (${humidity}%). Increase ventilation to prevent mold growth.`;
      } else {
        instEl.textContent = `Environmental variables are within standard range for "${packagingType}" (${response.remainingDays} days estimated).`;
      }

      renderTimeline(response.remainingDays);

      loader.style.display = "none";
      resultCard.style.display = "block";
    } catch (err) {
      alert(`Forecast calculation failed: ${err.message}`);
      loader.style.display = "none";
      placeholderState.style.display = "flex";
    }
  });
});

function renderTimeline(days) {
  const steps = ["step-fresh", "step-good", "step-accept", "step-near", "step-spoiled"];
  steps.forEach((id) => {
    const el = document.getElementById(id);
    if (el) el.className = "timeline-step";
  });

  if (days >= 8) document.getElementById("step-fresh").className = "timeline-step active";
  else if (days >= 5) document.getElementById("step-good").className = "timeline-step active warning";
  else if (days >= 3) document.getElementById("step-accept").className = "timeline-step active warning";
  else if (days >= 1) document.getElementById("step-near").className = "timeline-step active near-spoilage";
  else document.getElementById("step-spoiled").className = "timeline-step active spoiled";
}
