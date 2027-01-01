"""Relay video bytes in bounded buffers. No local media spool."""
import asyncio, hashlib, json, logging, mimetypes, os, re, secrets, threading
from pathlib import Path
import bridge
from bridge import Problem

BLOCK=512*1024
PART=1024**3
def span(header,total):
    if not header: return (0,total-1)
    match=re.fullmatch(r"bytes=(\d*)-(\d*)",header.strip())
    if not match or not any(match.groups()): raise ValueError
    a,b=match.groups()
    start=int(a) if a else max(0,total-int(b))
    end=min(total-1,int(b)) if a and b else total-1
    if start>end: raise ValueError
    return start,end

def windows(parts,start,end):
    for part in parts:
        n=part["size"]
        if start<n:
            yield part,max(0,start),min(n-1,end)
        start-=n
        end-=n
        if end<0: return

async def relay(source, length, put, progress):
    """Read only after Telegram accepts the previous block."""
    digest=hashlib.sha256()
    sent=0
    while sent<length:
        need=min(BLOCK,length-sent)
        buf=await asyncio.to_thread(source.read,need)
        if len(buf)!=need: raise Problem("TorBox stopped early. Retry the last part.")
        digest.update(buf)
        await put(sent//BLOCK,buf)
        sent+=len(buf)
        progress(sent)
    return digest.hexdigest()

def write_json(path,data):
    tmp=path.with_suffix(".tmp")
    with tmp.open("w",encoding="utf-8") as f:
        json.dump(data,f)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)

