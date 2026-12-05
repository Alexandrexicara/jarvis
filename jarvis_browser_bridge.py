# -*- coding: utf-8 -*-
"""Bridge HTTP local do JARVIS. Acesso restrito à máquina e origens configuradas."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
from urllib.parse import urlparse

from browser_controller import get_browser
from browser_agent_tools import BrowserAgentTools

HOST = "127.0.0.1"
PORT = int(os.environ.get("JARVIS_BROWSER_BRIDGE_PORT", "8765"))
PROFILE = Path(os.environ.get("JARVIS_BROWSER_PROFILE", ".jarvis-browser-profile"))
DEFAULT_ORIGINS = {
    "http://127.0.0.1:8000", "http://localhost:8000",
    "http://127.0.0.1:5500", "http://localhost:5500",
}
def allowed_origins():
    configured = os.environ.get("JARVIS_BROWSER_ALLOWED_ORIGINS", "")
    return DEFAULT_ORIGINS | {x.strip().rstrip("/") for x in configured.split(",") if x.strip()}

def browser_tools():
    browser = get_browser(PROFILE)
    return browser, BrowserAgentTools(browser)

class Handler(BaseHTTPRequestHandler):
    server_version = "JarvisBrowserBridge/2"

    def _origin_ok(self):
        origin = self.headers.get("Origin")
        return not origin or origin.rstrip("/") in allowed_origins()

    def _cors(self):
        origin = self.headers.get("Origin")
        if origin and origin.rstrip("/") in allowed_origins():
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")

    def _json(self, data, status=200):
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self._cors()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _body(self):
        length = int(self.headers.get("Content-Length", "0"))
        if length < 0 or length > 1_048_576:
            raise ValueError("Corpo da requisição excede 1 MB.")
        raw = self.rfile.read(length) if length else b"{}"
        data = json.loads(raw or b"{}")
        if not isinstance(data, dict):
            raise ValueError("O corpo deve ser um objeto JSON.")
        return data

    def do_OPTIONS(self):
        if not self._origin_ok():
            self._json({"success": False, "error": "Origem não autorizada."}, 403)
            return
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self):
        if not self._origin_ok():
            self._json({"success": False, "error": "Origem não autorizada."}, 403)
            return
        route = urlparse(self.path).path
        if route == "/health":
            self._json({"success": True, "service": "JARVIS Browser Bridge", "port": PORT})
        elif route == "/browser":
            try:
                browser, _ = browser_tools()
                self._json({"success": True, "browser": browser.page_info().get("url", "")})
            except Exception as exc:
                self._json({"success": False, "error": str(exc)}, 500)
        else:
            self._json({"success": False, "error": "Rota não encontrada."}, 404)

    def do_POST(self):
        if not self._origin_ok():
            self._json({"success": False, "error": "Origem não autorizada."}, 403)
            return
        try:
            data = self._body()
            route = urlparse(self.path).path
            browser, tools = browser_tools()
            if route == "/open":
                url = str(data.get("url", "")).strip()
                if url and not urlparse(url).scheme:
                    url = "https://" + url
                result = browser.open_url(url)
            elif route == "/back": result = browser.back()
            elif route == "/forward": result = browser.forward()
            elif route == "/reload": result = browser.reload()
            elif route == "/inspect": result = tools.inspect_page(data.get("max_chars", 12000))
            elif route == "/fill": result = tools.fill(data.get("target",""), data.get("value",""), data.get("by","label"))
            elif route == "/select": result = tools.select(data.get("target",""), data.get("value",""), data.get("by","label"))
            elif route == "/check": result = tools.check(data.get("target",""), data.get("checked",True), data.get("by","label"))
            elif route == "/click-text": result = tools.click(data.get("text",""), "text")
            elif route == "/click": result = tools.click(data.get("target",""), data.get("by","text"))
            elif route == "/press": result = tools.press(data.get("key",""))
            elif route == "/type":
                browser._ensure()
                browser._page.keyboard.type(str(data.get("text","")))
                result = {"success":True,"message":"Texto digitado.","url":browser._page.url}
            elif route == "/screenshot": result = tools.screenshot(data.get("full_page",False))
            elif route == "/submit": result = tools.submit(data.get("confirmed",False), data.get("selector","form"))
            else:
                self._json({"success":False,"error":"Rota não encontrada."},404)
                return
            self._json(result, 200 if result.get("success") else 400)
        except ValueError as exc:
            self._json({"success":False,"error":str(exc)},400)
        except Exception as exc:
            self._json({"success":False,"error":str(exc)},500)

    def log_message(self, fmt, *args):
        print("[JARVIS Browser Bridge] " + (fmt % args))

if __name__ == "__main__":
    print(f"JARVIS Browser Bridge em http://{HOST}:{PORT}")
    print("Acesso local; origens web adicionais em JARVIS_BROWSER_ALLOWED_ORIGINS.")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
