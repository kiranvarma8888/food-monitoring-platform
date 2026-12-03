// FreshGuard API Client
// Uses HttpOnly Session Cookies + Double-Submit CSRF Protection (no tokens in localStorage)

const API_URL =
  window.location.port === "8000"
    ? window.location.origin
    : `${window.location.protocol}//${window.location.hostname || "127.0.0.1"}:8000`;

let _inMemoryCsrfToken = null;

function readCookie(name) {
  const prefix = `${name}=`;
  const parts = document.cookie ? document.cookie.split(";") : [];
  for (let i = 0; i < parts.length; i += 1) {
    const c = parts[i].trim();
    if (c.startsWith(prefix)) {
      return decodeURIComponent(c.substring(prefix.length));
    }
  }
  return null;
}

function getCsrfToken() {
  return readCookie("fg_csrf_token") || _inMemoryCsrfToken;
}

function buildHeaders(extraHeaders = {}, includeCsrf = false) {
  const headers = { ...extraHeaders };
  if (includeCsrf) {
    const csrf = getCsrfToken();
    if (csrf) {
      headers["X-CSRF-Token"] = csrf;
    }
  }
  return headers;
}

async function parseErrorResponse(res, fallbackMsg) {
  if (res.status === 401) {
    sessionStorage.removeItem("fg_currentUser");
    localStorage.removeItem("fg_currentUser");
    const path = window.location.pathname.split("/").pop() || "";
    if (path !== "login.html" && path !== "register.html") {
      window.location.href = "login.html?expired=1";
    }
    return "Session expired or unauthenticated. Please log in.";
  }
  try {
    const errJson = await res.json();
    if (Array.isArray(errJson.detail)) {
      return errJson.detail.map((d) => d.msg || d).join("; ");
    }
    return errJson.detail || errJson.error || fallbackMsg;
  } catch (_e) {
    try {
      const txt = await res.text();
      return txt || fallbackMsg;
    } catch (_e2) {
      return fallbackMsg;
    }
  }
}

