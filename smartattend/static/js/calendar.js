(() => {
  const root = document.querySelector("[data-calendar]");
  if (!root) return;

  const dayUrlTemplate = root.dataset.dayUrl;
  const rosterUrlTemplate = root.dataset.rosterUrl;
  const startUrl = root.dataset.startUrl;
  const addUrl = root.dataset.addUrl;
  const deleteUrlTemplate = root.dataset.deleteUrl;
  const csrf = document.querySelector('meta[name="csrf-token"]')?.content || "";

  const dayModal = document.getElementById("day-modal");
  const dayTitle = document.getElementById("day-modal-title");
  const daySub = document.getElementById("day-modal-sub");
  const dayBody = document.getElementById("day-modal-body");
  const dayRefresh = document.getElementById("day-refresh");
  const dayEdit = document.getElementById("day-edit");
  const editor = document.getElementById("day-editor");
  const editorDate = document.getElementById("day-editor-date");
  const editorStatus = document.getElementById("day-editor-status");

  const rosterModal = document.getElementById("roster-modal");
  const rosterTitle = document.getElementById("roster-modal-title");
  const rosterSub = document.getElementById("roster-modal-sub");
  const rosterBody = document.getElementById("roster-modal-body");
  const rosterDetailLink = document.getElementById("roster-detail-link");

  let currentDate = null;
  let editing = false;
  let editOnOpen = false;
  let lastDayData = null;

  const escapeHtml = (value) =>
    String(value ?? "").replace(/[&<>"']/g, (char) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    }[char]));

  const statusBadge = (status) => {
    const known = ["present", "absent", "open", "closed"].includes(status);
    return `<span class="badge ${known ? status : "neutral"}">${escapeHtml(status)}</span>`;
  };

  const openLayer = (layer) => {
    layer.hidden = false;
    document.body.classList.add("modal-open");
  };

  const closeLayer = (layer) => {
    layer.hidden = true;
    if (layer === dayModal) exitEditMode();
    if (dayModal.hidden && rosterModal.hidden) {
      document.body.classList.remove("modal-open");
    }
  };

  const loading = (target, text) => {
    target.innerHTML = `<p class="slot-empty">${escapeHtml(text)}</p>`;
  };

  const timeLabel = (row) => {
    const end = row.end ? `–${row.end}` : "";
    return `${row.time}${end}`;
  };

  const countsSide = (row) => {
    if (row.kind === "break" || row.kind === "free") return "";
    if (row.session_id) {
      return `
        <span class="slot-counts">
          <strong>${row.present}</strong> present ·
          <strong>${row.absent}</strong> absent <em>/ ${row.total}</em>
        </span>`;
    }
    return '<span class="slot-counts muted">Not started</span>';
  };

  const removeButton = (row) =>
    `<button class="btn small" type="button" data-remove-slot="${row.slot_id}"
             title="Remove this subject from ${escapeHtml(row.time)}">Remove</button>`;

  const renderDay = (data) => {
    if (!data.slots || !data.slots.length) {
      return '<p class="slot-empty">No timetable slots or sessions for this date. Use Edit timetable to add subjects.</p>';
    }
    return data.slots
      .map((row) => {
        const time = `<span class="slot-time">${escapeHtml(timeLabel(row))}</span>`;
        if (row.kind === "break") {
          return `<div class="slot-row break-row">
            ${time}<span class="slot-main"><strong>${escapeHtml(row.label)}</strong></span>
          </div>`;
        }
        if (row.kind === "free") {
          return `<button class="slot-row free-row" type="button"
            data-free-start="${escapeHtml(row.time)}"
            data-free-end="${escapeHtml(row.end)}"
            data-free-label="${escapeHtml(row.label)}"
            aria-label="Assign a subject to ${escapeHtml(row.label)}, ${escapeHtml(row.time)} to ${escapeHtml(row.end)}">
            ${time}
            <span class="slot-main">
              <strong>${escapeHtml(row.label)}</strong>
              <small>Free period — click to assign a subject</small>
            </span>
            <span class="slot-side"><span class="badge neutral">Assign</span></span>
          </button>`;
        }
        const main = `
          <span class="slot-main">
            <strong>${escapeHtml(row.code)}</strong>
            <small>${escapeHtml(row.classroom)} · ${escapeHtml(row.name)}</small>
          </span>`;
        if (editing) {
          const action = row.slot_id
            ? removeButton(row)
            : `<span class="badge neutral">extra session</span>`;
          return `<div class="slot-row static">
            ${time}${main}
            <span class="slot-side">${countsSide(row)}${action}</span>
          </div>`;
        }
        if (row.session_id) {
          return `<button class="slot-row" type="button" data-session="${row.session_id}">
            ${time}${main}
            <span class="slot-side">${countsSide(row)}${statusBadge(row.status)}</span>
          </button>`;
        }
        return `<div class="slot-row static">
          ${time}${main}
          <span class="slot-side">
            ${countsSide(row)}
            <button class="btn small primary" type="button" data-start
                    data-date="${escapeHtml(currentDate)}"
                    data-classroom="${row.classroom_id}"
                    data-subject="${row.subject_id}"
                    data-time="${escapeHtml(row.time)}">Start</button>
          </span>
        </div>`;
      })
      .join("");
  };

  const loadDay = async (iso) => {
    currentDate = iso;
    dayTitle.textContent = "Timetable";
    daySub.textContent = "";
    loading(dayBody, "Loading timetable…");
    try {
      const url = dayUrlTemplate.replace("__date__", encodeURIComponent(iso));
      const response = await fetch(url, { headers: { Accept: "application/json" } });
      const data = await response.json();
      if (!response.ok || !data.ok) {
        lastDayData = null;
        loading(dayBody, data.message || "Could not load this date.");
        return;
      }
      lastDayData = data;
      dayTitle.textContent = data.label;
      daySub.textContent = `${data.weekday} · each period is 50 minutes`;
      if (editorDate) editorDate.value = iso;
      dayBody.innerHTML = renderDay(data);
    } catch (error) {
      lastDayData = null;
      loading(dayBody, "Could not load this date. Check the server and try Refresh.");
    }
  };

  const openDay = async (iso) => {
    exitEditMode();
    openLayer(dayModal);
    await loadDay(iso);
    if (editOnOpen) setEditMode(true);
  };

  function exitEditMode() {
    editing = false;
    if (editor) editor.hidden = true;
    if (editorStatus) {
      editorStatus.textContent = "";
      editorStatus.classList.remove("error");
    }
    if (dayEdit) dayEdit.textContent = "Edit timetable";
  }

  const setEditMode = (on) => {
    editing = on;
    if (editor) editor.hidden = !on;
    if (editorStatus) {
      editorStatus.textContent = "";
      editorStatus.classList.remove("error");
    }
    if (editorDate && currentDate) editorDate.value = currentDate;
    if (dayEdit) dayEdit.textContent = on ? "Done editing" : "Edit timetable";
    if (lastDayData) {
      dayBody.innerHTML = renderDay(lastDayData);
    } else if (currentDate) {
      loadDay(currentDate);
    }
  };

  const assignFree = (row) => {
    if (!editor) return;
    if (!editing) setEditMode(true);
    const periodSelect = editor.querySelector('select[name="start_time"]');
    if (periodSelect) periodSelect.value = row.time;
    if (editorStatus) {
      editorStatus.textContent = `Choose a class and subject for ${row.label} (${row.time}–${row.end}).`;
      editorStatus.classList.remove("error");
    }
    editor.scrollIntoView({ block: "nearest", behavior: "smooth" });
    editor.querySelector('select[name="subject_id"]')?.focus();
  };

  const openRoster = async (sessionId) => {    openLayer(rosterModal);
    rosterTitle.textContent = "Attendance list";
    rosterSub.textContent = "";
    rosterDetailLink.href = "#";
    loading(rosterBody, "Loading student list…");
    try {
      const url = rosterUrlTemplate.replace(/\/0\/roster$/, `/${sessionId}/roster`);
      const response = await fetch(url, { headers: { Accept: "application/json" } });
      const data = await response.json();
      if (!response.ok || !data.ok) {
        loading(rosterBody, data.message || "Could not load this session.");
        return;
      }
      const students = data.students || [];
      const present = students.filter((row) => row.status === "present").length;
      const absent = students.filter((row) => row.status === "absent").length;
      const pending = students.length - present - absent;

      rosterTitle.textContent = `${data.session.subject} · ${data.session.classroom}`;
      rosterSub.textContent = `${data.session.date} · ${data.session.time} · ${present} present, ${absent} absent, ${pending} pending`;
      rosterDetailLink.href = data.session.detail_url;

      if (!students.length) {
        loading(rosterBody, "This class has no students yet.");
        return;
      }
      rosterBody.innerHTML = `
        <table>
          <thead><tr><th>USN</th><th>Name</th><th>Status</th><th>Source</th><th>Time</th></tr></thead>
          <tbody>
            ${students.map((student) => `
              <tr>
                <td>${escapeHtml(student.usn)}</td>
                <td>${escapeHtml(student.name)}</td>
                <td>${statusBadge(student.status)}</td>
                <td>${student.source ? escapeHtml(student.source) : "—"}</td>
                <td>${student.time ? escapeHtml(student.time) : "—"}</td>
              </tr>`).join("")}
          </tbody>
        </table>`;
    } catch (error) {
      loading(rosterBody, "Could not load this session. Try again.");
    }
  };

  const startSlot = async (button) => {
    button.disabled = true;
    const original = button.textContent;
    button.textContent = "Starting…";
    try {
      const response = await fetch(startUrl, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": csrf,
          Accept: "application/json",
        },
        body: JSON.stringify({
          date: button.dataset.date,
          classroom_id: Number(button.dataset.classroom),
          subject_id: Number(button.dataset.subject),
          time: button.dataset.time,
        }),
      });
      const data = await response.json();
      if (data.ok && data.redirect) {
        window.location.href = data.redirect;
        return;
      }
      window.alert(data.message || "Could not start this session.");
    } catch (error) {
      window.alert("Could not start this session. Check the server and try again.");
    }
    button.disabled = false;
    button.textContent = original;
  };

  const removeSlot = async (button) => {
    const slotId = Number(button.dataset.removeSlot);
    if (!slotId) return;
    button.disabled = true;
    const url = deleteUrlTemplate.replace(/\/0\/delete$/, `/${slotId}/delete`);
    try {
      const response = await fetch(url, {
        method: "POST",
        headers: {
          "X-CSRFToken": csrf,
          "X-Requested-With": "fetch",
          Accept: "application/json",
        },
      });
      const data = await response.json();
      if (!response.ok || !data.ok) {
        editorStatus.textContent = data.message || "Could not remove this slot.";
        editorStatus.classList.add("error");
        button.disabled = false;
        return;
      }
      editorStatus.textContent = data.message || "Slot removed.";
      editorStatus.classList.remove("error");
      await loadDay(currentDate);
    } catch (error) {
      editorStatus.textContent = "Could not remove this slot. Try again.";
      editorStatus.classList.add("error");
      button.disabled = false;
    }
  };

  if (editor) {
    editor.addEventListener("submit", async (event) => {
      event.preventDefault();
      const form = event.currentTarget;
      const submit = form.querySelector('button[type="submit"]');
      editorStatus.textContent = "Adding…";
      editorStatus.classList.remove("error");
      submit.disabled = true;
      try {
        const response = await fetch(addUrl, {
          method: "POST",
          body: new FormData(form),
          headers: { "X-Requested-With": "fetch", Accept: "application/json" },
        });
        const data = await response.json();
        if (!response.ok || !data.ok) {
          editorStatus.textContent = data.message || "Could not add this subject.";
          editorStatus.classList.add("error");
          return;
        }
        editorStatus.textContent = data.message || "Subject added.";
        await loadDay(currentDate);
      } catch (error) {
        editorStatus.textContent = "Could not add this subject. Try again.";
        editorStatus.classList.add("error");
      } finally {
        submit.disabled = false;
      }
    });
  }

  document.addEventListener("click", (event) => {
    const closer = event.target.closest("[data-close]");
    if (closer) {
      closeLayer(closer.dataset.close === "day" ? dayModal : rosterModal);
      return;
    }
    const cell = event.target.closest("[data-date]");
    if (cell && root.contains(cell)) {
      openDay(cell.dataset.date);
    }
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      if (!rosterModal.hidden) {
        closeLayer(rosterModal);
      } else if (!dayModal.hidden) {
        closeLayer(dayModal);
      }
      return;
    }
    const cell = document.activeElement;
    if (
      cell &&
      cell.matches("[data-date]") &&
      (event.key === "Enter" || event.key === " ")
    ) {
      event.preventDefault();
      openDay(cell.dataset.date);
    }
  });

  dayBody.addEventListener("click", (event) => {
    const start = event.target.closest("[data-start]");
    if (start) {
      event.stopPropagation();
      startSlot(start);
      return;
    }
    const remove = event.target.closest("[data-remove-slot]");
    if (remove) {
      event.stopPropagation();
      removeSlot(remove);
      return;
    }
    const free = event.target.closest("[data-free-start]");
    if (free) {
      assignFree({
        time: free.dataset.freeStart,
        end: free.dataset.freeEnd,
        label: free.dataset.freeLabel,
      });
      return;
    }
    const row = event.target.closest("[data-session]");
    if (row) {
      openRoster(Number(row.dataset.session));
    }
  });

  dayRefresh.addEventListener("click", () => {
    if (currentDate) loadDay(currentDate);
  });

  dayEdit?.addEventListener("click", () => {
    setEditMode(!editing);
  });

  const calendarEdit = document.getElementById("calendar-edit");
  calendarEdit?.addEventListener("click", () => {
    editOnOpen = !editOnOpen;
    calendarEdit.textContent = editOnOpen ? "Finish editing" : "Edit timetable";
    calendarEdit.classList.toggle("primary", editOnOpen);
    if (!dayModal.hidden && currentDate) {
      setEditMode(editOnOpen);
    }
  });

  document.getElementById("calendar-refresh")?.addEventListener("click", () => {
    window.location.reload();
  });
})();
