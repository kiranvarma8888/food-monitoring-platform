// FreshGuard Inventory Controller (Real Backend CRUD + Multi-User Isolation)

let inventoryData = [];
let activeFilters = {
  search: "",
  category: "All",
  freshness: "All",
  expiry: "All",
};

document.addEventListener("DOMContentLoaded", async () => {
  const user = await Auth.ready();
  if (!user) return;

  const addFoodBtn = document.getElementById("add-food-redirect-btn");
  if (addFoodBtn) {
    addFoodBtn.addEventListener("click", () => {
      window.location.href = "add-food.html";
    });
  }

  await refreshInventory();
  setupFilters();

  window.InventoryPage = {
    handleSearch: (value) => {
      activeFilters.search = value;
      const localSearch = document.getElementById("inventory-search");
      if (localSearch) localSearch.value = value;
      renderTable();
    },
  };
});

async function refreshInventory() {
  const tableBody = document.getElementById("inventory-table-body");
  if (tableBody) {
    tableBody.innerHTML = `<tr><td colspan="10" style="text-align:center; padding: 2rem; color: var(--text-muted);">Loading inventory...</td></tr>`;
  }
  try {
    inventoryData = await API.getFoods();
    renderTable();
  } catch (err) {
    if (tableBody) {
      tableBody.innerHTML = `<tr><td colspan="10" style="text-align:center; padding: 2rem; color: var(--spoiled);">Failed to load inventory: ${escapeHtml(err.message)}</td></tr>`;
    }
  }
}

function setupFilters() {
  const localSearch = document.getElementById("inventory-search");
  const catFilter = document.getElementById("filter-category");
  const freshFilter = document.getElementById("filter-freshness");
  const expFilter = document.getElementById("filter-expiry");

  if (localSearch) {
    localSearch.addEventListener("input", (e) => {
      activeFilters.search = e.target.value.trim().toLowerCase();
      renderTable();
    });
  }
  if (catFilter) {
    catFilter.addEventListener("change", (e) => {
      activeFilters.category = e.target.value;
      renderTable();
    });
  }
  if (freshFilter) {
    freshFilter.addEventListener("change", (e) => {
      activeFilters.freshness = e.target.value;
      renderTable();
    });
  }
  if (expFilter) {
    expFilter.addEventListener("change", (e) => {
      activeFilters.expiry = e.target.value;
      renderTable();
    });
  }
}

const CATEGORY_ICONS = {
  Fruits: { icon: "fa-apple-whole", class: "cat-fruits" },
  Vegetables: { icon: "fa-carrot", class: "cat-vegetables" },
  "Dairy Products": { icon: "fa-cheese", class: "cat-dairy" },
  "Meat & Poultry": { icon: "fa-drumstick-bite", class: "cat-meat" },
  Seafood: { icon: "fa-fish", class: "cat-seafood" },
  "Bakery Products": { icon: "fa-bread-slice", class: "cat-bakery" },
  "Packaged Foods": { icon: "fa-box", class: "cat-packaged" },
  Beverages: { icon: "fa-glass-water", class: "cat-beverages" },
};

