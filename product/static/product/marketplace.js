document.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-copy-target]");
  if (!button) return;

  const target = document.getElementById(button.dataset.copyTarget);
  const status = button.parentElement.querySelector("[data-copy-status]");
  if (!target || !status) return;

  try {
    await navigator.clipboard.writeText(target.value);
    status.textContent = "Copied.";
  } catch {
    status.textContent = "Copy failed. Select and copy the draft manually.";
  }
});
