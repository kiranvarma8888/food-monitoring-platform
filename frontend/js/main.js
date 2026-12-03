// FreshGuard Global Bootstrap & Layout Injection

document.addEventListener("DOMContentLoaded", async () => {
  const user = await Auth.ready();
  if (!user) return; // auth.js handles redirect to login

  injectSidebarAndNavbar(user);
  initializeTheme();
  initializeMobileSidebar();
  await initializeNotifications();
  setupGlobalSearch();
});

// Sidebar links configuration with server-enforced role visibility
const NAVIGATION_LINKS = [
  { id: "nav-dashboard", label: "Dashboard", href: "dashboard.html", icon: "fa-solid fa-chart-line", roles: ["Consumer", "Retail Manager", "Warehouse Operator", "Food Quality Inspector", "Administrator"] },
  { id: "nav-inventory", label: "Inventory", href: "inventory.html", icon: "fa-solid fa-boxes-stacked", roles: ["Retail Manager", "Warehouse Operator", "Food Quality Inspector", "Administrator"] },
  { id: "nav-inventory-consumer", label: "My Food", href: "inventory.html", icon: "fa-solid fa-apple-whole", roles: ["Consumer"] },
  { id: "nav-freshness", label: "Freshness Analysis", href: "freshness-analysis.html", icon: "fa-solid fa-camera-retro", roles: ["Consumer", "Retail Manager", "Food Quality Inspector", "Administrator"] },
  { id: "nav-shelf-life", label: "Shelf-Life Prediction", href: "shelf-life.html", icon: "fa-solid fa-hourglass-half", roles: ["Consumer", "Retail Manager", "Warehouse Operator", "Food Quality Inspector", "Administrator"] },
  { id: "nav-storage", label: "Storage Monitoring", href: "storage.html", icon: "fa-solid fa-temperature-half", roles: ["Retail Manager", "Warehouse Operator", "Administrator"] },
  { id: "nav-alerts", label: "Alerts", href: "alerts.html", icon: "fa-solid fa-bell", roles: ["Consumer", "Retail Manager", "Warehouse Operator", "Food Quality Inspector", "Administrator"] },
  { id: "nav-reports", label: "Reports", href: "reports.html", icon: "fa-solid fa-file-invoice", roles: ["Retail Manager", "Warehouse Operator", "Food Quality Inspector", "Administrator"] },
  { id: "nav-analytics", label: "Analytics", href: "analytics.html", icon: "fa-solid fa-chart-pie", roles: ["Retail Manager", "Food Quality Inspector", "Administrator"] },
];

const ADMIN_LINKS = [
  { id: "nav-users", label: "Users", href: "users.html", icon: "fa-solid fa-users", roles: ["Administrator"] },
  { id: "nav-settings", label: "Settings", href: "settings.html", icon: "fa-solid fa-sliders", roles: ["Administrator"] },
];

