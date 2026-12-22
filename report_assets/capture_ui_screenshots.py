"""Canlı KVKK Kalkanı Streamlit uygulamasından yüksek çözünürlüklü ekran görüntüleri alır."""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request

import websocket

OUT_DIR = "report_assets"
TMP_PROFILE = os.path.abspath(os.path.join(OUT_DIR, "_tmp_chrome"))
PORT = 8511
CDP_PORT = 9234
CHROME_EXE = r"C:\Program Files\Google\Chrome\Application\chrome.exe"


class CDPClient:
    def __init__(self, ws_url: str) -> None:
        self.ws = websocket.create_connection(ws_url, timeout=60)
        self.msg_id = 0

    def call(self, method: str, params: dict | None = None) -> dict:
        self.msg_id += 1
        payload = {"id": self.msg_id, "method": method, "params": params or {}}
        self.ws.send(json.dumps(payload))
        while True:
            raw = self.ws.recv()
            msg = json.loads(raw)
            if msg.get("id") == self.msg_id:
                if "error" in msg:
                    raise RuntimeError(f"CDP error in {method}: {msg['error']}")
                return msg.get("result", {})

    def eval_js(self, expr: str):
        res = self.call(
            "Runtime.evaluate",
            {"expression": expr, "returnByValue": True, "awaitPromise": True},
        )
        return res.get("result", {}).get("value")

    def click_button_containing(self, needle: str, timeout: float = 15.0) -> bool:
        js = f"""
        (() => {{
            const btns = Array.from(document.querySelectorAll('button'));
            const hit = btns.find(b => (b.innerText || '').includes({json.dumps(needle)}));
            if (hit) {{
                hit.scrollIntoView({{block: 'center'}});
                hit.click();
                return true;
            }}
            return false;
        }})()
        """
        t0 = time.time()
        while time.time() - t0 < timeout:
            if self.eval_js(js):
                return True
            time.sleep(0.4)
        return False

    def wait_for_text(self, needle: str, timeout: float = 45.0) -> bool:
        js = f"(document.body && document.body.innerText || '').includes({json.dumps(needle)})"
        t0 = time.time()
        while time.time() - t0 < timeout:
            if self.eval_js(js):
                return True
            time.sleep(0.5)
        return False

    def wait_idle(self, min_wait: float = 1.2, max_wait: float = 40.0) -> None:
        time.sleep(min_wait)
        t0 = time.time()
        while time.time() - t0 < max_wait:
            busy = self.eval_js(
                "Boolean(document.querySelector('[data-testid=\"stSpinner\"]'))"
            )
            if not busy:
                time.sleep(0.6)
                return
            time.sleep(0.4)

    def screenshot(self, filename: str, scroll_y: int = 0) -> None:
        self.eval_js(
            f"""
            (() => {{
                const cands = [
                    document.querySelector('section.stMain'),
                    document.querySelector('[data-testid="stMain"]'),
                    document.querySelector('[data-testid="stAppViewContainer"]'),
                    document.scrollingElement,
                    document.documentElement
                ].filter(Boolean);
                for (const el of cands) {{
                    if (el.scrollHeight > el.clientHeight + 20) {{
                        el.scrollTop = {scroll_y};
                    }}
                }}
                window.scrollTo(0, {scroll_y});
            }})()
            """
        )
        time.sleep(0.5)
        res = self.call("Page.captureScreenshot", {"format": "png"})
        data = base64.b64decode(res["data"])
        out_path = os.path.join(OUT_DIR, filename)
        with open(out_path, "wb") as f:
            f.write(data)
        print(f"Kaydedildi: {out_path} ({len(data)/1024:.1f} KB)")

    def close(self) -> None:
        self.ws.close()


