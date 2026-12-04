(() => {
  const modal = document.getElementById("delete-user-modal");
  if (!modal) return;

  const form = document.getElementById("delete-user-form");
  const sub = document.getElementById("delete-modal-sub");
  const question = document.getElementById("delete-question");
  const input = document.getElementById("delete-confirm");
  const finalBtn = document.getElementById("delete-final");
  const continueBtn = document.getElementById("delete-continue");
  const steps = [...modal.querySelectorAll("[data-delete-step]")];
  const urlTemplate = modal.dataset.deleteUrl;

  const showStep = (number) => {
    steps.forEach((step) => {
      step.hidden = step.dataset.deleteStep !== String(number);
    });
    if (number === 1 && continueBtn) continueBtn.focus();
    if (number === 3) input.focus();
  };

  const openModal = (id, username) => {
    sub.textContent = username;
    question.textContent = `Are you sure you want to remove this user (${username})?`;
    form.action = urlTemplate.replace(/\/0\/delete$/, `/${id}/delete`);
    input.value = "";
    finalBtn.disabled = true;
    finalBtn.textContent = "Delete user";
    showStep(1);
    modal.hidden = false;
    document.body.classList.add("modal-open");
  };

  const closeModal = () => {
    modal.hidden = true;
    document.body.classList.remove("modal-open");
  };

  document.querySelectorAll("[data-delete-user]").forEach((button) => {
    button.addEventListener("click", () => {
      openModal(button.dataset.deleteUser, button.dataset.username);
    });
  });

  modal.addEventListener("click", (event) => {
    if (event.target.closest("[data-delete-close]")) {
      closeModal();
      return;
    }
    const next = event.target.closest("[data-delete-next]");
    if (next) showStep(Number(next.dataset.deleteNext));
  });

  input.addEventListener("input", () => {
    finalBtn.disabled = input.value.trim() !== "remove";
  });

  form.addEventListener("submit", () => {
    finalBtn.disabled = true;
    finalBtn.textContent = "Removing…";
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !modal.hidden) closeModal();
  });
})();
