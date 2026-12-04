(function () {
  var endpoint = document.body.dataset.endpoint || "";
  var onHome = endpoint === "main.dashboard" || endpoint === "attendance.my_attendance";

  var hasInAppHistory = (function () {
    if (!document.referrer) return false;
    try {
      return new URL(document.referrer).origin === window.location.origin;
    } catch (error) {
      return false;
    }
  })();

  document.querySelectorAll('[data-history="back"]').forEach(function (btn) {
    if (!hasInAppHistory || onHome) {
      btn.disabled = true;
      btn.setAttribute("aria-disabled", "true");
      btn.title = onHome
        ? "You are on the home page"
        : "No previous page in this session";
    }
    btn.addEventListener("click", function () {
      if (!btn.disabled) window.history.back();
    });
  });

  document.querySelectorAll('[data-history="forward"]').forEach(function (btn) {
    btn.addEventListener("click", function () {
      window.history.forward();
    });
  });

  var body = document.body;
  var toggle = document.querySelector("[data-nav-toggle]");
  var sidebar = document.getElementById("appSidebar");
  if (!toggle || !sidebar) return;

  function setOpen(open) {
    body.classList.toggle("nav-open", open);
    toggle.setAttribute("aria-expanded", String(open));
    sidebar.setAttribute("aria-hidden", String(!open));
  }

  toggle.addEventListener("click", function () {
    setOpen(!body.classList.contains("nav-open"));
  });

  document.querySelectorAll("[data-nav-close]").forEach(function (el) {
    el.addEventListener("click", function () { setOpen(false); });
  });

  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape") setOpen(false);
  });

  sidebar.querySelectorAll("a[href]").forEach(function (link) {
    link.addEventListener("click", function () { setOpen(false); });
  });
})();
