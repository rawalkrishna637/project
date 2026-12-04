(() => {
  const root = document.querySelector("[data-student-day-root]");
  const modal = document.getElementById("student-day-modal");
  if (!root || !modal) return;

  const urlTemplate = root.dataset.dayUrl;
  const title = document.getElementById("student-day-title");
  const sub = document.getElementById("student-day-sub");
  const body = document.getElementById("student-day-body");

  const escapeHtml = (value) =>
    String(value ?? "").replace(/[&<>"']/g, (char) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[char]));

  const statusBadge = (status) => {
    if (status === "present") return '<span class="badge present">present</span>';
    if (status === "absent") return '<span class="badge absent">absent</span>';
    if (status === "pending") return '<span class="badge neutral">not marked</span>';
    return '<span class="badge neutral">scheduled</span>';
  };

  const openModal = () => {
    modal.hidden = false;
    document.body.classList.add("modal-open");
  };

  const closeModal = () => {
    modal.hidden = true;
    document.body.classList.remove("modal-open");
  };

  const render = (data) => {
    const summary = data.summary;
    const chips = [];
    if (summary.present) chips.push(`<span class="badge present">${summary.present} present</span>`);
    if (summary.absent) chips.push(`<span class="badge absent">${summary.absent} absent</span>`);
    if (summary.pending) chips.push(`<span class="badge neutral">${summary.pending} not marked</span>`);
    if (summary.scheduled) chips.push(`<span class="badge neutral">${summary.scheduled} scheduled</span>`);
    const summaryHtml = chips.length
      ? `<div class="day-summary">${chips.join("")}</div>`
      : "";
    if (!data.classes.length) {
      return `${summaryHtml}<p class="slot-empty">No classes on this day.</p>`;
    }
    const rows = data.classes
      .map((row) => `
        <div class="day-class-row ${row.status === "absent" ? "is-absent" : ""}">
          <span class="day-class-time">${escapeHtml(row.time)}${row.end ? `–${escapeHtml(row.end)}` : ""}</span>
          <span class="day-class-main">
            <strong>${escapeHtml(row.code)}</strong>
            <small>${escapeHtml(row.name)}</small>
          </span>
          <span class="day-class-status">${statusBadge(row.status)}</span>
        </div>`)
      .join("");
    return summaryHtml + rows;
  };

  const loadDay = async (iso) => {
    openModal();
    title.textContent = "Attendance";
    sub.textContent = "";
    body.innerHTML = '<p class="slot-empty">Loading attendance…</p>';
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
    if (event.target.closest("[data-student-day-close]")) {
      closeModal();
      return;
    }
    const trigger = event.target.closest("[data-student-day]");
    if (trigger) {
      loadDay(trigger.dataset.studentDay);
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
      trigger.matches("[data-student-day]") &&
      (event.key === "Enter" || event.key === " ")
    ) {
      event.preventDefault();
      loadDay(trigger.dataset.studentDay);
    }
  });
})();
