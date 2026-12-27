for (const button of document.querySelectorAll("button[data-copy]")) {
  const original = button.textContent;
  button.addEventListener("click", async () => {
    const code = document.getElementById(button.dataset.copy);
    try {
      await navigator.clipboard.writeText(code.innerText);
      button.textContent = "已复制";
    } catch {
      window.getSelection().selectAllChildren(code);
      button.textContent = "请手动复制";
    }
    setTimeout(() => { button.textContent = original; }, 1800);
  });
}

// Display metadata only. Installation and signature checks are handled on the car.
async function renderApps() {
  const response = await fetch("/store/repo.json");
  if (!response.ok) return;
  const {packages} = await response.json();
  const list = document.getElementById("apps");
  for (const {manifest, icon_png} of packages) {
    const link = document.createElement("a");
    link.href = "https://github.com/lcy0828/evuios-store/tree/main/apps/" + encodeURIComponent(manifest.app_id);
    link.title = manifest.summary;
    if (icon_png) {
      const icon = new Image();
      icon.src = "data:image/png;base64," + icon_png;
      icon.alt = "";
      link.append(icon);
    }
    const version = document.createElement("small");
    version.textContent = manifest.version;
    link.append(manifest.name, version);
    list.append(link);
  }
}
renderApps().catch(() => { document.getElementById("apps").hidden = true; });
