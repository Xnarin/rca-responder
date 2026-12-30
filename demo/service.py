"""재시작 연습용 서비스. 고장을 켤 수 있다.

    POST /fault/hang    메모리에만 남는 고장. 재시작하면 낫는다
    POST /fault/config  파일에 남는 고장. 재시작해도 낫지 않는다
    POST /fault/none    고친다
    GET  /boots         지금까지 켜진 횟수
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BOOTS, CONFIG = Path("/tmp/boots"), Path("/tmp/bad_config")
with BOOTS.open("a") as f:
    f.write("x")
hang = False


class Handler(BaseHTTPRequestHandler):
    def answer(self, code, text):
        body = text.encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/boots":
            return self.answer(200, str(BOOTS.stat().st_size))
        broken = hang or CONFIG.exists()
        self.answer(503 if broken else 200, "broken" if broken else "ok")

    def do_POST(self):
        global hang
        kind = self.path.rsplit("/", 1)[-1]
        hang = kind == "hang"
        CONFIG.touch() if kind == "config" else CONFIG.unlink(missing_ok=True)
        self.answer(200, kind)

    def log_message(self, *a):
        pass


ThreadingHTTPServer(("", 8080), Handler).serve_forever()
