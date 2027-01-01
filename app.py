"""Run with python3 app.py under HomeDroid. See START-HERE.md."""
import collections
import hmac
import ipaddress
import json
import os
from pathlib import Path
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
import bridge
from bridge import Problem
from transfers import Transfers

HERE=Path(__file__).resolve().parent
PASSWORD=os.getenv("APP_PASSWORD","")
BIND=os.getenv("BIND","127.0.0.1").strip()
PORT=int(os.getenv("PORT","8790"))
DATA=os.getenv("DATA_DIR") or str(Path.home()/".nordcloud")
lock=threading.RLock()
sessions={}
failures=collections.deque(maxlen=40)
cache=collections.OrderedDict()
mutex=threading.BoundedSemaphore(5)
queue=None

def login(password):
    if len(PASSWORD)<12 or PASSWORD in (bridge.KEY, bridge.JKEY, os.getenv("TG_BOT_TOKEN"), os.getenv("TG_API_HASH")):
        raise Problem("Set a separate APP_PASSWORD of 12 or more characters in HomeDroid, then restart.")
    with lock:
        now = time.monotonic()
        while failures and failures[0] < now-60:
            failures.popleft()
        if len(failures)>=8:
            raise Problem("Too many attempts. Wait a minute and try again.")
        if not hmac.compare_digest(password.encode(),PASSWORD.encode()):
            failures.append(now)
            raise Problem("Incorrect app password.")
        token=secrets.token_urlsafe(32)
        if len(sessions)>=12:
            sessions.pop(next(iter(sessions)))
        sessions[token]=now+12*3600
    return {"session":token}

def dispatch(path,data,token):
    if path=="/api/logout":
        with lock:
            sessions.pop(token,None)
        return {}
    if path=="/api/index":
        return queue.export()
    if path=="/api/status":
        return queue.snapshot()
    if path=="/api/folders":
        return {"folders":bridge.folders(), "reserve":bridge.RESERVE,
                "jfport":urlsplit(bridge.JF).port,"jfbase":urlsplit(bridge.JF).path}
    if path=="/api/browse":
        page=bridge.browse(str(data.get("query","")),int(data.get("offset",0)))
        with lock:
            for item in page["items"]:
                cache[item["key"]]=item
                cache.move_to_end(item["key"])
            while len(cache)>8000:
                cache.popitem(last=False)
        return page
    if path=="/api/add":
        with lock:
            item=cache.get(str(data.get("key","")))
        if not item:
            raise Problem("Reload the list and choose the file again.")
        return {"id":queue.submit(item,str(data.get("folder","")),str(data.get("title","")))}
    if path in ("/api/cancel","/api/retry"):
        queue.control(str(data.get("id","")),path[5:])
        return {}
    if path=="/api/scan":
        bridge.rescan()
        return {}
    raise Problem("Unknown action.")

class Handler(BaseHTTPRequestHandler):
    server_version="NordCloud"
    sys_version=""
    def setup(self):
        super().setup()
        self.connection.settimeout(20)
    def log_message(self,*_):
        pass
    def send(self,status,data,mime="application/json"):
        if not isinstance(data,bytes):
            data=json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type",mime+"; charset=utf-8")
        self.send_header("Content-Length",str(len(data)))
        self.send_header("Cache-Control","no-store")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("X-Frame-Options","DENY")
        self.send_header("Content-Security-Policy","default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        if self.command!="HEAD":
            self.wfile.write(data)
    def do_GET(self):
        if self.path.startswith("/play/"):
            return queue.serve(self)
        allowed={"/":("index.html","text/html"),"/app.js":("app.js","text/javascript"),
                 "/app.css":("app.css","text/css"),"/logo.svg":("logo.svg","image/svg+xml")}
        if self.path=="/health":
            return self.send(200,{"ok":True})
        if self.path not in allowed:
            return self.send(404,{})
        file,mime=allowed[self.path]
        return self.send(200,(HERE/file).read_bytes(),mime)
    do_HEAD=do_GET
    def do_POST(self):
        origin=self.headers.get("Origin")
        host=self.headers.get("Host","")
        if ((origin and origin not in ("http://"+host,"https://"+host)) or
            self.headers.get("X-Nord")!="1" or self.headers.get_content_type()!="application/json" or
            self.headers.get("Transfer-Encoding")):
            return self.send(403,{"error":"Use the private Nord Cloud address directly."})
        try:
            size=int(self.headers.get("Content-Length","0"))
            if not 0<size<=4096:
                return self.send(400,{"error":"Invalid request size."})
            data=json.loads(self.rfile.read(size))
            if not isinstance(data,dict):
                raise Problem("Invalid request.")
            if self.path=="/api/login":
                return self.send(200,login(str(data.get("password",""))))
            token=self.headers.get("X-Nord-Session","")
            with lock:
                ok=sessions.get(token,0)>time.monotonic()
            if not ok:
                return self.send(401,{"error":"Sign in to continue."})
            if not mutex.acquire(False):
                return self.send(429,{"error":"Busy. Try again shortly."})
            try:
                result=dispatch(self.path,data,token)
            finally:
                mutex.release()
            return self.send(200,result)
        except Problem as exc:
            return self.send(400,{"error":str(exc)})
        except OSError:
            return self.send(503,{"error":"Storage or connection problem. Check HomeDroid and retry."})
        except Exception:
            return self.send(400,{"error":"The request failed. Check the service settings and retry."})

class LocalServer(ThreadingHTTPServer):
    def handle_error(self,*_):
        pass

def start():
    global queue
    address=ipaddress.IPv4Address(BIND)
    if BIND!="127.0.0.1":
        raise SystemExit("Use 127.0.0.1 for Jellyfin playback.")
    os.umask(0o077)
    queue=Transfers(DATA,PORT)
    with LocalServer((BIND,PORT),Handler) as server:
        thread=threading.Thread(target=queue.run,daemon=True)
        thread.start()
        print(f"Nord Cloud listening on port {PORT}. Keep access private.",flush=True)
        server.serve_forever()

if __name__=="__main__":
    start()
