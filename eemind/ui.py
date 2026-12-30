"""Local-only web application for EEMind. No third-party runtime dependencies."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from secrets import token_hex
from threading import Lock
import webbrowser

from .contracts import parse_json
from .workbench import CASES, Workbench, manifest
from .topology import projects

STATIC = Path(__file__).with_name("web")
ASSETS = {"": ("index.html", "text/html"), "app.js": ("app.js", "text/javascript"),
          "wizard.js": ("wizard.js", "text/javascript"), "wizard.css": ("wizard.css", "text/css"),
          "electrical.js": ("electrical.js", "text/javascript"),
          "electrical.css": ("electrical.css", "text/css"),
          "harness.js": ("harness.js", "text/javascript"),
          "harness.css": ("harness.css", "text/css"),
          "layout.js": ("layout.js", "text/javascript"), "layout.css": ("layout.css", "text/css"),
          "mating.js": ("mating.js", "text/javascript"),
          "engineering.js": ("engineering.js", "text/javascript"),
          "engineering.css": ("engineering.css", "text/css"),
          "intelligence.js": ("intelligence.js", "text/javascript"),
          "intelligence.css": ("intelligence.css", "text/css"),
          "importer.js": ("importer.js", "text/javascript"),
          "evidence.js": ("evidence.js", "text/javascript"),
          "compare.js": ("compare.js", "text/javascript"), "compare.css": ("compare.css", "text/css"),
          "style.css": ("style.css", "text/css"), "diagram.js": ("diagram.js", "text/javascript")}
MAX_BODY = 12 * 1024 * 1024


class Server(ThreadingHTTPServer):
    # Wait for an in-flight editor operation to close its owned session on shutdown.
    daemon_threads = False

    def __init__(self, workspace, port=0):
        super().__init__(("127.0.0.1", port), Handler)
        self.workspace = workspace
        self.token = token_hex(24)
        self.origin = "http://127.0.0.1:" + str(self.server_port)
        self.busy = Lock()


class Handler(BaseHTTPRequestHandler):
    timeout = 15

    def log_message(self, *args):
        pass

    def respond(self, status, body, mime="application/json", download=None):
        if mime == "application/json" and not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf8")
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; "
                         "style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; "
                         "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        if download:
            self.send_header("Content-Disposition", f'attachment; filename="{download}"')
        self.end_headers()
        self.wfile.write(body)

    def allowed(self):
        return (self.headers.get("Host") == self.server.origin[7:]
                and self.headers.get("Origin", self.server.origin) == self.server.origin
                and self.headers.get("Sec-Fetch-Site") not in ("cross-site", "same-site"))

    def do_GET(self):
        if not self.allowed():
            return self.respond(403, {"error": "仅限本机工作台"})
        name = self.path[1:]
        if name == "api/cases":
            return self.respond(200, [[*c, projects(manifest({"case": c[0]}))] for c in CASES])
        if name in ASSETS:
            file, mime = ASSETS[name]
            raw = (STATIC / file).read_bytes()
            if not name:
                raw = raw.replace(b"__TOKEN__", self.server.token.encode())
            return self.respond(200, raw, mime)
        if name.startswith("files/") and name.count("/") == 2:
            _, key, filename = name.split("/")
            try:
                path = self.server.workspace.artifact(key, filename)
                raw = path.read_bytes()
            except (ValueError, OSError):
                return self.respond(404, {"error": "结果已过期或文件不存在"})
            mime = {".csv": "text/csv", ".json": "application/json", ".html": "text/html", ".ioc": "text/plain"}[path.suffix]
            return self.respond(200, raw, mime, None if path.suffix == ".html" else filename)
        self.respond(404, {"error": "未知资源"})

    def do_POST(self):
        if not self.allowed() or self.headers.get("X-EEMind") != self.server.token:
            return self.respond(403, {"error": "本地工作台已重启，请刷新页面"})
        routes = {"/api/review": self.server.workspace.review, "/api/solve": self.server.workspace.solve,
                  "/api/replay": self.server.workspace.replay,
                  "/api/electrical": self.server.workspace.electrical,
                  "/api/harness": self.server.workspace.harness,
                  "/api/assembly": self.server.workspace.assembly,
                  "/api/select": self.server.workspace.select,
                  "/api/ampacity": self.server.workspace.ampacity,
                  "/api/route": self.server.workspace.route,
                  "/api/drawing": self.server.workspace.drawing,
                  "/api/manufacture": self.server.workspace.manufacture,
                  "/api/testplan": self.server.workspace.testplan,
                  "/api/muxrepair": self.server.workspace.muxrepair,
                  "/api/cubemx": self.server.workspace.cubemx,
                  "/api/pincheck": self.server.workspace.pincheck,
                  "/api/recognize": self.server.workspace.recognize,
                  "/api/datasheet": self.server.workspace.datasheet,
                  "/api/powertree": self.server.workspace.powertree,
                  "/api/diagnose": self.server.workspace.diagnose,
                  "/api/assistant": self.server.workspace.assistant,
                  "/api/repair": self.server.workspace.repair,
                  "/api/catalog": self.server.workspace.catalog, "/api/inspect": self.server.workspace.inspect_boards,
                  "/api/template": self.server.workspace.template, "/api/preflight": self.server.workspace.preflight,
                  "/api/compare": self.server.workspace.compare, "/api/pin": self.server.workspace.pin}
        if self.path not in routes:
            return self.respond(404, {"error": "未知操作"})
        if self.headers.get_content_type() != "application/json":
            return self.respond(415, {"error": "仅接受 JSON"})
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= MAX_BODY or self.headers.get("Transfer-Encoding"):
                return self.respond(413, {"error": "输入应为非空 JSON，请求上限为 12 MiB"})
            request = parse_json(self.rfile.read(size).decode("utf8"))
            if not isinstance(request, dict):
                raise ValueError("请求必须是 JSON 对象")
            if not self.server.busy.acquire(blocking=False):
                return self.respond(409, {"error": "另一个任务正在运行，请稍后再试"})
            try:
                result = routes[self.path](request)
            finally:
                self.server.busy.release()
            self.respond(200, result)
        except (BrokenPipeError, ConnectionResetError):
            return
        except (ValueError, RuntimeError, OSError, TypeError, KeyError, OverflowError) as exc:
            self.respond(400, {"error": str(exc)[:600]})
        except Exception as exc:
            self.respond(500, {"error": "任务失败，请检查输入或本地客户端 · " + type(exc).__name__})


def serve(config, port, no_browser):
    with Server(Workbench(config), port) as server:
        print(f"EEMind  {server.origin}/    Ctrl+C 停止工作台", flush=True)
        if not no_browser:
            try:
                opened = webbrowser.open(server.origin + "/")
            except (OSError, webbrowser.Error):
                opened = False
            if not opened:
                print("无法自动打开浏览器，请手动访问上方地址。", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("正在关闭本地工作台…")
