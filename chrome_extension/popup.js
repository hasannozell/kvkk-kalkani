const DEFAULT_API = "http://localhost:8000";

function showToast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  setTimeout(() => el.classList.add("hidden"), 2400);
}

async function getSettings() {
  const res = await chrome.storage.local.get(["apiUrl", "method", "lastKeyMap"]);
  return {
    apiUrl: res.apiUrl || DEFAULT_API,
    method: res.method || "hybrid",
    lastKeyMap: res.lastKeyMap || {},
  };
}

async function checkHealth() {
  const { apiUrl } = await getSettings();
  const badge = document.getElementById("statusBadge");
  try {
    const resp = await fetch(`${apiUrl.replace(/\/$/, "")}/health`);
    if (resp.ok) {
      badge.textContent = "● Yerel API Aktif";
      badge.className = "badge badge-online";
      return;
    }
  } catch (_) {}
  badge.textContent = "● API Kapalı";
  badge.className = "badge badge-offline";
}

document.querySelectorAll(".tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".panel").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById(`tab-${btn.dataset.tab}`).classList.add("active");
  });
});

document.getElementById("btnMask").addEventListener("click", async () => {
  const raw = document.getElementById("rawInput").value.trim();
  if (!raw) return showToast("Lütfen metin girin.");
  const { apiUrl, method } = await getSettings();

  try {
    const resp = await fetch(`${apiUrl.replace(/\/$/, "")}/proxy/prepare`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: raw, method }),
    });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();
    document.getElementById("maskedOutput").value = data.masked_text;
    const stats = document.getElementById("maskStats");
    stats.textContent = `✅ ${data.detected_count} kişisel veri gizlendi • Risk: ${data.risk_score}/100 → 0/100`;
    stats.classList.remove("hidden");
    await chrome.storage.local.set({ lastKeyMap: data.key_map || {} });
    showToast("Maskeleme tamamlandı ve anahtar yerel saklandı.");
  } catch (err) {
    showToast("Yerel API'ye ulaşılamadı (uvicorn api:app çalışıyor mu?).");
  }
});

document.getElementById("btnCopyMasked").addEventListener("click", async () => {
  const val = document.getElementById("maskedOutput").value;
  if (!val) return;
  await navigator.clipboard.writeText(val);
  showToast("Maskeli metin panoya kopyalandı.");
});

document.getElementById("btnRestore").addEventListener("click", async () => {
  const reply = document.getElementById("replyInput").value.trim();
  if (!reply) return showToast("Lütfen anonim yanıtı yapıştırın.");
  const { apiUrl, lastKeyMap } = await getSettings();
  if (!lastKeyMap || Object.keys(lastKeyMap).length === 0) {
    return showToast("Yerel kayıtlı çözüm anahtarı bulunamadı.");
  }
  try {
    const resp = await fetch(`${apiUrl.replace(/\/$/, "")}/proxy/restore`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ masked_text: reply, key_map: lastKeyMap }),
    });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();
    document.getElementById("restoredOutput").value = data.restored_text;
    showToast(`${data.replaced_count} etiket orijinal veriye döndürüldü.`);
  } catch (err) {
    showToast("Geri çözüm hatası: Yerel API'yi kontrol edin.");
  }
});

document.getElementById("btnCopyRestored").addEventListener("click", async () => {
  const val = document.getElementById("restoredOutput").value;
  if (!val) return;
  await navigator.clipboard.writeText(val);
  showToast("Geri çözülmüş metin kopyalandı.");
});

document.getElementById("btnSaveSettings").addEventListener("click", async () => {
  const apiUrl = document.getElementById("apiUrl").value.trim() || DEFAULT_API;
  const method = document.getElementById("methodSelect").value;
  await chrome.storage.local.set({ apiUrl, method });
  showToast("Ayarlar kaydedildi.");
  checkHealth();
});

(async () => {
  const { apiUrl, method, lastKeyMap } = await getSettings();
  document.getElementById("apiUrl").value = apiUrl;
  document.getElementById("methodSelect").value = method;
  const cnt = Object.keys(lastKeyMap || {}).length;
  if (cnt > 0) {
    document.getElementById("keyInfo").textContent = `🔑 Yerel kasada ${cnt} adet aktif etiket anahtarı hazır.`;
  }
  checkHealth();
})();