function renderTable() {
  const tableBody = document.getElementById("inventory-table-body");
  if (!tableBody) return;

  const filtered = inventoryData.filter((item) => {
    const matchesSearch =
      item.name.toLowerCase().includes(activeFilters.search) ||
      String(item.batchId || "").toLowerCase().includes(activeFilters.search);

    const matchesCat = activeFilters.category === "All" || item.category === activeFilters.category;
    const matchesFresh = activeFilters.freshness === "All" || item.status === activeFilters.freshness;

    let matchesExp = true;
    if (activeFilters.expiry !== "All") {
      if (!item.expiry_date) {
        matchesExp = false;
      } else {
        const diffDays = item.shelfLifeRemainingDays;
        if (activeFilters.expiry === "Expired") matchesExp = diffDays < 0;
        else if (activeFilters.expiry === "3days") matchesExp = diffDays >= 0 && diffDays <= 3;
        else if (activeFilters.expiry === "7days") matchesExp = diffDays >= 0 && diffDays <= 7;
      }
    }

    return matchesSearch && matchesCat && matchesFresh && matchesExp;
  });

  if (filtered.length === 0) {
    tableBody.innerHTML = `
      <tr>
        <td colspan="10" style="text-align: center; color: var(--text-muted); padding: 3rem 0;">
          <i class="fa-solid fa-circle-question" style="font-size: 2.5rem; margin-bottom: 0.75rem; display: block; opacity: 0.5;"></i>
          No food records matching current criteria.
        </td>
      </tr>
    `;
    return;
  }

  tableBody.innerHTML = filtered
    .map((item) => {
      const catMeta = CATEGORY_ICONS[item.category] || { icon: "fa-utensils", class: "cat-packaged" };
      let statusClass = "fresh";
      if (item.status === "Warning" || item.status === "Not Scanned") statusClass = "warning";
      else if (item.status === "Near Spoilage") statusClass = "near-spoilage";
      else if (item.status === "Spoiled") statusClass = "spoiled";

      const scorePct = item.freshnessScore != null ? Math.round(item.freshnessScore) : 0;
      const scoreLabel = item.freshnessScore != null ? `${scorePct}%` : "N/A";
      const shelfLabel = item.shelfLifeRemainingDays != null ? `${item.shelfLifeRemainingDays} days` : "Not Set";

      return `
      <tr>
        <td>
          <div class="category-icon-frame ${catMeta.class}">
            <i class="fa-solid ${catMeta.icon}"></i>
          </div>
        </td>
        <td style="font-weight: 600;">${escapeHtml(item.name)}</td>
        <td><span style="font-size: 0.85rem; color: var(--text-muted);">${escapeHtml(item.category)}</span></td>
        <td><code>${escapeHtml(item.batchId)}</code></td>
        <td>${escapeHtml(item.quantity)}</td>
        <td>
          <div style="display: flex; align-items: center; gap: 8px; min-width: 110px;">
            <div class="progress-bar-fg" style="flex: 1; height: 6px;">
              <div class="progress-bar-fill bg-${statusClass}" style="width: ${scorePct}%"></div>
            </div>
            <span style="font-size: 0.75rem; font-weight: 700;">${scoreLabel}</span>
          </div>
        </td>
        <td>${escapeHtml(shelfLabel)}</td>
        <td style="font-size: 0.85rem; font-weight: 500;">${escapeHtml(item.expiryDate)}</td>
        <td><span class="badge-status ${statusClass}">${escapeHtml(item.status)}</span></td>
        <td style="text-align: right;">
          <div style="display: flex; gap: 4px; justify-content: flex-end;">
            <button class="table-action-btn" title="Scan freshness" onclick="window.location.href='freshness-analysis.html?inventory_id=${encodeURIComponent(item.id)}'">
              <i class="fa-solid fa-camera-retro"></i>
            </button>
            <button class="table-action-btn" title="View details" onclick="window.location.href='food-details.html?id=${encodeURIComponent(item.id)}'">
              <i class="fa-solid fa-eye"></i>
            </button>
            <button class="table-action-btn" title="Edit food" onclick="openEditModal(${Number(item.id)})">
              <i class="fa-solid fa-pen-to-square"></i>
            </button>
            <button class="table-action-btn delete" title="Delete record" onclick="deleteFoodRecord(${Number(item.id)})">
              <i class="fa-solid fa-trash-can"></i>
            </button>
          </div>
        </td>
      </tr>
    `;
    })
    .join("");
}

let currentEditingId = null;

window.openEditModal = (id) => {
  const item = inventoryData.find((f) => Number(f.id) === Number(id));
  if (!item) return;

  currentEditingId = item.id;
  document.getElementById("edit-id").value = item.id;
  document.getElementById("edit-name").value = item.name;
  document.getElementById("edit-category").value = item.category;
  document.getElementById("edit-batch").value = item.batch_number || item.batchId || "";
  document.getElementById("edit-quantity").value = item.quantity;
  document.getElementById("edit-expiry").value = item.expiry_date || "";
  document.getElementById("edit-temp").value = item.storage_temperature != null ? item.storage_temperature : "4.0";
  document.getElementById("edit-humidity").value = item.storage_humidity != null ? item.storage_humidity : "75";

  document.getElementById("edit-food-modal").classList.add("active");
};

window.closeEditModal = () => {
  document.getElementById("edit-food-modal").classList.remove("active");
  currentEditingId = null;
};

const saveBtn = document.getElementById("save-edit-btn");
if (saveBtn) {
  saveBtn.addEventListener("click", async () => {
    if (!currentEditingId) return;

    const originalItem = inventoryData.find((f) => Number(f.id) === Number(currentEditingId));
    const name = document.getElementById("edit-name").value.trim();
    const category = document.getElementById("edit-category").value;
    const batchId = document.getElementById("edit-batch").value.trim();
    const quantity = parseInt(document.getElementById("edit-quantity").value, 10);
    const expiryDate = document.getElementById("edit-expiry").value || null;
    const tempRaw = document.getElementById("edit-temp").value;
    const humRaw = document.getElementById("edit-humidity").value;

    if (!name || isNaN(quantity) || quantity < 0) {
      alert("Please fill in valid food name and non-negative quantity.");
      return;
    }

    try {
      await API.updateFood(currentEditingId, {
        name,
        category,
        batch_number: batchId || null,
        quantity,
        manufacture_date: originalItem ? originalItem.manufacture_date : null,
        expiry_date: expiryDate,
        storage_location: originalItem ? originalItem.storage_location : null,
        packaging_type: originalItem ? originalItem.packaging_type : null,
        storage_temperature: tempRaw !== "" ? parseFloat(tempRaw) : null,
        storage_humidity: humRaw !== "" ? parseFloat(humRaw) : null,
      });
      closeEditModal();
      await refreshInventory();
    } catch (err) {
      alert(`Error updating food: ${err.message}`);
    }
  });
}

window.deleteFoodRecord = async (id) => {
  const item = inventoryData.find((f) => Number(f.id) === Number(id));
  const label = item ? item.name : `#${id}`;
  if (confirm(`Are you sure you want to delete the food batch record: "${label}"? This action cannot be undone.`)) {
    try {
      await API.deleteFood(id);
      await refreshInventory();
      if (typeof refreshNavbarNotifications === "function") {
        await refreshNavbarNotifications();
      }
    } catch (err) {
      alert(`Error deleting record: ${err.message}`);
    }
  }
};
