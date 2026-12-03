// FreshGuard Clean UI Preferences Utility (Mock data seeding removed)
// Retained as a safe compatibility shim for UI theme preference only.

// Clear any legacy mock store entries from earlier versions
["fg_users", "fg_foods", "fg_alerts", "fg_token"].forEach((key) => {
  try {
    localStorage.removeItem(key);
    sessionStorage.removeItem(key);
  } catch (_e) {}
});

const UIPrefs = {
  getTheme: () => localStorage.getItem("fg_theme") || "light",
  setTheme: (theme) => localStorage.setItem("fg_theme", theme),
};

// Safe HTML escaping utility to prevent XSS when rendering database values
window.escapeHtml = (value) => {
  if (value === null || value === undefined) return "";
  return String(value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
};
