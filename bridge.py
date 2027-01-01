"""TorBox and Jellyfin clients. Python 3.10+, standard library only."""
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import socket
import tempfile
import urllib.parse as url
import urllib.request as web
from urllib.error import HTTPError

GB = 1_000_000_000
RESERVE = 5 * GB
TYPES = {"torrent": ("torrents", "torrent_id"), "usenet": ("usenet", "usenet_id"),
         "webdl": ("webdl", "web_id")}
VIDEO = {".mkv", ".mp4", ".m4v", ".mov", ".webm", ".avi", ".ts", ".m2ts", ".mpg", ".mpeg"}
TB = "https://api.torbox.app/v1/api/"
JF = "http://127.0.0.1:" + str(int(os.getenv("JELLYFIN_PORT", "8096"))) + "/" + os.getenv("JELLYFIN_BASE", "").strip("/").rstrip("/")
JF = JF.rstrip("/") + "/"
UA = "NordCloud/1.0"
KEY = os.getenv("TORBOX_API_KEY", "").strip()
JKEY = os.getenv("JELLYFIN_API_KEY", "").strip()

class Problem(Exception):
    """Only use fixed safe messages here. No raw API exceptions or URLs."""

class NoRedirect(web.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def fetch(req, timeout=20):
    opener = web.build_opener(web.ProxyHandler({}), NoRedirect())
    return opener.open(req, timeout=timeout)

def api(target, path, params=None, post=False):
    headers = {"Accept":"application/json", "User-Agent": UA}
    if target == "TorBox":
        if not KEY:
            raise Problem("Set TORBOX_API_KEY in the HomeDroid deployment.")
        address = TB + path
        if path.endswith("/requestdl"):
            params = dict(params, token=KEY)
        else:
            headers["Authorization"] = "Bearer " + KEY
    else:
        if not JKEY:
            raise Problem("Set JELLYFIN_API_KEY in the HomeDroid deployment.")
        address = JF + path
        headers["Authorization"] = 'MediaBrowser Client="NordCloud", Device="HomeDroid", DeviceId="nordcloud", Version="1.0", Token="' + JKEY + '"'
    if params:
        address += "?" + url.urlencode(params)
    try:
        req = web.Request(address, headers=headers, data=b"" if post else None)
        with fetch(req) as res:
            if post:
                return True
            raw = res.read(16*1024*1024 + 1)
            if len(raw) > 16*1024*1024:
                raise Problem("Too many files in this result. Try a narrower search.")
            payload = json.loads(raw)
        if target == "Jellyfin":
            return payload
        if payload.get("success") is True:
            return payload.get("data")
        raise Problem("TorBox could not complete this request. Check the file in TorBox.")
    except HTTPError as ex:
        ex.close()
        if ex.code in (401, 403):
            raise Problem(f"{target} denied access. Check its API key and permissions.") from None
        if ex.code == 429:
            raise Problem(f"{target} is busy. Try again in a minute.") from None
        if ex.code == 404 and target == "TorBox" and path.endswith("requestdl"):
            raise Problem("This file is no longer available. Refresh TorBox.") from None
        raise Problem(f"{target} replied with HTTP {ex.code}. Check the service and settings.") from None
    except Problem:
        raise
    except Exception:
        raise Problem(f"Could not reach {target}. Check the connection and try again.") from None

def folders():
    result = []
    for lib in api("Jellyfin", "Library/VirtualFolders") or []:
        lib = {k.lower(): v for k,v in lib.items()}
        if str(lib.get("collectiontype") or "").lower() != "movies":
            continue
        for name in lib.get("locations") or []:
            p = Path(name)
            if not p.is_absolute() or p == Path("/") or ".." in p.parts:
                continue
            name = str(p)
            if any(x["path"] == name for x in result):
                continue
            entry = dict(path=name, label=lib.get("name") or "Movies", free=None, problem="")
            try:
                if not p.is_dir():
                    entry["problem"] = "Folder unavailable to this app. Check HomeDroid storage access."
                else:
                    entry["free"] = shutil.disk_usage(p).free
                    if not os.access(p, os.W_OK):
                        entry["problem"] = "No write access. Check HomeDroid storage permissions."
            except OSError:
                entry["problem"] = "Unable to access this folder from HomeDroid."
            result.append(entry)
    if not result:
        raise Problem("No Movies library found. Add an existing folder as Movies in Jellyfin, then refresh.")
    return result

def verify_folder(name):
    for entry in folders():
        if entry["path"] == name:
            if entry["problem"]:
                raise Problem(entry["problem"])
            try:
                with tempfile.NamedTemporaryFile(prefix=".nord-check-", dir=name) as f:
                    f.write(b"ok")
                    f.flush()
            except OSError:
                raise Problem("Could not write to this folder. Check HomeDroid storage access.") from None
            return Path(name)
    raise Problem("Choose a current Jellyfin Movies folder and try again.")

def rescan():
    return api("Jellyfin", "Library/Refresh", post=True)

def title(text):
    text = re.sub(r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069<>:\"/\\|?*]", " ", text)
    text = " ".join(text.split()).strip(" .")
    text = text.encode("utf-8", "ignore")[:190].decode("utf-8","ignore").strip(" .")
    if not text:
        raise Problem("Enter a movie title.")
    return text

def flat_files(rows):
    result = []
    for d in rows:
        kind = d.get("download_type")
        if kind not in TYPES or d.get("download_present") is False or d.get("download_finished") is False:
            continue
        for f in d.get("files") or []:
            try:
                ident, fid, size = int(d["id"]), int(f["id"]), int(f["size"])
                base = str(f.get("short_name") or f.get("name") or "").replace("\\","/").split("/")[-1]
                suffix = Path(base).suffix.lower()
                if suffix not in VIDEO or size <= 0 or min(ident, fid) < 0:
                    continue
                clean = title(Path(base).stem)
                result.append(dict(kind=kind, remote=ident, file=fid, size=size, title=clean,
                                   ext=suffix, group=str(d.get("name") or "")[:240],
                                   original=base[:350], key=f"{kind}-{ident}-{fid}"))
            except (ValueError, TypeError, KeyError, Problem, AttributeError):
                continue
    return result

def browse(query, offset):
    query = query.strip()
    if len(query)>200 or len(query.split())>10 or not 0<=offset<=1_000_000:
        raise Problem("Use up to ten words and 200 characters.")
    args = dict(offset=offset, limit=20, files="true")
    if query:
        args["query"] = query
    data = api("TorBox", "downloads/" + ("search" if query else "mylist"), args)
    if not isinstance(data, list):
        raise Problem("TorBox returned an unexpected list format.")
    items = flat_files(data)
    return {"items":items, "next":offset+len(data) if len(data)==20 else None}

def link(item):
    group, name = TYPES[item["kind"]]
    return api("TorBox", group+"/requestdl", {name:item["remote"], "file_id":item["file"]})

def validate_url(s):
    u = url.urlsplit(s)
    if u.scheme != "https" or not u.hostname or u.username is not None or u.port not in (443, None):
        raise Problem("TorBox returned an unexpected download address.")
    addresses = socket.getaddrinfo(u.hostname, 443, type=socket.SOCK_STREAM)
    if not addresses or not all(ipaddress.ip_address(x[4][0]).is_global for x in addresses):
        raise Problem("The download server did not resolve to a public address.")

def stream(item, start):
    target = link(item)
    headers = {"User-Agent":UA,"Accept-Encoding":"identity"}
    if start:
        headers["Range"] = f"bytes={start}-"
    for _ in range(5):
        validate_url(target)
        try:
            return fetch(web.Request(target, headers=headers), 45)
        except HTTPError as ex:
            location = ex.headers.get("Location")
            ex.close()
            if ex.code in (301,302,303,307,308) and location:
                target = url.urljoin(target, location)
                continue
            raise Problem(f"Download server replied with HTTP {ex.code}. Check TorBox and retry.") from None
    raise Problem("Too many redirects from the download server.")

def check_response(res, start, size):
    if res.status == 206:
        cr = res.headers.get("Content-Range","")
        if cr != f"bytes {start}-{size-1}/{size}":
            raise Problem("The server sent an unexpected file range. Cancel and request again.")
    elif res.status == 200:
        start = 0
    else:
        raise Problem("Unexpected response from the download server.")
    length = res.headers.get("Content-Length")
    if length is not None and int(length) != size-start:
        raise Problem("The file size changed. Refresh your TorBox list.")
    mime = res.headers.get("Content-Type", "").lower()
    if mime.startswith(("text/","application/json","application/zip")):
        raise Problem("TorBox did not return a video file.")
    return start
