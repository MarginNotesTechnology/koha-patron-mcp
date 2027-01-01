"""Cover URLs and local-only image retrieval. No external query or image uploads."""
import base64, binascii, hashlib, io, json, math, os, re
from pathlib import Path
from PIL import Image, UnidentifiedImageError
from patron import SafeError, words, query_text, bounded

MAX_IMAGE_BYTES=2_000_000
MAX_PIXELS=4_000_000
MAX_INDEX=1000
MODEL_ID="ViT-B-32/laion2b_s34b_b79k"
MODEL_SHA256="ac4f8c4b88af6d963118cbf40ad93176d092abbedfcb752601ae1866352656e6"
COLORS=("white","red","blue","yellow","green","black","gray","orange")
Image.MAX_IMAGE_PIXELS=MAX_PIXELS

def cover_urls(r):
    if r.get("olid") and re.fullmatch(r"OL[0-9]+M",r["olid"]):
        key,value="olid",r["olid"]; link=f"https://openlibrary.org/books/{value}"
    elif r.get("isbn"):
        from patron import normalize_isbn
        value=normalize_isbn(r["isbn"])
        if not value: return {}
        key="isbn"; link=f"https://openlibrary.org/isbn/{value}"
    else: return {}
    return {"cover_thumbnail_url":f"https://covers.openlibrary.org/b/{key}/{value}-S.jpg?default=false","cover_source":link,"cover_note":"Open Library; external cover may be unavailable or differ from this edition."}

def safe_image(data):
    if not isinstance(data,bytes) or not 0<len(data)<=MAX_IMAGE_BYTES: raise SafeError("Image must be at most 2 MB.")
    try:
        with Image.open(io.BytesIO(data)) as im:
            if im.format not in {"JPEG","PNG","WEBP"} or not 16<=im.width<=4000 or not 16<=im.height<=4000 or im.width*im.height>MAX_PIXELS or getattr(im,"n_frames",1)!=1: raise SafeError("Use a single JPEG, PNG or WebP image within the size limits.")
            im.verify()
        with Image.open(io.BytesIO(data)) as im:
            return im.convert("RGB")
    except SafeError: raise
    except (OSError,ValueError,Image.DecompressionBombError,UnidentifiedImageError): raise SafeError("Invalid or unsafe image.") from None

