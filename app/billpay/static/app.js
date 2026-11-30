// Minimal helpers. The app works without this file.
(function () {
  // Submit a filter form as soon as a select changes.
  document.querySelectorAll("form[data-autosubmit] select").forEach(function (select) {
    select.addEventListener("change", function () {
      select.form.submit();
    });
  });

  // Make the whole table row clickable. The id cell still holds a real link.
  document.querySelectorAll("tr[data-href]").forEach(function (row) {
    row.addEventListener("click", function (event) {
      if (event.target.closest("a, button, input, select")) {
        return;
      }
      window.location.href = row.getAttribute("data-href");
    });
  });
})();