class Telegram:
    def __init__(self,root):
        self.root=root
        self.status="Connecting to Telegram…"
        self.peer=None
        self.ready=False
        self.listening=False
        self.code="NordPair-"+secrets.token_hex(12)
    async def connect(self):
        from telethon import TelegramClient,events,types
        logging.getLogger("telethon").setLevel(logging.CRITICAL)
        token=os.environ.get("TG_BOT_TOKEN","").strip()
        if not (token and os.getenv("TG_API_ID","").isdigit() and os.getenv("TG_API_HASH")):
            self.status="Check TG_API_ID, TG_API_HASH and TG_BOT_TOKEN in HomeDroid."
            return
        self.client=TelegramClient(str(self.root/"bot"),int(os.environ["TG_API_ID"]),
                                   os.environ["TG_API_HASH"].strip(),flood_sleep_threshold=30)
        await self.client.start(bot_token=token)
        me=await self.client.get_me()
        if not me.bot or str(me.id)!=token.split(":")[0]:
            self.status="Bot identity changed. Check your saved configuration."
            return
        record=self.root/"channel.json"
        async def bind(channel):
            if not isinstance(channel,types.Channel) or not channel.broadcast or channel.username or not channel.access_hash:
                self.status="Choose a private broadcast channel and post the pairing code again."
                return
            if not channel.admin_rights or not channel.admin_rights.post_messages:
                self.status="Give your bot Post Messages permission, then restart."
                return
            write_json(record,dict(id=channel.id,access=channel.access_hash,bot=me.id))
            self.peer=types.InputPeerChannel(channel.id,channel.access_hash)
            self.status="Connected to "+channel.title
            self.ready=True
        if record.exists():
            info=json.loads(record.read_text())
            if info["bot"]!=me.id: raise Problem("Channel belongs to a different bot.")
            await bind(await self.client.get_entity(types.InputPeerChannel(info["id"],info["access"])))
        else:
            self.status="Add @"+me.username+" as admin with Post Messages only in the private TeleDrive channel. Post this text in that channel to pair:"
            @self.client.on(events.NewMessage)
            async def pair(event):
                if not self.peer and event.is_channel and not event.is_group and event.raw_text.strip()==self.code:
                    try:
                        ch=await event.get_chat()
                        if not self.peer: await bind(ch)
                    except Exception:
                        self.status="Pairing failed. Check channel permissions and post the code again."
            self.listening=True
    async def message(self,p):
        msg=await self.client.get_messages(self.peer,ids=p["id"])
        if not msg or not msg.document or msg.document.size!=p["size"] or msg.document.id!=p["doc"]:
            raise Problem("A Telegram document is unavailable or changed. Check the channel.")
        return msg
    async def upload(self,source,n,name,progress):
        from telethon import functions,types
        ident=secrets.randbits(63)
        count=(n+BLOCK-1)//BLOCK
        big=n>10*1024*1024
        md=None if big else hashlib.md5(usedforsecurity=False) # Telegram's small-file transport field
        async def put(index,data):
            if big:
                req=functions.upload.SaveBigFilePartRequest(ident,index,count,data)
            else:
                md.update(data)
                req=functions.upload.SaveFilePartRequest(ident,index,data)
            if not await self.client(req): raise Problem("Telegram declined a block. Retry.")
        digest=await relay(source,n,put,progress)
        f=types.InputFileBig(ident,count,name) if big else types.InputFile(ident,count,name,md.hexdigest())
        progress(n)
        msg=await self.client.send_file(self.peer,f,force_document=True,silent=True,
                mime_type="application/octet-stream",attributes=[types.DocumentAttributeFilename(name)])
        if not msg.document or msg.document.size!=n: raise Problem("Unexpected Telegram document size.")
        return dict(id=msg.id,doc=msg.document.id,size=n,sha256=digest,name=name)
    async def chunks(self,p,first,last):
        m=await self.message(p)
        base=first//BLOCK*BLOCK
        remain=last-first+1
        skip=first-base
        it=self.client.iter_download(m.media,offset=base,request_size=BLOCK,chunk_size=BLOCK,
                                     limit=last//BLOCK-first//BLOCK+1,file_size=p["size"])
        try:
            async for chunk in it:
                out=bytes(chunk[skip:skip+remain])
                skip=0
                if out: yield out
                remain-=len(out)
                if not remain: break
        finally:
            await it.close()
        if remain: raise Problem("Incomplete Telegram stream.")

class Transfers:
    def __init__(self,folder,port):
        self.port=port
        self.root=Path(folder)
        self.root.mkdir(parents=True,exist_ok=True,mode=0o700)
        self.path=self.root/"movies.json"
        self.jobs=json.loads(self.path.read_text()) if self.path.exists() else []
        self.lock=threading.RLock()
        self.tg=Telegram(self.root)
        self.readers=threading.BoundedSemaphore(5)
        for j in self.jobs:
            if j["state"] in ("working","queued","stopping","scanning"):
                j.update(state="error",note="Server restarted. Retry to continue from uploaded documents.",
                         done=sum(p["size"] for p in j["parts"]))
    def save(self):
        with self.lock: write_json(self.path,self.jobs)
    def snapshot(self):
        with self.lock:
            return dict(jobs=[{k:j[k] for k in ("id","key","name","size","done","state","note")} for j in self.jobs],
                        telegram=self.tg.status,ready=self.tg.ready,
                        pairing=self.tg.code if not self.tg.ready and getattr(self.tg,"listening",False) and not (self.root/"channel.json").exists() else "")
    def export(self):
        with self.lock:
            return {"format":"Nord Cloud 1","movies":[dict(name=j["name"]+j["ext"],size=j["size"],
              documents=[dict(filename=p["name"],bytes=p["size"],sha256=p["sha256"],message=p["id"]) for p in j["parts"]])
              for j in self.jobs if j["state"]=="saved"]}
    def submit(self,item,folder,name):
        if not self.tg.ready: raise Problem("Pair the private channel first.")
        path=bridge.verify_folder(folder)
        stem=bridge.title(name)
        if os.path.lexists(path/(stem+".strm")) or os.path.lexists(path/(stem+item["ext"])):
            raise Problem("A file with this name exists. Choose another title.")
        with self.lock:
            if any(j["key"]==item["key"] or j["name"].casefold()==stem.casefold() for j in self.jobs):
                raise Problem("Already listed. Check Transfers.")
            if sum(j["state"]!="saved" for j in self.jobs)>=10: raise Problem("Finish pending transfers first.")
            j={k:item[k] for k in ("key","kind","file","remote","size","ext")}
            j.update(name=stem,folder=folder,parts=[],state="queued",note="Waiting",done=0,
                     token=secrets.token_hex(32),id=secrets.token_hex(10))
            self.jobs.append(j)
            self.save()
            return j["id"]
    def control(self,ident,action):
        with self.lock:
            j=next((j for j in self.jobs if j["id"]==ident),None)
            if not j: raise Problem("Unknown job.")
            if action=="cancel" and j["state"]=="working":
                j["state"]="stopping"
            elif action=="cancel" and j["state"] in ("queued","error"):
                self.jobs.remove(j)
            elif action=="retry" and j["state"]=="error":
                j.update(state="queued",note="Waiting")
            else: raise Problem("Check transfer status.")
            self.save()
    async def transfer(self,j):
        path=await asyncio.to_thread(bridge.verify_folder,j["folder"])
        off=sum(p["size"] for p in j["parts"])
        total=j["size"]
        if off<total:
            with await asyncio.to_thread(bridge.stream,j,off) as source:
                if bridge.check_response(source,off,total)!=off:
                    raise Problem("TorBox did not support resuming this file. Try another source.")
                await self.forward(j,source,off,total)
        await self.finish(j,path,total)
    async def forward(self,j,source,off,total):
        while off<total:
            n=min(PART,total-off)
            no=len(j["parts"])+1
            count=(total+PART-1)//PART
            filename=j["name"]+j["ext"]+(f".part{no:04d}-of-{count:04d}" if count>1 else "")
            def report(x):
                with self.lock:
                    if j["state"]=="stopping": raise Problem("Cancelled")
                    j.update(done=off+x,note=f"Sending document {no} of {count}")
            report(0)
            p=await self.tg.upload(source,n,filename,report)
            with self.lock:
                j["parts"].append(p)
                off+=n
                self.save()
    async def finish(self,j,path,total):
        for p in j["parts"]: await self.tg.message(p)
        with self.lock:
            if j["state"]=="stopping": raise Problem("Cancelled")
            j.update(state="scanning",note="Writing Jellyfin link")
            self.save()
            dest=path/(j["name"]+".strm")
            contents=f"http://127.0.0.1:{self.port}/play/{j['token']}{j['ext']}\n"
            try:
                with dest.open("x",encoding="ascii") as handle: handle.write(contents)
            except FileExistsError:
                if dest.is_symlink() or dest.stat().st_size>512 or dest.read_text()!=contents:
                    raise Problem("A different Jellyfin link already exists. No files overwritten.")
        try:
            await asyncio.to_thread(bridge.rescan)
            msg="Telegram · Jellyfin scan requested"
        except Exception: msg="Telegram · Tap Scan Jellyfin"
        with self.lock:
            j.update(state="saved",note=msg,done=total)
            self.save()
    async def main(self):
        self.loop=asyncio.get_running_loop()
        try: await self.tg.connect()
        except Exception as exc:
            self.tg.status="Telegram setup failed ("+type(exc).__name__+"). Check settings and restart."
        while True:
            with self.lock:
                job=next((j for j in self.jobs if j["state"]=="queued"),None) if self.tg.ready else None
                if job: job.update(state="working",note="Checking folder")
            if not job:
                await asyncio.sleep(1)
                continue
            try:
                await self.transfer(job)
            except Exception as e:
                with self.lock:
                    if job["state"]=="stopping": self.jobs.remove(job)
                    else:
                        job.update(state="error",done=sum(p["size"] for p in job["parts"]),
                                   note=str(e) if isinstance(e,Problem) else type(e).__name__+" · Check network and retry")
                    self.save()
    def run(self): asyncio.run(self.main())
    async def play(self,parts,first,last,write):
        for p,start,end in windows(parts,first,last):
            async for chunk in self.tg.chunks(p,start,end):
                await asyncio.to_thread(write,chunk)
    def serve(self,h):
        with self.lock:
            job=next((j for j in self.jobs if j["state"] in ("saved","scanning") and
                      h.path=="/play/"+j["token"]+j["ext"]),None)
        if not job: return h.send(404,{})
        if not self.tg.ready: return h.send(503,{})
        total=job["size"]
        header=h.headers.get("Range")
        try: start,end=span(header,total)
        except ValueError:
            h.send_response(416)
            h.send_header("Content-Range",f"bytes */{total}")
            h.send_header("Content-Length","0")
            h.end_headers()
            return
        if not self.readers.acquire(False): return h.send(503,{})
        try:
            h.send_response(206 if header else 200)
            h.send_header("Content-Length",str(end-start+1))
            h.send_header("Content-Type",mimetypes.guess_type("file"+job["ext"])[0] or "application/octet-stream")
            h.send_header("Cache-Control","private, no-store")
            h.send_header("Accept-Ranges","bytes")
            if header: h.send_header("Content-Range",f"bytes {start}-{end}/{total}")
            h.end_headers()
            if h.command!="HEAD":
                future=asyncio.run_coroutine_threadsafe(self.play(job["parts"],start,end,h.wfile.write),self.loop)
                try: future.result()
                except Exception: h.close_connection=True
        finally: self.readers.release()