const API = {
  baseUrl: API_URL,

  // ----------------------------------------------------------
  // Authentication & Profile APIs
  // ----------------------------------------------------------
  loginUser: async (email, password) => {
    const res = await fetch(`${API_URL}/auth/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "include",
      body: JSON.stringify({ email: email.trim(), password }),
    });

    if (!res.ok) {
      throw new Error(await parseErrorResponse(res, "Invalid email or password."));
    }

    const data = await res.json();
    if (data.csrf_token) _inMemoryCsrfToken = data.csrf_token;
    sessionStorage.setItem("fg_currentUser", JSON.stringify(data.user));
    return { success: true, user: data.user };
  },

  registerUser: async (userData) => {
    const payload = {
      full_name: (userData.fullName || userData.full_name || "").trim(),
      email: (userData.email || "").trim(),
      phone: userData.phone ? userData.phone.trim() : null,
      role: userData.role || "Consumer",
      password: userData.password,
    };

    const res = await fetch(`${API_URL}/auth/register`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "include",
      body: JSON.stringify(payload),
    });

    if (!res.ok) {
      throw new Error(await parseErrorResponse(res, "Registration failed."));
    }

    const data = await res.json();
    if (data.csrf_token) _inMemoryCsrfToken = data.csrf_token;
    sessionStorage.setItem("fg_currentUser", JSON.stringify(data.user));
    return { success: true, user: data.user };
  },

  logoutUser: async () => {
    try {
      await fetch(`${API_URL}/auth/logout`, {
        method: "POST",
        credentials: "include",
        headers: buildHeaders({}, true),
      });
    } catch (e) {
      console.warn("Logout request error:", e);
    } finally {
      _inMemoryCsrfToken = null;
      sessionStorage.removeItem("fg_currentUser");
      localStorage.removeItem("fg_currentUser");
    }
    return { success: true };
  },

  getCurrentUser: async () => {
    try {
      const res = await fetch(`${API_URL}/auth/me`, {
        method: "GET",
        credentials: "include",
      });

      if (!res.ok) {
        _inMemoryCsrfToken = null;
        sessionStorage.removeItem("fg_currentUser");
        localStorage.removeItem("fg_currentUser");
        return null;
      }

      const data = await res.json();
      if (data.csrf_token) _inMemoryCsrfToken = data.csrf_token;
      sessionStorage.setItem("fg_currentUser", JSON.stringify(data.user));
      return data.user;
    } catch (_e) {
      return null;
    }
  },

  updateProfile: async (profileData) => {
    const payload = {
      full_name: (profileData.full_name || profileData.name || "").trim(),
      email: profileData.email ? profileData.email.trim() : null,
      phone: profileData.phone ? profileData.phone.trim() : null,
    };
    const res = await fetch(`${API_URL}/auth/me`, {
      method: "PUT",
      credentials: "include",
      headers: buildHeaders({ "Content-Type": "application/json" }, true),
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      throw new Error(await parseErrorResponse(res, "Failed to update profile."));
    }
    const data = await res.json();
    sessionStorage.setItem("fg_currentUser", JSON.stringify(data.user));
    return data;
  },

  changePassword: async (oldPassword, newPassword) => {
    const res = await fetch(`${API_URL}/auth/change-password`, {
      method: "POST",
      headers: buildHeaders({ "Content-Type": "application/json" }, true),
      credentials: "include",
      body: JSON.stringify({ old_password: oldPassword, new_password: newPassword }),
    });

    if (!res.ok) {
      throw new Error(await parseErrorResponse(res, "Failed to update password."));
    }
    const data = await res.json();
    if (data.csrf_token) _inMemoryCsrfToken = data.csrf_token;
    return data;
  },

  // ----------------------------------------------------------
  // User Management (Administrator Only)
  // ----------------------------------------------------------
  getUsers: async () => {
    const res = await fetch(`${API_URL}/users`, {
      method: "GET",
      credentials: "include",
    });
    if (!res.ok) {
      throw new Error(await parseErrorResponse(res, "Failed to load users list."));
    }
    const data = await res.json();
    return data.users || [];
  },

  createUser: async (userData) => {
    const res = await fetch(`${API_URL}/users`, {
      method: "POST",
      headers: buildHeaders({ "Content-Type": "application/json" }, true),
      credentials: "include",
      body: JSON.stringify(userData),
    });
    if (!res.ok) {
      throw new Error(await parseErrorResponse(res, "Failed to create user."));
    }
    return await res.json();
  },

  updateUserRole: async (userId, newRole) => {
    const res = await fetch(`${API_URL}/users/${userId}/role`, {
      method: "PUT",
      headers: buildHeaders({ "Content-Type": "application/json" }, true),
      credentials: "include",
      body: JSON.stringify({ role: newRole }),
    });
    if (!res.ok) {
      throw new Error(await parseErrorResponse(res, "Failed to update user role."));
    }
    return await res.json();
  },

  updateUserStatus: async (userId, isActive) => {
    const res = await fetch(`${API_URL}/users/${userId}/status`, {
      method: "PATCH",
      headers: buildHeaders({ "Content-Type": "application/json" }, true),
      credentials: "include",
      body: JSON.stringify({ is_active: Boolean(isActive) }),
    });
    if (!res.ok) {
      throw new Error(await parseErrorResponse(res, "Failed to update user status."));
    }
    return await res.json();
  },

  deleteUser: async (userId) => {
    const res = await fetch(`${API_URL}/users/${userId}`, {
      method: "DELETE",
      credentials: "include",
      headers: buildHeaders({}, true),
    });
    if (!res.ok) {
      throw new Error(await parseErrorResponse(res, "Failed to delete user."));
    }
    return await res.json();
  },

  // ----------------------------------------------------------
  // Inventory API (Multi-User Isolated)
  // ----------------------------------------------------------
  _mapInventoryItem: (item) => {
    const exp = item.expiry_date;
    let remainingDays = null;
    if (exp) {
      const today = new Date();
      today.setHours(0, 0, 0, 0);
      const expDate = new Date(exp);
      remainingDays = Math.ceil((expDate - today) / (1000 * 60 * 60 * 24));
    }

    const rottenOutUrl = item.rotten_output_url
      ? item.rotten_output_url.startsWith("http")
        ? item.rotten_output_url
        : `${API_URL}${item.rotten_output_url}`
      : null;

    const rottenMaskUrl = item.rotten_mask_url
      ? item.rotten_mask_url.startsWith("http")
        ? item.rotten_mask_url
        : `${API_URL}${item.rotten_mask_url}`
      : null;

    return {
      id: item.inventory_id,
      inventory_id: item.inventory_id,
      user_id: item.user_id,
      name: item.food_name,
      foodName: item.food_name,
      category: item.category,
      batchId: item.batch_number || `B${item.inventory_id}`,
      batch_number: item.batch_number,
      quantity: item.quantity,
      manufacture_date: item.manufacture_date,
      purchaseDate: item.manufacture_date || "N/A",
      expiry_date: item.expiry_date,
      expiryDate: item.expiry_date || "Not Set",
      storage_location: item.storage_location || "Cold Storage A",
      storageLocation: item.storage_location || "Cold Storage A",
      packaging_type: item.packaging_type || "Standard",
      packagingType: item.packaging_type || "Standard",
      storage_temperature: item.storage_temperature,
      temperature: item.storage_temperature != null ? item.storage_temperature : null,
      storage_humidity: item.storage_humidity,
      humidity: item.storage_humidity != null ? item.storage_humidity : null,
      freshness_status: item.freshness_status || "Not Scanned",
      status: item.freshness_status || "Not Scanned",
      confidence: Number((Number(item.confidence || 0) * 100).toFixed(2)),
      freshnessScore: item.freshness_score != null ? Number(item.freshness_score) : null,
      freshness_score: item.freshness_score != null ? Number(item.freshness_score) : null,
      shelfLifeRemainingDays: remainingDays,
      predicted_food_category: item.predicted_food_category,
      prediction_id: item.prediction_id || null,
      prediction_date: item.prediction_date || null,
      rotten_regions: Number(item.rotten_regions || 0),
      rotten_area_percent: Number(item.rotten_area_percent || 0),
      rotten_output_url: rottenOutUrl,
      rotten_mask_url: rottenMaskUrl,
    };
  },

  getFoods: async () => {
    const res = await fetch(`${API_URL}/inventory`, {
      credentials: "include",
    });
    if (!res.ok) {
      throw new Error(await parseErrorResponse(res, "Failed to load inventory."));
    }
    const data = await res.json();
    return data.map(API._mapInventoryItem);
  },

  getFoodItem: async (inventoryId) => {
    const res = await fetch(`${API_URL}/inventory/${inventoryId}`, {
      credentials: "include",
    });
    if (!res.ok) {
      throw new Error(await parseErrorResponse(res, "Inventory item not found or access denied."));
    }
    const item = await res.json();
    return API._mapInventoryItem(item);
  },

  createFood: async (foodData) => {
    const payload = {
      food_name: (foodData.food_name || foodData.name || "").trim(),
      category: foodData.category,
      batch_number: foodData.batch_number || foodData.batchId || null,
      quantity: parseInt(foodData.quantity, 10),
      manufacture_date: foodData.manufacture_date || foodData.purchaseDate || null,
      expiry_date: foodData.expiry_date || foodData.expiryDate || null,
      storage_location: foodData.storage_location || foodData.storageLocation || null,
      packaging_type: foodData.packaging_type || foodData.packagingType || null,
      storage_temperature:
        foodData.storage_temperature !== undefined && foodData.storage_temperature !== ""
          ? Number(foodData.storage_temperature)
          : foodData.temperature !== undefined && foodData.temperature !== ""
            ? Number(foodData.temperature)
            : null,
      storage_humidity:
        foodData.storage_humidity !== undefined && foodData.storage_humidity !== ""
          ? Number(foodData.storage_humidity)
          : foodData.humidity !== undefined && foodData.humidity !== ""
            ? Number(foodData.humidity)
            : null,
    };

    const res = await fetch(`${API_URL}/inventory`, {
      method: "POST",
      headers: buildHeaders({ "Content-Type": "application/json" }, true),
      credentials: "include",
      body: JSON.stringify(payload),
    });

    if (!res.ok) {
      throw new Error(await parseErrorResponse(res, "Failed to create inventory item."));
    }

    const result = await res.json();
    return { success: true, food: result.inventory };
  },

  updateFood: async (id, updatedData) => {
    const payload = {
      food_name: (updatedData.food_name || updatedData.name || "").trim(),
      category: updatedData.category,
      batch_number: updatedData.batch_number || updatedData.batchId || null,
      quantity: parseInt(updatedData.quantity, 10),
      manufacture_date: updatedData.manufacture_date || updatedData.purchaseDate || null,
      expiry_date: updatedData.expiry_date || updatedData.expiryDate || null,
      storage_location: updatedData.storage_location || updatedData.storageLocation || null,
      packaging_type: updatedData.packaging_type || updatedData.packagingType || null,
      storage_temperature:
        updatedData.storage_temperature !== undefined && updatedData.storage_temperature !== ""
          ? Number(updatedData.storage_temperature)
          : updatedData.temperature !== undefined && updatedData.temperature !== ""
            ? Number(updatedData.temperature)
            : null,
      storage_humidity:
        updatedData.storage_humidity !== undefined && updatedData.storage_humidity !== ""
          ? Number(updatedData.storage_humidity)
          : updatedData.humidity !== undefined && updatedData.humidity !== ""
            ? Number(updatedData.humidity)
            : null,
    };

    const res = await fetch(`${API_URL}/inventory/${id}`, {
      method: "PUT",
      headers: buildHeaders({ "Content-Type": "application/json" }, true),
      credentials: "include",
      body: JSON.stringify(payload),
    });

    if (!res.ok) {
      throw new Error(await parseErrorResponse(res, "Failed to update inventory item."));
    }
    const result = await res.json();
    return { success: true, food: result.inventory };
  },

  deleteFood: async (id) => {
    const res = await fetch(`${API_URL}/inventory/${id}`, {
      method: "DELETE",
      credentials: "include",
      headers: buildHeaders({}, true),
    });
    if (!res.ok) {
      throw new Error(await parseErrorResponse(res, "Failed to delete inventory item."));
    }
    return await res.json();
  },

  // ----------------------------------------------------------
  // AI Freshness Analysis & Predictions API
  // ----------------------------------------------------------
  analyzeFreshness: async (file, inventoryId, options = {}) => {
    if (!file) {
      throw new Error("Please select or upload a valid food image to analyze.");
    }
    if (!inventoryId) {
      throw new Error("Please select an inventory batch before running freshness analysis.");
    }

    const formData = new FormData();
    formData.append("file", file);

    const res = await fetch(`${API_URL}/predict?inventory_id=${encodeURIComponent(inventoryId)}`, {
      method: "POST",
      credentials: "include",
      headers: buildHeaders({}, true),
      body: formData,
    });

    if (!res.ok) {
      throw new Error(await parseErrorResponse(res, "Freshness prediction failed."));
    }

    const result = await res.json();
    const rawConfidence = Number(result.confidence || 0);
    const confidencePct = Number((rawConfidence * 100).toFixed(2));
    const freshnessScore = result.freshness_score != null ? Number(result.freshness_score) : 0;
    const status = result.freshness_status || "Unknown";

    let spoilageProbability = 0;
    if (status === "Spoiled") spoilageProbability = 100;
    else if (status === "Near Spoilage") spoilageProbability = 70;
    else if (status === "Warning") spoilageProbability = 40;
    else spoilageProbability = Math.max(0, Math.round(100 - freshnessScore));

    const rottenRegions = Number(result.rotten_regions || 0);
    const rottenAreaPercent = Number(result.rotten_area_percent || 0);

    const rottenOutputUrl = result.rotten_output_url
      ? result.rotten_output_url.startsWith("http")
        ? result.rotten_output_url
        : `${API_URL}${result.rotten_output_url}`
      : null;

    const rottenMaskUrl = result.rotten_mask_url
      ? result.rotten_mask_url.startsWith("http")
        ? result.rotten_mask_url
        : `${API_URL}${result.rotten_mask_url}`
      : null;

    const visualAnalysis = {
      colorCondition: freshnessScore > 75 ? "Healthy Coloration" : freshnessScore > 55 ? "Moderate Fade" : "Discolored / Browned",
      textureCondition: rottenRegions === 0 && freshnessScore > 70 ? "Intact Surface" : "Surface Degradation Observed",
      surfaceCondition: rottenRegions > 0 ? `${rottenRegions} Rotten Region(s) Detected` : "No Rotten Regions Detected",
      moldDetection: rottenRegions > 0 ? `${rottenRegions} Region(s) Flagged` : "Not Detected",
      bruising: rottenAreaPercent > 0 ? `${rottenAreaPercent}% Affected Area` : "0% Affected Area",
      physicalDamage: rottenRegions > 0 ? `${rottenAreaPercent}% Surface Rot` : "None",
    };

    return {
      foodName: options.foodName || result.food_category || "Scanned Item",
      userFoodName: options.foodName || result.food_category,
      category: options.category || result.food_category || "Fruits",
      mlFoodCategory: result.food_category,
      freshnessScore,
      status,
      confidence: confidencePct,
      detectionConfidence: confidencePct,
      spoilageProbability,
      visualAnalysis,
      rottenRegions,
      rottenAreaPercent,
      rottenOutputUrl,
      rottenMaskUrl,
      predictionId: result.prediction_id,
      imageId: result.image_id,
      inventoryId: result.inventory_id || inventoryId,
    };
  },

  getPredictions: async (inventoryId = null) => {
    const qs = inventoryId != null ? `?inventory_id=${encodeURIComponent(inventoryId)}` : "";
    const res = await fetch(`${API_URL}/predictions${qs}`, {
      credentials: "include",
    });
    if (!res.ok) {
      throw new Error(await parseErrorResponse(res, "Failed to fetch prediction history."));
    }
    const data = await res.json();
    return (data.predictions || []).map((p) => ({
      ...p,
      rotten_output_url: p.rotten_output_url ? `${API_URL}${p.rotten_output_url}` : null,
      rotten_mask_url: p.rotten_mask_url ? `${API_URL}${p.rotten_mask_url}` : null,
    }));
  },

  getPredictionDetail: async (predictionId) => {
    const res = await fetch(`${API_URL}/predictions/${predictionId}`, {
      credentials: "include",
    });
    if (!res.ok) {
      throw new Error(await parseErrorResponse(res, "Failed to fetch prediction details."));
    }
    const p = await res.json();
    if (p.rotten_output_url) p.rotten_output_url = `${API_URL}${p.rotten_output_url}`;
    if (p.rotten_mask_url) p.rotten_mask_url = `${API_URL}${p.rotten_mask_url}`;
    return p;
  },

  // ----------------------------------------------------------
  // Shelf-Life Prediction API
  // ----------------------------------------------------------
  predictShelfLife: async (params) => {
    const payload = {
      Food_Type: params.foodType || params.category || params.Food_Type || "Fruits",
      Variety: params.variety || params.Variety || "Standard",
      Initial_Weight_g: parseFloat(params.initialWeight || params.Initial_Weight_g || 500.0),
      Current_Weight_g: parseFloat(params.currentWeight || params.Current_Weight_g || 480.0),
      Weight_Loss_percent: parseFloat(params.weightLoss || params.Weight_Loss_percent || 4.0),
      Storage_Temperature_C: parseFloat(params.temperature ?? params.Storage_Temperature_C ?? 4.0),
      Relative_Humidity_percent: parseFloat(params.humidity ?? params.Relative_Humidity_percent ?? 70.0),
      Storage_Day: parseFloat(params.storageDuration ?? params.storageDay ?? params.Storage_Day ?? 1.0),
      Storage_Hours: parseFloat(params.storageHours || params.Storage_Hours || 24.0),
      Mold_Present: parseInt(params.mold || params.Mold_Present || 0, 10),
      Rot: parseInt(params.rot || params.Rot || 0, 10),
      Freshness_Score: parseFloat(params.freshnessScore ?? params.Freshness_Score ?? 80.0),
      Spoilage_Score: parseFloat(params.spoilageScore ?? params.Spoilage_Score ?? 20.0),
    };

    const res = await fetch(`${API_URL}/predict/shelf-life`, {
      method: "POST",
      headers: buildHeaders({ "Content-Type": "application/json" }, true),
      credentials: "include",
      body: JSON.stringify(payload),
    });

    if (!res.ok) {
      throw new Error(await parseErrorResponse(res, "Shelf-life prediction failed."));
    }

    const result = await res.json();
    const days = Number(result.remaining_shelf_life_days);

    let riskLevel = "Low";
    if (days <= 2) riskLevel = "High";
    else if (days <= 5) riskLevel = "Medium";

    const expiryDateObj = new Date();
    expiryDateObj.setDate(expiryDateObj.getDate() + Math.round(days));

    return {
      remainingDays: days,
      expiryDate: expiryDateObj.toISOString().split("T")[0],
      riskLevel,
      predictionMethod: result.prediction_method || "Domain-Science Heuristic",
      isHeuristic: result.is_heuristic !== undefined ? Boolean(result.is_heuristic) : true,
      limitations: result.limitations || "",
    };
  },

  // ----------------------------------------------------------
  // Dashboard, Analytics, Alerts, Reports, Storage & Settings
  // ----------------------------------------------------------
  getDashboardSummary: async () => {
    const res = await fetch(`${API_URL}/dashboard/summary`, {
      credentials: "include",
    });
    if (!res.ok) {
      throw new Error(await parseErrorResponse(res, "Failed to load dashboard summary."));
    }
    return await res.json();
  },

  getAnalytics: async () => {
    const res = await fetch(`${API_URL}/dashboard/analytics`, {
      credentials: "include",
    });
    if (!res.ok) {
      throw new Error(await parseErrorResponse(res, "Failed to fetch analytics."));
    }
    return await res.json();
  },

  getAlerts: async () => {
    const res = await fetch(`${API_URL}/dashboard/alerts`, {
      credentials: "include",
    });
    if (!res.ok) {
      throw new Error(await parseErrorResponse(res, "Failed to fetch alerts."));
    }
    return await res.json();
  },

  markAllAlertsRead: async () => {
    const res = await fetch(`${API_URL}/dashboard/alerts/read-all`, {
      method: "POST",
      credentials: "include",
      headers: buildHeaders({}, true),
    });
    if (!res.ok) {
      throw new Error(await parseErrorResponse(res, "Failed to mark alerts as read."));
    }
    return await res.json();
  },

  updateAlertState: async (alertKey, state) => {
    const res = await fetch(`${API_URL}/dashboard/alerts/${encodeURIComponent(alertKey)}`, {
      method: "PATCH",
      credentials: "include",
      headers: buildHeaders({ "Content-Type": "application/json" }, true),
      body: JSON.stringify(state),
    });
    if (!res.ok) {
      throw new Error(await parseErrorResponse(res, "Failed to update alert."));
    }
    return await res.json();
  },

  getReport: async (reportType) => {
    const res = await fetch(`${API_URL}/reports/${encodeURIComponent(reportType)}`, {
      credentials: "include",
    });
    if (!res.ok) {
      throw new Error(await parseErrorResponse(res, "Failed to generate report."));
    }
    return await res.json();
  },

  getStorageZones: async () => {
    const res = await fetch(`${API_URL}/storage/zones`, {
      credentials: "include",
    });
    if (!res.ok) {
      throw new Error(await parseErrorResponse(res, "Failed to load storage monitoring data."));
    }
    const data = await res.json();
    return data.zones || [];
  },

  getSettings: async () => {
    const res = await fetch(`${API_URL}/settings`, {
      credentials: "include",
    });
    if (!res.ok) {
      throw new Error(await parseErrorResponse(res, "Failed to load settings."));
    }
    return await res.json();
  },

  updateSettings: async (settingsData) => {
    const res = await fetch(`${API_URL}/settings`, {
      method: "PUT",
      credentials: "include",
      headers: buildHeaders({ "Content-Type": "application/json" }, true),
      body: JSON.stringify(settingsData),
    });
    if (!res.ok) {
      throw new Error(await parseErrorResponse(res, "Failed to save settings."));
    }
    return await res.json();
  },
};