function injectSidebarAndNavbar(user) {
  const currentPath = window.location.pathname.split("/").pop() || "dashboard.html";
  const sidebarContainer = document.getElementById("sidebar-container");
  const navbarContainer = document.getElementById("navbar-container");

  if (!sidebarContainer || !navbarContainer) return;

  const displayName = escapeHtml(user.full_name || user.name || "User");
  const displayRole = escapeHtml(user.role || "Consumer");

  // 1. Sidebar Menu
  let sidebarMenuHtml = `<div class="sidebar-logo">
    <h1>FreshGuard</h1>
    <span>AI Freshness Platform</span>
  </div>
  <div class="sidebar-menu">`;

  sidebarMenuHtml += `<div class="menu-group">
    <div class="menu-group-title">Monitoring</div>
    <ul class="menu-list">`;

  NAVIGATION_LINKS.forEach((link) => {
    if (link.roles.includes(user.role)) {
      const activeClass = currentPath === link.href ? "active" : "";
      sidebarMenuHtml += `<li class="menu-item ${activeClass}" id="${link.id}">
        <a href="${link.href}"><i class="${link.icon}"></i> <span>${link.label}</span></a>
      </li>`;
    }
  });
  sidebarMenuHtml += `</ul></div>`;

  const visibleAdminLinks = ADMIN_LINKS.filter((link) => link.roles.includes(user.role));
  if (visibleAdminLinks.length > 0) {
    sidebarMenuHtml += `<div class="menu-group">
      <div class="menu-group-title">Administration</div>
      <ul class="menu-list">`;
    visibleAdminLinks.forEach((link) => {
      const activeClass = currentPath === link.href ? "active" : "";
      sidebarMenuHtml += `<li class="menu-item ${activeClass}" id="${link.id}">
        <a href="${link.href}"><i class="${link.icon}"></i> <span>${link.label}</span></a>
      </li>`;
    });
    sidebarMenuHtml += `</ul></div>`;
  }

  sidebarMenuHtml += `</div>`;

  const profileActive = currentPath === "profile.html" ? "active" : "";
  sidebarMenuHtml += `<div class="sidebar-footer">
    <ul class="menu-list">
      <li class="menu-item ${profileActive}" id="nav-profile">
        <a href="profile.html"><i class="fa-solid fa-user-gear"></i> <span>Profile</span></a>
      </li>
      <li class="menu-item" id="nav-logout">
        <a href="#" id="logout-btn-trigger"><i class="fa-solid fa-right-from-bracket"></i> <span>Logout</span></a>
      </li>
    </ul>
  </div>`;

  sidebarContainer.innerHTML = sidebarMenuHtml;
  sidebarContainer.className = "sidebar";

  const logoutTrigger = document.getElementById("logout-btn-trigger");
  if (logoutTrigger) {
    logoutTrigger.addEventListener("click", (e) => {
      e.preventDefault();
      Auth.logout();
    });
  }

  // 2. Top Navbar (NO client-side role switcher)
  let pageTitle = "Dashboard";
  const allLinks = [
    ...NAVIGATION_LINKS,
    ...ADMIN_LINKS,
    { href: "profile.html", label: "My Profile" },
    { href: "add-food.html", label: "Add Food Batch" },
    { href: "food-details.html", label: "Food Details" },
    { href: "freshness-details.html", label: "Freshness Details" },
    { href: "storage-details.html", label: "Storage Compliance" },
  ];
  const matchingLink = allLinks.find((l) => l.href === currentPath && (!l.roles || l.roles.includes(user.role)));
  if (matchingLink) {
    pageTitle = matchingLink.label;
  }

  navbarContainer.outerHTML = `
  <header class="top-navbar">
    <div class="navbar-left">
      <button class="menu-toggle-btn" id="sidebar-toggle-trigger">
        <i class="fa-solid fa-bars"></i>
      </button>
      <h2 class="page-title">${escapeHtml(pageTitle)}</h2>
    </div>

    <div class="navbar-right">
      <div class="search-bar-container">
        <i class="fa-solid fa-magnifying-glass"></i>
        <input type="text" placeholder="Search..." class="search-input" id="global-search-input">
      </div>

      <button class="navbar-btn" id="theme-toggle-btn" title="Toggle theme">
        <i class="fa-solid fa-moon"></i>
      </button>

      <button class="navbar-btn" id="notifications-bell-btn" title="Alerts">
        <i class="fa-solid fa-bell"></i>
        <span class="badge-unread" id="navbar-unread-count" style="display: none;">0</span>
      </button>

      <div class="nav-user-profile" onclick="window.location.href='profile.html'" title="View profile">
        <div class="nav-user-img" style="display:flex;align-items:center;justify-content:center;background:var(--primary);color:#fff;font-weight:700;font-size:0.9rem;">
          ${escapeHtml((user.full_name || "U").charAt(0).toUpperCase())}
        </div>
        <div class="nav-user-info">
          <span class="nav-user-name">${displayName}</span>
          <span class="nav-user-role">${displayRole}</span>
        </div>
      </div>
    </div>
  </header>

  <div class="sidebar-overlay" id="sidebar-overlay-backdrop"></div>

  <div class="notification-dropdown" id="notification-dropdown-box">
    <div class="dropdown-header">
      <h4>Notifications</h4>
      <button class="mark-all-read-btn" id="mark-all-read-trigger">Mark all as read</button>
    </div>
    <div class="notification-list-mini" id="mini-notification-list">
      <div style="padding: 1rem; text-align: center; color: var(--text-muted); font-size: 0.85rem;">Loading alerts...</div>
    </div>
    <div class="dropdown-footer">
      <a href="alerts.html">View all alerts</a>
    </div>
  </div>
  `;
}

