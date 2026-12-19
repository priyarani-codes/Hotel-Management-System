/* =========================================
   HOTEL MANAGEMENT SYSTEM
   JavaScript Functions
========================================= */

document.addEventListener("DOMContentLoaded", function () {
  // 1. Confirmation before important form submissions
  const confirmForms = document.querySelectorAll("form[data-confirm]");

  confirmForms.forEach(function (form) {
    form.addEventListener("submit", function (event) {
      const message =
        form.getAttribute("data-confirm") ||
        "Are you sure you want to continue?";

      if (!confirm(message)) {
        event.preventDefault();
      }
    });
  });

  // 2. Prevent selecting past dates in date inputs
  const today = new Date();
  const year = today.getFullYear();
  const month = String(today.getMonth() + 1).padStart(2, "0");
  const day = String(today.getDate()).padStart(2, "0");
  const todayDate = `${year}-${month}-${day}`;

  document.querySelectorAll('input[type="date"]').forEach(function (input) {
    if (!input.hasAttribute("min")) {
      input.setAttribute("min", todayDate);
    }
  });

  // 3. Automatically hide alert messages after a few seconds
  const alerts = document.querySelectorAll(".alert");

  alerts.forEach(function (alert) {
    setTimeout(function () {
      alert.style.transition = "opacity 0.5s ease";
      alert.style.opacity = "0";

      setTimeout(function () {
        alert.style.display = "none";
      }, 500);
    }, 4000);
  });

  // 4. Prevent negative values in number inputs
  document.querySelectorAll('input[type="number"]').forEach(function (input) {
    input.addEventListener("input", function () {
      if (input.value !== "" && Number(input.value) < 0) {
        input.value = 0;
      }
    });
  });

  // 5. Basic required-field validation
  document.querySelectorAll("form").forEach(function (form) {
    form.addEventListener("submit", function (event) {
      const requiredFields = form.querySelectorAll("[required]");

      for (const field of requiredFields) {
        if (!field.value.trim()) {
          event.preventDefault();
          field.focus();
          alert("Please fill all required fields.");
          return;
        }
      }
    });
  });
});
