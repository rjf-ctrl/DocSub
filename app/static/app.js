document.addEventListener("keydown", (event) => {
  if (event.key !== "Enter" || event.isComposing) return;

  const control = event.target.closest(
    "#desk-form input:not([type=hidden]):not([type=radio]), #desk-form select"
  );
  if (!control) return;

  event.preventDefault();

  const form = control.closest("#desk-form");
  const controls = Array.from(
    form.querySelectorAll(
      "input:not([type=hidden]):not([type=radio]), select"
    )
  ).filter((element) => !element.disabled);

  const currentIndex = controls.indexOf(control);
  if (currentIndex < 0) return;

  const next = controls[currentIndex + 1];
  if (next) {
    next.focus();
  } else {
    form.querySelector(".primary-button")?.focus();
  }
});
