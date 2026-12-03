// FreshGuard Enterprise Authentication Controller
// Verifies active HttpOnly cookie session with FastAPI /auth/me on every page load

const PAGE_ROLE_ACCESS = {
  "users.html": ["Administrator"],
  "settings.html": ["Administrator"],
  "analytics.html": ["Retail Manager", "Food Quality Inspector", "Administrator"],
  "reports.html": ["Retail Manager", "Warehouse Operator", "Food Quality Inspector", "Administrator"],
  "storage.html": ["Retail Manager", "Warehouse Operator", "Administrator"],
  "storage-details.html": ["Retail Manager", "Warehouse Operator", "Administrator"],
  "freshness-analysis.html": ["Consumer", "Retail Manager", "Food Quality Inspector", "Administrator"],
  "freshness-details.html": ["Consumer", "Retail Manager", "Food Quality Inspector", "Administrator"],
};

let _authReadyPromise = null;
let _authenticatedUser = null;

const Auth = {
  getUserCached: () => {
    if (_authenticatedUser) return _authenticatedUser;
    try {
      const u = sessionStorage.getItem("fg_currentUser");
      return u ? JSON.parse(u) : null;
    } catch (_e) {
      return null;
    }
  },

  // Returns a promise resolving to the authenticated user (or null after redirect)
  ready: () => {
    if (!_authReadyPromise) {
      _authReadyPromise = Auth.checkAuth();
    }
    return _authReadyPromise;
  },

  checkAuth: async () => {
    const currentPath = window.location.pathname.split("/").pop() || "index.html";
    const publicPages = ["login.html", "register.html", "index.html"];
    const isPublic = publicPages.includes(currentPath);

    const user = await API.getCurrentUser();
    _authenticatedUser = user;

    if (!user && !isPublic) {
      window.location.href = "login.html?expired=1";
      return null;
    }

    if (user && (currentPath === "login.html" || currentPath === "register.html")) {
      window.location.href = "dashboard.html";
      return user;
    }

    if (user && PAGE_ROLE_ACCESS[currentPath]) {
      const allowed = PAGE_ROLE_ACCESS[currentPath];
      if (!allowed.includes(user.role)) {
        window.location.href = "dashboard.html";
        return null;
      }
    }

    if (user) {
      Auth.renderUserBadge(user);
    }
    return user;
  },

  renderUserBadge: (user) => {
    const displayName = user.full_name || user.name || "User";
    const nameEls = document.querySelectorAll("#nav-user-name, .user-profile-name, .nav-user-name");
    const roleEls = document.querySelectorAll("#nav-user-role, .user-profile-role, .nav-user-role");

    nameEls.forEach((el) => {
      el.textContent = displayName;
    });
    roleEls.forEach((el) => {
      el.textContent = user.role || "Consumer";
    });

    const adminLinks = document.querySelectorAll(".admin-only");
    adminLinks.forEach((el) => {
      el.style.display = user.role === "Administrator" ? "" : "none";
    });
  },

  login: async (email, password) => {
    const response = await API.loginUser(email, password);
    if (response.success) {
      _authenticatedUser = response.user;
      window.location.href = "dashboard.html";
    }
    return response;
  },

  register: async (userData) => {
    const response = await API.registerUser(userData);
    if (response.success) {
      _authenticatedUser = response.user;
      window.location.href = "dashboard.html";
    }
    return response;
  },

  logout: async () => {
    try {
      await API.logoutUser();
    } catch (e) {
      console.warn("Logout error:", e);
    } finally {
      _authenticatedUser = null;
      window.location.href = "login.html";
    }
  },

  updateProfile: async (profileData) => {
    const response = await API.updateProfile(profileData);
    _authenticatedUser = response.user;
    Auth.renderUserBadge(response.user);
    return response;
  },

  changePassword: async (oldPassword, newPassword) => {
    return await API.changePassword(oldPassword, newPassword);
  },
};

document.addEventListener("DOMContentLoaded", () => {
  Auth.ready();
});
