"""Optional offline recovery on a computer. Works without Telegram credentials."""
from pathlib import Path
import hashlib,json,sys
def recover(manifest,folder,out):
    with open(manifest,encoding="utf-8") as f: movies=json.load(f)["movies"]
    out=Path(out)
    out.mkdir(parents=True,exist_ok=True)
    for movie in movies:
        def safe(name):
            if not name or "/" in name or "\\" in name or ":" in name or name in (".",".."): raise ValueError("Bad filename")
            return name
        dst=out/safe(movie["name"])
        inputs=[Path(folder)/safe(x["filename"]) for x in movie["documents"]]
        if not inputs or not all(x.is_file() and not x.is_symlink() for x in inputs):
            print("Missing documents for",dst.name); continue
        if dst.exists():
            print("Already exists",dst.name); continue
        with dst.open("xb") as output:
            try:
                for source,meta in zip(inputs,movie["documents"]):
                    h=hashlib.sha256()
                    with source.open("rb") as f:
                        while buf:=f.read(512*1024):
                            h.update(buf);output.write(buf)
                    if h.hexdigest()!=meta["sha256"]: raise ValueError("File verification failed")
                if output.tell()!=movie["size"]: raise ValueError("Wrong size")
            except BaseException:
                output.close()
                dst.unlink()
                raise
        print("Verified",dst.name)
if __name__=="__main__":
    if len(sys.argv)!=4: raise SystemExit("python recover.py NordCloud-index.json parts output")
    recover(*sys.argv[1:])
