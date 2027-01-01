"""Read-only public catalog and synthetic own-account demonstration."""
import json, os, re, unicodedata
from pathlib import Path
from collections import Counter, defaultdict
from urllib.parse import urlsplit
import httpx

ROOT=Path(__file__).resolve().parent
MAX_RECORDS=100_000
PAGE=10
class SafeError(Exception): pass

def clean(x, n=220):
    if not isinstance(x,str): return ""
    return "".join(c for c in unicodedata.normalize("NFKC",x) if unicodedata.category(c)[0]!="C")[:n].strip()

def words(x): return set(re.findall(r"[\w]+",clean(x,500).casefold()))
def query_text(x):
    x=clean(x,250)
    if not x: raise SafeError("Enter a search term.")
    return x
def bounded(n, lo, hi):
    if type(n) is not int or not lo<=n<=hi: raise SafeError(f"Choose a number from {lo} to {hi}.")
    return n
def normalize_isbn(x):
    x=re.sub(r"[- ]","",str(x)).upper()
    if re.fullmatch(r"[0-9]{13}",x) and sum(int(c)*(1 if i%2==0 else 3) for i,c in enumerate(x))%10==0: return x
    if re.fullmatch(r"[0-9]{9}[0-9X]",x) and sum((10-i)*(10 if c=="X" else int(c)) for i,c in enumerate(x))%11==0: return x
    return None

def record_view(r, mock=False):
    out={k:r[k] for k in ("id","title","author","subjects","series","volume")}
    if r.get("isbn"): out["isbn"]=r["isbn"]
    if not mock and r.get("cover_approved"):
        from covers import cover_urls
        out.update(cover_urls(r))
    return out

def load_catalog(path, mock):
    p=Path(path)
    if p.stat().st_size>50_000_000: raise SafeError("Catalog snapshot is too large.")
    data=json.loads(p.read_text())
    if not isinstance(data,list) or len(data)>MAX_RECORDS: raise SafeError("Invalid catalog snapshot.")
    records={}
    for r in data:
        if not isinstance(r,dict) or type(r.get("id")) is not int or not 1<=r["id"]<=2**31-1 or r["id"] in records: raise SafeError("Invalid catalog identifier.")
        if not mock and r.get("public") is not True: continue
        if not clean(r.get("title")): continue
        v=r.get("volume")
        records[r["id"]]={"id":r["id"],"title":clean(r["title"]),"author":clean(r.get("author")),"subjects":[clean(s,100) for s in r.get("subjects",[])[:20] if isinstance(s,str)] if isinstance(r.get("subjects"),list) else [],"series":clean(r.get("series")),"volume":v if type(v) is int and 0<v<10000 else None,"isbn":normalize_isbn(r.get("isbn","")),"olid":r.get("olid") if isinstance(r.get("olid"),str) and re.fullmatch(r"OL[0-9]+M",r["olid"]) else None,"cover_approved":r.get("cover_approved") is True}
        if mock: records[r["id"]]["demo_cover"]=clean(r.get("demo_cover"))
    return records

def guarded_path(method,path):
    if method!="GET" or not re.fullmatch(r"/api/v1/public/(?:libraries|biblios/[1-9][0-9]*(?:/items)?)",path):
        raise SafeError("This operation is not permitted.")
    return path

