/* KVKK Kalkanı — ChatGPT / Gemini / Claude üzerine yüzen gizlilik araç çubuğu */
(() => {
  if (document.getElementById("kvkk-kalkani-float")) return;

  const bar = document.createElement("div");
  bar.id = "kvkk-kalkani-float";
  Object.assign(bar.style, {
    position: "fixed",
    bottom: "22px",
    right: "22px",
    zIndex: "2147483647",
    display: "flex",
    alignItems: "center",
    gap: "8px",
    background: "rgba(15, 23, 42, 0.94)",
    color: "#FFFFFF",
    padding: "8px 12px",
    borderRadius: "999px",
    boxShadow: "0 10px 28px rgba(15, 23, 42, 0.35)",
    border: "1px solid rgba(129, 140, 248, 0.45)",
    fontFamily: "'Segoe UI', sans-serif",
    fontSize: "12.5px",
  });

  const btnMask = document.createElement("button");
  btnMask.textContent = "🛡️ KVKK Maskele";
  Object.assign(btnMask.style, {
    background: "linear-gradient(135deg, #4F46E5, #2563EB)",
    color: "#FFFFFF",
    border: "none",
    borderRadius: "999px",
    padding: "6px 12px",
    fontWeight: "700",
    cursor: "pointer",
    fontSize: "12px",
  });

  const btnRestore = document.createElement("button");
  btnRestore.textContent = "🔓 Seçileni Çöz";
  Object.assign(btnRestore.style, {
    background: "rgba(255, 255, 255, 0.12)",
    color: "#F8FAFC",
    border: "1px solid rgba(148, 163, 184, 0.35)",
    borderRadius: "999px",
    padding: "6px 11px",
    fontWeight: "600",
    cursor: "pointer",
    fontSize: "12px",
  });

  const statusSpan = document.createElement("span");
  statusSpan.style.fontSize = "11.5px";
  statusSpan.style.color = "#A7F3D0";
  statusSpan.style.display = "none";

  bar.appendChild(btnMask);
  bar.appendChild(btnRestore);
  bar.appendChild(statusSpan);
  document.body.appendChild(bar);

  function notify(msg, isErr = false) {
    statusSpan.textContent = msg;
    statusSpan.style.color = isErr ? "#FCA5A5" : "#A7F3D0";
    statusSpan.style.display = "inline";
    setTimeout(() => (statusSpan.style.display = "none"), 3500);
  }

  function findActivePromptBox() {
    const selectors = [
      "textarea#prompt-textarea",
      "div#prompt-textarea[contenteditable='true']",
      "div.ql-editor[contenteditable='true']",
      "div.ProseMirror[contenteditable='true']",
      "textarea",
      "[contenteditable='true']",
    ];
    for (const sel of selectors) {
      const el = document.querySelector(sel);
      if (el && el.offsetParent !== null) return el;
    }
    return null;
  }

  function readBoxText(el) {
    return el.tagName === "TEXTAREA" || el.tagName === "INPUT" ? el.value : el.innerText;
  }

  function writeBoxText(el, val) {
    if (el.tagName === "TEXTAREA" || el.tagName === "INPUT") {
      el.value = val;
      el.dispatchEvent(new Event("input", { bubbles: true }));
    } else {
      el.focus();
      el.innerText = val;
      el.dispatchEvent(new InputEvent("input", { bubbles: true, data: val }));
    }
  }

  btnMask.addEventListener("click", async () => {
    const box = findActivePromptBox();
    if (!box) return notify("Metin kutusu bulunamadı.", true);
    const raw = (readBoxText(box) || "").trim();
    if (!raw) return notify("Önce mesajınızı yazın.", true);

    const cfg = await chrome.storage.local.get(["apiUrl", "method"]);
    const apiUrl = (cfg.apiUrl || "http://localhost:8000").replace(/\/$/, "");
    const method = cfg.method || "hybrid";

    try {
      const resp = await fetch(`${apiUrl}/proxy/prepare`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: raw, method }),
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      writeBoxText(box, data.masked_text);
      await chrome.storage.local.set({ lastKeyMap: data.key_map || {} });
      notify(`✅ ${data.detected_count} veri gizlendi (Risk 0/100)`);
    } catch (_) {
      notify("Yerel API (localhost:8000) kapalı.", true);
    }
  });

  btnRestore.addEventListener("click", async () => {
    const selected = (window.getSelection()?.toString() || "").trim();
    if (!selected) return notify("Önce AI yanıtından bir metin seçin.", true);
    const cfg = await chrome.storage.local.get(["apiUrl", "lastKeyMap"]);
    const apiUrl = (cfg.apiUrl || "http://localhost:8000").replace(/\/$/, "");
    const keyMap = cfg.lastKeyMap || {};
    if (Object.keys(keyMap).length === 0) return notify("Kayıtlı çözüm anahtarı yok.", true);

    try {
      const resp = await fetch(`${apiUrl}/proxy/restore`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ masked_text: selected, key_map: keyMap }),
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      await navigator.clipboard.writeText(data.restored_text);
      notify(`🔓 ${data.replaced_count} veri çözüldü ve panoya kopyalandı!`);
    } catch (_) {
      notify("Geri çözüm başarısız.", true);
    }
  });
})();
