(() => {
  const root = document.querySelector("[data-upcoming-root]");
  const modal = document.getElementById("upcoming-day-modal");
  if (!root || !modal) return;

  const urlTemplate = root.dataset.dayUrl;
  const title = document.getElementById("upcoming-day-title");
  const sub = document.getElementById("upcoming-day-sub");
  const body = document.getElementById("upcoming-day-body");

  const escapeHtml = (value) =>
    String(value ?? "").replace(/[&<>"']/g, (char) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[char]));

  const openModal = () => {
    modal.hidden = false;
    document.body.classList.add("modal-open");
  };

  const closeModal = () => {
    modal.hidden = true;
    document.body.classList.remove("modal-open");
  };

  const statusBadge = (status) => {
    if (status === "open") return '<span class="badge open">open</span>';
    if (status === "closed") return '<span class="badge closed">closed</span>';
    return '<span class="badge neutral">not started</span>';
  };

  const counts = (row) => {
    if (!row.session_id) return "";
    return `<small class="day-counts">${row.present} present · ${row.absent} absent / ${row.total}</small>`;
  };

  const render = (data) => {
    if (!data.slots.length) return '<p class="slot-empty">No classes on this day.</p>';
    return data.slots
      .map((row) => {
        const time = `<span class="day-class-time">${escapeHtml(row.time)}${row.end ? `–${escapeHtml(row.end)}` : ""}</span>`;
        if (row.kind === "break") {
          return `<div class="day-class-row day-break">${time}<span class="day-class-main"><strong>${escapeHtml(row.label)}</strong></span></div>`;
        }
        if (row.kind === "free") {
          return `<div class="day-class-row day-free">${time}<span class="day-class-main"><strong>${escapeHtml(row.label)}</strong><small>Free period</small></span></div>`;
        }
        return `
          <div class="day-class-row">
            ${time}
            <span class="day-class-main">
              <strong>${escapeHtml(row.code)}</strong>
              <small>${escapeHtml(row.classroom)} · ${escapeHtml(row.name)}</small>
              ${counts(row)}
            </span>
            <span class="day-class-status">${statusBadge(row.status)}</span>
          </div>`;
      })
      .join("");
  };

  const loadDay = async (iso) => {
    openModal();
    title.textContent = "Timetable";
    sub.textContent = "";
    body.innerHTML = '<p class="slot-empty">Loading timetable…</p>';
    try {
      const url = urlTemplate.replace("__date__", encodeURIComponent(iso));
      const response = await fetch(url, { headers: { Accept: "application/json" } });
      const data = await response.json();
      if (!response.ok || !data.ok) {
        body.innerHTML = `<p class="slot-empty">${escapeHtml(data.message || "Could not load this date.")}</p>`;
        return;
      }
      title.textContent = data.label;
      sub.textContent = data.weekday;
      body.innerHTML = render(data);
    } catch (error) {
      body.innerHTML = '<p class="slot-empty">Could not load this date. Try again.</p>';
    }
  };

  document.addEventListener("click", (event) => {
    if (event.target.closest("[data-upcoming-day-close]")) {
      closeModal();
      return;
    }
    const trigger = event.target.closest("[data-upcoming-day]");
    if (trigger) {
      loadDay(trigger.dataset.upcomingDay);
    }
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !modal.hidden) {
      closeModal();
      return;
    }
    const trigger = document.activeElement;
    if (
      trigger &&
      trigger.matches("[data-upcoming-day]") &&
      (event.key === "Enter" || event.key === " ")
    ) {
      event.preventDefault();
      loadDay(trigger.dataset.upcomingDay);
    }
  });
})();
