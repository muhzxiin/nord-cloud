import asyncio,io,threading,json,tempfile,unittest,http.client
from pathlib import Path
from unittest.mock import patch
import app,bridge,transfers as t,recover

class Source(io.BytesIO):
    def __init__(self,data,start):
        super().__init__(data[start:])
        self.status=206 if start else 200
        self.headers={"Content-Length":str(len(data)-start),"Content-Range":f"bytes {start}-{len(data)-1}/{len(data)}"}
        self.peak=0
    def read(self,n=-1):
        assert 0<n<=t.BLOCK
        self.peak=max(n,self.peak)
        return super().read(n)
class FakeTG:
    ready=True
    status="Online"
    def __init__(self): self.files={}
    async def upload(self,source,n,name,cb):
        buf=bytearray()
        async def write(i,chunk):buf.extend(chunk)
        h=await t.relay(source,n,write,cb)
        ident=len(self.files)+1
        self.files[ident]=bytes(buf)
        return dict(id=ident,doc=ident,size=n,sha256=h,name=name)
    async def message(self,p):assert len(self.files[p["id"]])==p["size"]
    async def chunks(self,p,a,b):yield self.files[p["id"]][a:b+1]

class Test(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        root=self.root=Path(tmp.name)
        self.folder=root/"movies";self.folder.mkdir()
        q=self.q=t.Transfers(root/"state",8790);q.tg=FakeTG()
        self.blob=bytes(range(251))*5600
        self.item=dict(key="torrent-123-0",kind="torrent",file=0,remote=123,size=len(self.blob),ext=".mkv")
        self.requests=[]
        def get(j,start):
            self.requests.append(start)
            return Source(self.blob,start)
        for p in [patch.object(t,'PART',600000),patch.object(bridge,'verify_folder',return_value=self.folder),
                  patch.object(bridge,'stream',side_effect=get),patch.object(bridge,'rescan')]:
            p.start();self.addCleanup(p.stop)
        q.submit(self.item,str(self.folder),"Film (2024)")
        self.j=q.jobs[0]
    async def test_movie(self):
        await self.q.transfer(self.j)
        self.assertEqual(len(self.q.tg.files),3)
        self.assertEqual(self.requests,[0])
        self.assertEqual([p.suffix for p in self.folder.iterdir()],['.strm'])
        self.assertNotIn(self.j["token"],json.dumps(self.q.snapshot()))
        self.assertNotIn(self.j["token"],json.dumps(self.q.export()))
        self.assertTrue((self.folder/'Film (2024).strm').read_text().startswith('http://127.0.0.1:8790/play/'))
        buf=io.BytesIO()
        await self.q.play(self.j['parts'],598000,1200500,buf.write)
        self.assertEqual(buf.getvalue(),self.blob[598000:1200501])
    async def test_recovery(self):
        await self.q.transfer(self.j)
        for p in self.j["parts"]:(self.root/p["name"]).write_bytes(self.q.tg.files[p["id"]])
        index=self.root/"index.json";index.write_text(json.dumps(self.q.export()))
        recover.recover(index,self.root,self.root/"output")
        self.assertEqual((self.root/"output"/"Film (2024).mkv").read_bytes(),self.blob)
    async def test_resume(self):
        self.j.update(state="working")
        with patch.object(bridge,"stream",return_value=Source(self.blob,0)) as f:
            f.return_value.truncate(744444)
            with self.assertRaises(bridge.Problem): await self.q.transfer(self.j)
        self.assertFalse(list(self.folder.iterdir()))
        loaded=t.Transfers(self.root/"state",8790);loaded.tg=self.q.tg
        loaded.control(self.j["id"],"retry")
        await loaded.transfer(loaded.jobs[0])
        self.assertEqual(self.requests,[600000])
        self.assertEqual(b''.join(loaded.tg.files.values()),self.blob)
    async def test_ranges(self):
        for h,expected in [('bytes=5-',(5,49)),('bytes=-9',(41,49)),('bytes=4-150',(4,49)),(None,(0,49))]:
            self.assertEqual(t.span(h,50),expected)
        for h in ('bytes=-0','bytes=50-51','bytes=5-4','bytes=0-1,4-6','bytes=-'):
            with self.assertRaises(ValueError):t.span(h,50)
    async def test_http(self):
        app.queue=self.q;self.q.loop=asyncio.get_running_loop()
        await self.q.transfer(self.j)
        srv=app.LocalServer(('127.0.0.1',0),app.Handler)
        th=threading.Thread(target=srv.serve_forever,daemon=True);th.start()
        def request(method,rg=None,token=None):
            conn=http.client.HTTPConnection(*srv.server_address,timeout=4)
            conn.request(method,'/play/'+(token or self.j['token'])+'.mkv',headers={'Range':rg} if rg else {})
            r=conn.getresponse();result=r.status,r.read(),r.getheader("Content-Range")
            conn.close();return result
        try:
            self.assertEqual((await asyncio.to_thread(request,"HEAD"))[:2],(200,b""))
            self.assertEqual((await asyncio.to_thread(request,"GET"))[1],self.blob)
            self.assertEqual((await asyncio.to_thread(request,"GET","bytes=6000000-"))[0],416)
            self.assertEqual((await asyncio.to_thread(request,"GET",None,"bad"))[0],404)
            self.assertEqual(await asyncio.to_thread(request,"GET","bytes=599998-600005"),(206,self.blob[599998:600006],f"bytes 599998-600005/{len(self.blob)}"))
        finally:
            await asyncio.to_thread(srv.shutdown);srv.server_close()
    async def test_existing(self):
        dst=self.folder/"Film (2024).strm"; dst.write_text("prior")
        with self.assertRaises(bridge.Problem):await self.q.transfer(self.j)
        self.assertEqual(dst.read_text(),"prior")
    async def test_memory(self):
        stream=Source(self.blob,0)
        async def sink(i,data):pass
        await t.relay(stream,len(self.blob),sink,lambda x:None)
        self.assertEqual(stream.peak,524288)