def wait_http(url: str, timeout: float = 40.0) -> None:
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                if r.status == 200:
                    return
        except Exception:
            time.sleep(0.4)
    raise TimeoutError(f"Sunucu ayağa kalkmadı: {url}")


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    if os.path.exists(TMP_PROFILE):
        shutil.rmtree(TMP_PROFILE, ignore_errors=True)
        shutil.rmtree(tmp_home, ignore_errors=True)

    tmp_home = os.path.abspath(os.path.join(OUT_DIR, "_tmp_st_home"))
    os.makedirs(os.path.join(tmp_home, ".streamlit"), exist_ok=True)
    with open(os.path.join(tmp_home, ".streamlit", "credentials.toml"), "w", encoding="utf-8") as cf:
        cf.write('[general]\nemail = ""\n')
    st_env = os.environ.copy()
    st_env.setdefault("HF_HOME", os.path.join(os.path.expanduser("~"), ".cache", "huggingface"))
    st_env["USERPROFILE"] = tmp_home
    st_env["HOME"] = tmp_home

    st_proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "streamlit",
            "run",
            "app.py",
            "--server.headless",
            "true",
            "--server.address",
            "127.0.0.1",
            "--server.port",
            str(PORT),
            "--browser.gatherUsageStats",
            "false",
        ],
        env=st_env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    ch_proc = None
    cdp = None

    try:
        wait_http(f"http://127.0.0.1:{PORT}/_stcore/health", timeout=45.0)
        ch_proc = subprocess.Popen(
            [
                CHROME_EXE,
                "--headless=new",
                "--disable-gpu",
                "--no-sandbox",
                "--window-size=1440,920",
                f"--remote-debugging-port={CDP_PORT}",
                f"--user-data-dir={TMP_PROFILE}",
                f"http://127.0.0.1:{PORT}",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        wait_http(f"http://127.0.0.1:{CDP_PORT}/json/list", timeout=25.0)
        with urllib.request.urlopen(f"http://127.0.0.1:{CDP_PORT}/json/list", timeout=5) as r:
            targets = json.loads(r.read().decode())
        page_target = next(t for t in targets if t.get("type") == "page")
        cdp = CDPClient(page_target["webSocketDebuggerUrl"])
        cdp.call("Page.enable")
        cdp.call(
            "Emulation.setDeviceMetricsOverride",
            {"width": 1440, "height": 920, "deviceScaleFactor": 2, "mobile": False},
        )

        # 1. Genel Bakış (Ana Sayfa)
        cdp.wait_for_text("Belgelerinizdeki Kişisel Verileri", timeout=35.0)
        cdp.wait_idle(1.5)
        cdp.screenshot("ui_1_genel_bakis.png", scroll_y=0)

        # 2. Belge & Metin Maskeleme -> Tara ve Maskele
        if cdp.click_button_containing("Belge Maskelemeye Başla"):
            cdp.wait_for_text("Kişisel Verileri Tara ve Maskele", timeout=20.0)
            cdp.wait_idle(1.0)
            if cdp.click_button_containing("Kişisel Verileri Tara ve Maskele"):
                cdp.wait_for_text("Tespit Edilen Veriler", timeout=60.0)
                cdp.wait_idle(1.5)
                cdp.screenshot("ui_2_maskeleme_sonuc.png", scroll_y=590)
                cdp.screenshot("ui_3_maskeleme_tablo.png", scroll_y=1050)

        # 3. Excel & CSV Gizlilik (k-Anonimlik)
        if cdp.click_button_containing("Excel & CSV Gizlilik"):
            cdp.wait_for_text("Excel ve CSV Listelerini", timeout=20.0)
            cdp.wait_idle(1.2)
            cdp.click_button_containing("Örnek Müşteri Tablosuyla Dene")
            cdp.wait_for_text("k-Anonim", timeout=20.0)
            cdp.wait_idle(1.5)
            cdp.screenshot("ui_4_excel_kanonimlik.png", scroll_y=360)

        # 4. Kıyaslama & Akademik
        if cdp.click_button_containing("Kıyaslama & Akademik"):
            cdp.wait_for_text("Model Kıyaslama", timeout=25.0)
            cdp.wait_idle(1.0)
            cdp.click_button_containing("Akademik Benchmark")
            cdp.wait_idle(1.5)
            cdp.screenshot("ui_5_akademik_analiz.png", scroll_y=290)

    finally:
        if cdp is not None:
            try:
                cdp.close()
            except Exception:
                pass
        if ch_proc is not None:
            ch_proc.terminate()
            try:
                ch_proc.wait(timeout=5)
            except Exception:
                ch_proc.kill()
        st_proc.terminate()
        try:
            st_proc.wait(timeout=5)
        except Exception:
            st_proc.kill()
        shutil.rmtree(TMP_PROFILE, ignore_errors=True)
        shutil.rmtree(tmp_home, ignore_errors=True)


if __name__ == "__main__":
    main()
