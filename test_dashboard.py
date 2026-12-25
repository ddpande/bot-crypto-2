import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
import pytest
from bot_core import new_state
from dashboard import allowed, handler


@pytest.mark.parametrize("header,ok", [
    ("localhost:9000", True), ("127.0.0.1:9000", True), ("192.168.1.5", True), ("[::1]:9000", True), ("100.101.102.103:9000", True),
    ("server-saya:9000", True), ("server-saya", True), ("pc.contoh.ts.net:9000", True), ("PC.contoh.ts.net.", True), ("bot.rumah.id", True),
    ("evil.com:9000", False), ("ts.net.evil.com:9000", False), ("evilts.net", False), (None, False), ("", False), ("[a", False)])
def test_alamat_yang_diterima(header, ok):
    assert allowed(header, "bot.rumah.id") is ok


def test_api_dan_halaman(tmp_path):
    (tmp_path / "paper.json").write_text(json.dumps({"coins": {"BTCUSDT": new_state(400.0, 0)}, "peak": 400.0, "halt": False}))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), None)
    port = srv.server_address[1]
    srv.RequestHandlerClass = handler(tmp_path, "paper")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    get = lambda p: urllib.request.urlopen(f"http://127.0.0.1:{port}{p}", timeout=5).read()
    d = json.loads(get("/api"))
    assert d["strategies"][0]["equity"] == 400 and len(d["strategies"]) == 1 and b"Dashboard bot" in get("/")
    with pytest.raises(urllib.error.HTTPError):
        get("/bot.py")
    srv.shutdown()
