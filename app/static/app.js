(function () {
  const root = document.documentElement;
  const stored = localStorage.getItem("theme");
  if (stored) {
    root.setAttribute("data-theme", stored);
  }

  document.addEventListener("DOMContentLoaded", () => {
    const toggle = document.getElementById("theme-toggle");
    if (!toggle) return;
    toggle.addEventListener("click", () => {
      const current = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
      root.setAttribute("data-theme", current);
      localStorage.setItem("theme", current);
    });
  });
})();

function formatBytes(bytes) {
  const gb = bytes / 1024 ** 3;
  return gb.toFixed(1) + " GB";
}

function startStatusPolling() {
  const poll = () => {
    fetch("/api/status")
      .then((res) => res.json())
      .then((data) => {
        for (const [name, entry] of Object.entries(data)) {
          const statusEl = document.getElementById("status-" + name);
          const diskEl = document.getElementById("disk-" + name);
          if (statusEl) {
            const recorder = entry.recorder || {};
            if (recorder.error) {
              statusEl.textContent = "Unreachable: " + recorder.error;
            } else {
              statusEl.textContent = "Recording: " + (recorder.enabled ? "enabled" : "disabled");
              if (recorder.errorMessage) {
                statusEl.textContent += " (" + recorder.errorMessage + ")";
              }
            }
          }
          if (diskEl) {
            const disk = entry.disk || {};
            if (disk.error) {
              diskEl.textContent = "Disk: " + disk.error;
            } else {
              diskEl.textContent =
                "Free: " + formatBytes(disk.free_bytes) + " / " + formatBytes(disk.total_bytes);
              diskEl.classList.toggle("warning", !!disk.warning);
            }
          }
        }
      })
      .catch((err) => console.error("Status poll failed", err));
  };
  poll();
  setInterval(poll, 12000);
}
