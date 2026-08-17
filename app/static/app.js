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
          const indicatorEl = document.getElementById("rec-indicator-" + name);
          const fillEl = document.getElementById("disk-fill-" + name);
          const labelEl = document.getElementById("disk-label-" + name);

          const recorder = entry.recorder || {};
          const recording = !recorder.error && !!recorder.enabled;
          if (statusEl) {
            if (recorder.error) {
              statusEl.textContent = "Unreachable: " + recorder.error;
            } else {
              statusEl.textContent = "Recording: " + (recorder.enabled ? "enabled" : "disabled");
              if (recorder.errorMessage) {
                statusEl.textContent += " (" + recorder.errorMessage + ")";
              }
            }
          }
          if (indicatorEl) {
            indicatorEl.classList.toggle("live", recording);
            indicatorEl.title = recording ? "Recording" : "Not recording";
          }

          if (fillEl && labelEl) {
            const disk = entry.disk || {};
            if (disk.error) {
              labelEl.textContent = "Disk: " + disk.error;
              fillEl.style.width = "0%";
              fillEl.classList.remove("green", "amber", "red");
            } else {
              const freePercent = disk.total_bytes ? (disk.free_bytes / disk.total_bytes) * 100 : 0;
              const usedPercent = 100 - freePercent;
              fillEl.style.width = Math.max(0, Math.min(100, usedPercent)).toFixed(1) + "%";
              fillEl.classList.remove("green", "amber", "red");
              fillEl.classList.add(disk.level || "green");
              labelEl.textContent =
                Math.round(usedPercent) + "% full — " +
                formatBytes(disk.free_bytes) + " free / " + formatBytes(disk.total_bytes) + " total";
            }
          }
        }
      })
      .catch((err) => console.error("Status poll failed", err));
  };
  poll();
  setInterval(poll, 12000);
}