def decode_image(data):
    if not isinstance(data,str) or len(data)>((MAX_IMAGE_BYTES+2)//3)*4: raise SafeError("Image must be at most 2 MB.")
    try: return safe_image(base64.b64decode(data,validate=True))
    except (binascii.Error,ValueError): raise SafeError("Upload a valid base64 image, not a URL or file path.") from None

def norm(v):
    if not isinstance(v,list) or not 0<len(v)<=2048 or any(type(x) not in (float,int) or not math.isfinite(x) for x in v): raise SafeError("Invalid embedding in visual index.")
    length=math.sqrt(sum(x*x for x in v))
    if length<=0: raise SafeError("Invalid zero-length embedding.")
    return [x/length for x in v]

class DemoEncoder:
    """Toy color/word vectors. Not AI, no recognition claims."""
    model="demo-color-word-v1"
    tokens=COLORS+("hammer","sickle","Soviet","lighthouse","map","lantern")
    def text(self,text):
        q=words(text)
        return norm([float(k.casefold() in q) for k in self.tokens]+[0.01])
    def image(self,image):
        rgb=((255,255,255),(255,0,0),(0,0,255),(255,255,0),(0,255,0),(0,0,0),(128,128,128),(255,128,0))
        bins=[0.0]*len(rgb)
        for p in image.resize((32,32)).getdata():
            bins[min(range(len(rgb)),key=lambda i:sum((p[j]-rgb[i][j])**2 for j in range(3)))]+=1
        return norm(bins+[0.0]*(len(self.tokens)-len(rgb))+[0.01])

class OpenClipEncoder:
    model=MODEL_ID
    def __init__(self,weights):
        if not weights or not Path(weights).is_file(): raise SafeError("Local OpenCLIP model weights are not configured.")
        if Path(weights).suffix!=".safetensors": raise SafeError("Configure the trusted OpenCLIP safetensors file.")
        try:
            with Path(weights).open("rb") as f:
                if hashlib.file_digest(f,"sha256").hexdigest()!=MODEL_SHA256: raise SafeError("Model checksum does not match the trusted official checkpoint.")
            os.environ["HF_HUB_OFFLINE"]="1"
            import torch,open_clip
            self.torch=torch
            self.model_obj,_,self.preprocess=open_clip.create_model_and_transforms("ViT-B-32",pretrained=str(Path(weights).resolve()),device="cpu")
            self.model_obj.eval()
            self.tokenize=open_clip.get_tokenizer("ViT-B-32")
        except SafeError: raise
        except Exception: raise SafeError("OpenCLIP could not start; verify local dependencies and trusted model weights.") from None
    def text(self,text):
        with self.torch.inference_mode(): return norm(self.model_obj.encode_text(self.tokenize([text])).squeeze(0).tolist())
    def image(self,image):
        with self.torch.inference_mode(): return norm(self.model_obj.encode_image(self.preprocess(image).unsqueeze(0)).squeeze(0).tolist())

class VisualIndex:
    def __init__(self,encoder,entries,mode):
        self.encoder=encoder; self.entries=entries; self.mode=mode
    @classmethod
    def demo(cls,records):
        e=DemoEncoder()
        return cls(e,{rid:e.text(r.get("demo_cover","")) for rid,r in records.items()},"synthetic color/word demonstration, not AI")
    @classmethod
    def load(cls,encoder,path):
        p=Path(path)
        if p.stat().st_size>100_000_000: raise SafeError("Visual index is too large.")
        data=json.loads(p.read_text())
        if data.get("model")!=encoder.model or not isinstance(data.get("entries"),list) or len(data["entries"])>MAX_INDEX: raise SafeError("Visual index model does not match.")
        entries={}
        for r in data["entries"]:
            if type(r.get("id")) is not int or r["id"] in entries: raise SafeError("Invalid visual index.")
            v=norm(r["vector"])
            if len(v)!=512: raise SafeError("Unexpected OpenCLIP embedding dimension.")
            entries[r["id"]]=v
        return cls(encoder,entries,"Local OpenCLIP similarity; not a confirmed title match")
    def rank(self,vector,service,limit):
        limit=bounded(limit,1,10)
        scores=[]
        for rid,v in self.entries.items():
            if len(v)!=len(vector): raise SafeError("Visual index dimensions do not match.")
            if rid in service.records: scores.append((sum(a*b for a,b in zip(v,vector)),rid))
        from patron import record_view
        ranked=[]
        for score,rid in sorted(scores,reverse=True)[:limit]:
            if score<=0.05 or not service.backend.visible(rid): continue
            ranked.append({**record_view(service.records[rid],service.mock),"similarity":round(score,3)})
        return {"records":ranked,"mode":self.mode,"note":"Suggestions from indexed covers only; compare edition and cover before relying on a result."}
    def text(self,text,service,limit):
        return self.rank(self.encoder.text(query_text(text)),service,limit)
    def image(self,data,service,limit):
        return self.rank(self.encoder.image(decode_image(data)),service,limit)

def build_index(manifest, image_dir, records, encoder, out_path):
    """Offline admin job; only approved local images; never crawls the Covers API."""
    rows=json.loads(Path(manifest).read_text())
    if not isinstance(rows,list) or len(rows)>MAX_INDEX: raise SafeError("Select at most 1,000 approved covers per index.")
    base=Path(image_dir).resolve()
    entries=[]; seen=set()
    for r in rows:
        rid=r.get("id"); name=r.get("file")
        if type(rid) is not int or rid not in records or rid in seen or records[rid].get("cover_approved") is not True or r.get("authorized") is not True: raise SafeError("Cover manifest must use approved public catalog IDs.")
        if not isinstance(name,str) or not re.fullmatch(r"[A-Za-z0-9_.-]+\.(jpg|jpeg|png|webp)",name,re.I): raise SafeError("Use a simple local image filename.")
        p=(base/name).resolve()
        if p.parent!=base or p.stat().st_size>MAX_IMAGE_BYTES: raise SafeError("Unsafe local cover file.")
        source=r.get("source")
        if not isinstance(source,str) or not source.strip() or len(source)>500: raise SafeError("Record the source and use authorization for each cover.")
        vec=encoder.image(safe_image(p.read_bytes()))
        if len(vec)!=512: raise SafeError("Unexpected model embedding dimension.")
        entries.append({"id":rid,"vector":vec,"source":source}); seen.add(rid)
    Path(out_path).write_text(json.dumps({"model":encoder.model,"entries":entries}))
    return len(entries)

class CoverThumbs:
    """Small, on-demand Open Library display images. Not an index downloader."""
    def __init__(self,client=None,clock=None):
        import httpx,time
        from threading import Lock
        from collections import OrderedDict,deque
        self.client=client or httpx.Client(timeout=8,follow_redirects=False,trust_env=False,headers={"User-Agent":"MarginNotesKohaPatron/0.1"})
        self.clock=clock or time.monotonic
        self.recent=deque()
        self.cache=OrderedDict()
        self.lock=Lock()
    def get(self,record):
        import httpx
        if record.get("cover_approved") is not True: raise SafeError("This edition has no approved cover image.")
        links=cover_urls(record); url=links.get("cover_thumbnail_url")
        if not url: raise SafeError("No verified edition identifier is available.")
        with self.lock:
            now=self.clock()
            if url in self.cache:
                t,data=self.cache[url]
                if now-t<300: return data
                del self.cache[url]
            while self.recent and self.recent[0]<=now-300: self.recent.popleft()
            if len(self.recent)>=20 or self.recent and now-self.recent[-1]<2: raise SafeError("Cover image service is busy; wait before requesting another cover.")
            self.recent.append(now)
            try:
                with self.client.stream("GET",url,headers={"Accept":"image/jpeg,image/png,image/webp"}) as response:
                    if response.status_code in (403,429): raise SafeError("Open Library is rate limiting cover requests; try again later.")
                    if response.status_code!=200: raise SafeError("The cover image is unavailable.")
                    data=bytearray()
                    for chunk in response.iter_bytes():
                        data.extend(chunk)
                        if len(data)>MAX_IMAGE_BYTES: raise SafeError("Cover image is too large.")
                pic=safe_image(bytes(data))
                pic.thumbnail((400,400))
                output=io.BytesIO(); pic.save(output,"JPEG",quality=85)
                jpg=output.getvalue()
                self.cache[url]=(now,jpg)
                while len(self.cache)>32: self.cache.popitem(last=False)
                return jpg
            except SafeError: raise
            except (httpx.HTTPError,OSError,ValueError): raise SafeError("The cover image is unavailable.") from None
