"""Windows desktop launcher for the local Research Box service."""
import ctypes
from http.client import HTTPConnection
import json
import webbrowser

import service


if __name__ == "__main__":
    try:
        port = service.settings.current(service.settings.ROOT).port
        origin = f"http://127.0.0.1:{port}"
        service.main(open_browser=True)
    except service.Rejected as exc:
        ctypes.windll.user32.MessageBoxW(None, str(exc), "Research Box", 0x10)
    except OSError:
        try:
            conn = HTTPConnection("127.0.0.1", port, timeout=2)
            try:
                conn.request("GET", "/api/health")
                response = conn.getresponse()
                identity = json.loads(response.read(1024)) if response.status == 200 else {}
            finally:
                conn.close()
            if not isinstance(identity, dict) or identity.get("service") != "research-box":
                raise ValueError("服务标识不符")
            webbrowser.open(origin + "/")
        except (OSError, ValueError):
            ctypes.windll.user32.MessageBoxW(None, f"无法启动本机 Research Box（端口 {port}）。",
                                             "Research Box", 0x10)