class PublicKoha:
    """Only public API, no credentials, no redirects, no arbitrary URL."""
    def __init__(self, base, client=None):
        u=urlsplit(base)
        if u.scheme!="https" or not u.hostname or u.username or u.password or u.path not in ("","/") or u.query or u.fragment: raise SafeError("Configure the HTTPS Koha public origin.")
        self.base=base.rstrip("/")
        self.client=client or httpx.Client(timeout=10,follow_redirects=False,trust_env=False)
    def request(self,path, page=None, xml=False):
        path=guarded_path("GET",path)
        params={} if page is None else {"_page":bounded(page,1,10),"_per_page":100}
        try:
            with self.client.stream("GET",self.base+path,params=params,headers={"Accept":"application/marcxml+xml" if xml else "application/json"}) as response:
                if response.status_code in (401,403,404): raise SafeError("This record is not available through the public catalog.")
                if response.status_code!=200: raise SafeError("The library service is unavailable.")
                buf=bytearray()
                for chunk in response.iter_bytes():
                    buf.extend(chunk)
                    if len(buf)>2_000_000: raise SafeError("Library response exceeds the safe size limit.")
                if xml:
                    if response.headers.get('content-type','').split(';')[0] not in ('application/marcxml+xml','application/xml','text/xml') or not buf.strip().startswith(b'<'): raise SafeError('The public catalog did not return a MARC record.')
                    return True
                return json.loads(buf)
        except SafeError: raise
        except (httpx.HTTPError,ValueError,UnicodeError): raise SafeError("The library service is unavailable.") from None
    def visible(self,rid):
        try: return self.request(f"/api/v1/public/biblios/{rid}",xml=True)
        except SafeError: return False
    def rows(self,path):
        rows=[]
        for p in range(1,11):
            data=self.request(path,p)
            if not isinstance(data,list) or any(not isinstance(x,dict) for x in data): raise SafeError("Unexpected public catalog response.")
            rows.extend(data)
            if len(data)<100: return rows,False
        return rows,True
    def availability(self,rid):
        if not self.visible(rid): raise SafeError("This record is not available through the public catalog.")
        branches,trunc=self.rows("/api/v1/public/libraries")
        items,item_trunc=self.rows(f"/api/v1/public/biblios/{rid}/items")
        names={b.get("library_id"):clean(b.get("name")) for b in branches if b.get("public") is not False and isinstance(b.get("library_id"),str)}
        counters=defaultdict(Counter)
        for item in items:
            branch=names.get(item.get("holding_library_id"))
            if not branch: continue
            required=("checked_out_date","lost_status","damaged_status","withdrawn","effective_not_for_loan_status","restricted_status")
            # Public response may omit transfer/hold/other circulation status. Avoid declaring a copy available.
            if item.get("checked_out_date"): status="Checked out"
            elif any(type(item.get(k)) is int and item[k]!=0 for k in required[1:]): status="Not available"
            elif any(k not in item for k in required): status="Status unknown"
            else: status="No checkout shown; verify with library"
            counters[branch][status]+=1
        return {"branches":[{"branch":b,"counts":dict(c)} for b,c in sorted(counters.items())],"partial":trunc or item_trunc,"note":"Public fields may omit holds/transfers; this is not a guarantee of shelf availability."}

class MockKoha:
    def visible(self,rid): return True
    def availability(self,rid):
        return {"branches":[{"branch":"Maple Main Library","counts":{"Available":1,"Checked out":1 if rid%2 else 0}},{"branch":"Pine Rural Branch","counts":{"Available":rid%2,"Checked out":1-rid%2}}],"partial":False,"note":"Synthetic demonstration only."}