function initializeTheme() {
  const body = document.body;
  const themeToggleBtn = document.getElementById("theme-toggle-btn");

  const setTheme = (theme) => {
    body.setAttribute("data-theme", theme);
    if (themeToggleBtn) {
      const icon = themeToggleBtn.querySelector("i");
      if (icon) {
        icon.className = theme === "dark" ? "fa-solid fa-sun" : "fa-solid fa-moon";
      }
    }
    if (typeof UIPrefs !== "undefined") {
      UIPrefs.setTheme(theme);
    } else {
      localStorage.setItem("fg_theme", theme);
    }
  };

  const initialTheme = typeof UIPrefs !== "undefined" ? UIPrefs.getTheme() : (localStorage.getItem("fg_theme") || "light");
  setTheme(initialTheme);

  if (themeToggleBtn) {
    themeToggleBtn.addEventListener("click", () => {
      const currentTheme = body.getAttribute("data-theme") || "light";
      setTheme(currentTheme === "dark" ? "light" : "dark");
    });
  }
}

function initializeMobileSidebar() {
  const toggleBtn = document.getElementById("sidebar-toggle-trigger");
  const sidebar = document.getElementById("sidebar-container");
  const overlay = document.getElementById("sidebar-overlay-backdrop");

  if (!toggleBtn || !sidebar || !overlay) return;

  const toggle = () => {
    sidebar.classList.toggle("active");
    overlay.classList.toggle("active");
  };

  toggleBtn.addEventListener("click", toggle);
  overlay.addEventListener("click", toggle);
}

let _cachedAlerts = [];

async function initializeNotifications() {
  const bellBtn = document.getElementById("notifications-bell-btn");
  const dropdown = document.getElementById("notification-dropdown-box");
  const markReadBtn = document.getElementById("mark-all-read-trigger");

  if (!bellBtn || !dropdown) return;

  bellBtn.addEventListener("click", (e) => {
    e.stopPropagation();
    dropdown.classList.toggle("active");
  });

  document.addEventListener("click", (e) => {
    if (!dropdown.contains(e.target) && !bellBtn.contains(e.target)) {
      dropdown.classList.remove("active");
    }
  });

  if (markReadBtn) {
    markReadBtn.addEventListener("click", async () => {
      try {
        await API.markAllAlertsRead();
        _cachedAlerts = _cachedAlerts.map((a) => ({ ...a, read: true }));
        updateNotificationsUI(_cachedAlerts);
      } catch (err) {
        console.warn("Could not mark all alerts read:", err);
      }
    });
  }

  await refreshNavbarNotifications();
}

window.refreshNavbarNotifications = async () => {
  try {
    _cachedAlerts = await API.getAlerts();
    updateNotificationsUI(_cachedAlerts);
  } catch (err) {
    updateNotificationsUI([]);
  }
};

function updateNotificationsUI(alertsInput) {
  const alerts = Array.isArray(alertsInput) ? alertsInput : _cachedAlerts;
  const unreadCount = alerts.filter((a) => !a.read).length;
  const countBadge = document.getElementById("navbar-unread-count");
  const miniList = document.getElementById("mini-notification-list");

  if (countBadge) {
    if (unreadCount > 0) {
      countBadge.textContent = unreadCount;
      countBadge.style.display = "block";
    } else {
      countBadge.style.display = "none";
    }
  }

  if (miniList) {
    const recentAlerts = alerts.slice(0, 4);
    if (recentAlerts.length === 0) {
      miniList.innerHTML = `<div style="padding: 1.5rem; text-align: center; color: var(--text-muted); font-size: 0.85rem;">No alerts reported.</div>`;
      return;
    }

    miniList.innerHTML = recentAlerts
      .map((alert) => {
        const isUnread = !alert.read ? "unread" : "";
        const iconClass =
          alert.level === "Critical"
            ? "fa-triangle-exclamation"
            : alert.level === "Warning"
              ? "fa-circle-exclamation"
              : "fa-circle-info";
        const levelClass = (alert.level || "information").toLowerCase();

        return `
        <div class="notification-item-mini ${isUnread}" onclick="window.location.href='alerts.html'">
          <div class="mini-alert-icon ${levelClass}">
            <i class="fa-solid ${iconClass}"></i>
          </div>
          <div class="mini-alert-content">
            <div class="mini-alert-title">${escapeHtml(alert.title)}</div>
            <div class="mini-alert-desc">${escapeHtml(alert.target)}</div>
            <div class="mini-alert-time">${escapeHtml(alert.timestamp)}</div>
          </div>
        </div>
      `;
      })
      .join("");
  }
}

function setupGlobalSearch() {
  const searchInput = document.getElementById("global-search-input");
  if (!searchInput) return;

  searchInput.addEventListener("input", (e) => {
    const value = e.target.value.trim().toLowerCase();
    const pageHandler = window.InventoryPage || window.AlertsPage || window.UsersPage;
    if (pageHandler && typeof pageHandler.handleSearch === "function") {
      pageHandler.handleSearch(value);
    }
  });
}