class PatronService:
    def __init__(self, records, backend, mock=False, demo_identity=None):
        self.records=records; self.backend=backend; self.mock=mock; self.demo_identity=demo_identity
    def get(self,rid):
        bounded(rid,1,2**31-1)
        if rid not in self.records or not self.backend.visible(rid): raise SafeError("Record was not found in the public catalog.")
        return self.records[rid]
    def results(self,rows,page,with_availability=False):
        page=bounded(page,1,100)
        start=(page-1)*PAGE
        # Live validation before display; no public endpoint probing for non-indexed IDs.
        hits=[]
        for row in rows[start:start+PAGE]:
            if self.backend.visible(row["id"]):
                result=record_view(row,self.mock)
                if with_availability:
                    try: result["availability"]=self.backend.availability(row["id"])
                    except SafeError: result["availability"]={"note":"Availability could not be verified."}
                hits.append(result)
        return {"records":hits,"next_page":page+1 if page<100 and len(rows)>start+PAGE else None,"scope":"Indexed public catalog; may not include every edition or externally published title.","mode":"synthetic demo" if self.mock else "public catalog snapshot"}
    def search(self,query,field="keyword",page=1):
        query=query_text(query)
        if field not in ("keyword","title","author","isbn"): raise SafeError("Choose keyword, title, author, or ISBN.")
        q=words(query); rows=[]
        for r in self.records.values():
            if field=="isbn": match=normalize_isbn(query) is not None and r["isbn"]==normalize_isbn(query)
            else:
                hay=r[field] if field!="keyword" else " ".join([r["title"],r["author"],r["series"],*r["subjects"]])
                match=q and q.issubset(words(hay))
            if match: rows.append(r)
        return self.results(sorted(rows,key=lambda r:(r["title"].casefold(),r["id"])),page)
    def series(self,series_name,page=1):
        q=words(query_text(series_name))
        rows=[r for r in self.records.values() if q and q.issubset(words(r["series"]))]
        rows.sort(key=lambda r:(r["series"].casefold(),r["volume"] is None,r["volume"] or 0,r["title"].casefold()))
        result=self.results(rows,page,True)
        result["order_note"]="Volume order only when explicitly present in catalog metadata. Unknown volumes are alphabetized, not a reading order. Library holdings may be incomplete."
        return result
    def account(self):
        if not self.mock or self.demo_identity!="demo-reader": raise SafeError("Personal account access is disabled until the library verifies individual authentication.")
        return {"mode":"synthetic demo account only","current_checkouts":[{"title":"The Lighthouse Compass","due":"2027-01-15","overdue":False}],"holds":[{"title":"The Last Lantern","pickup_branch":"Pine Rural Branch","status":"Waiting"}],"balance":"$0.00"}

async def series_with_authority(service,authority,series_name,author=None,page=1):
    page=bounded(page,1,10)
    q=query_text(series_name)
    by=clean(author,200) if author else None
    result=await authority.lookup(q,by,limit=100)
    if result["status"]!="found":
        local=service.series(q,page)
        local["authority_status"]=result["status"]
        local["authority_message"]=result["message"]
        return local
    members=result["members"]
    # Only exact normalized title and author or checksum-valid source/catalog ISBN.
    # Records lacking author are not claimed to be matches solely by title.
    def key(x): return re.sub(r"[^\w]+"," ",(x or "").casefold()).strip()
    out=[]
    for m in members[(page-1)*PAGE:page*PAGE]:
        title=clean(m.get("title")); author=clean(m.get("author"))
        isbn=normalize_isbn(m.get("isbn"))
        candidates=[r for r in service.records.values() if (isbn and r["isbn"]==isbn) or (key(r["title"])==key(title) and key(author) and key(r["author"])==key(author))]
        matches=[r for r in candidates[:4] if service.backend.visible(r["id"])]
        records=[]
        for r in matches[:3]:
            view=record_view(r,service.mock)
            try: view["availability"]=service.backend.availability(r["id"])
            except SafeError: view["availability"]={"note":"Availability could not be verified."}
            records.append(view)
        out.append({"title":title,"author":author or None,"source_volume":m.get("ordinal"),"source_url":m.get("source_url"),"catalog_status":"Matched catalog edition(s)" if records else "Not matched in the indexed public catalog; ask the library to verify","catalog_records":records,"edition_results_truncated":len(candidates)>3})
    return {"series_title":result["series_title"],"source":result["source"],"source_url":result["source_url"],"coverage":result["coverage"],"authority_truncated":result["truncated"],"members":out,"next_page":page+1 if page<10 and len(members)>page*PAGE else None,"note":result["message"],"order_note":"External volume only if source provided it. Bibliography may be incomplete; catalog matches are not proof of every holding."}
