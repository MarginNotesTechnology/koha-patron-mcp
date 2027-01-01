import asyncio,base64,io,json,os,sys,tempfile,unittest
from pathlib import Path
import httpx
from PIL import Image
from mcp import Client,StdioServerParameters
from patron import *
from covers import *
from series_authority import SeriesAuthority
from server import make_server,make_service

def image_bytes(color="white",size=(80,100)):
    b=io.BytesIO()
    Image.new("RGB",size,color).save(b,"PNG")
    return b.getvalue()

def pub_service():
    recs=load_catalog(ROOT/"catalog.json",True)
    return PatronService(recs,MockKoha(),True)

class PatronTests(unittest.TestCase):
    def setUp(self): self.s=pub_service()
    def test_keyword(self): self.assertEqual(self.s.search("Cold War")["records"][0]["author"],"Tom Clancy")
    def test_title(self): self.assertEqual(self.s.search("red october","title")["records"][0]["id"],1)
    def test_author(self): self.assertEqual(len(self.s.search("Tom Clancy","author")["records"]),3)
    def test_no_result(self): self.assertEqual(self.s.search("nothing matching")["records"],[])
    def test_bad_field(self):
        with self.assertRaises(SafeError): self.s.search("a","notes")
    def test_bad_page(self):
        with self.assertRaises(SafeError): self.s.search("a",page=101)
    def test_bad_id(self):
        with self.assertRaises(SafeError): self.s.get(-1)
    def test_nonindexed_id(self):
        with self.assertRaises(SafeError): self.s.get(999999)
    def test_branch_names(self): self.assertIn("Maple Main Library",str(self.s.backend.availability(1)))
    def test_series_sorted(self): self.assertEqual([r["volume"] for r in self.s.series("Harbor Mysteries")["records"]],[1,2,3])
    def test_series_unknown_order(self): self.assertIsNone(self.s.series("Jack Ryan")["records"][0]["volume"])
    def test_authority_match_without_series_tags(self):
        auth=SeriesAuthority(ROOT/"series_demo.json")
        out=asyncio.run(series_with_authority(self.s,auth,"Lantern Bay Mysteries","Avery Reed"))
        self.assertEqual([m["source_volume"] for m in out["members"]],["1","2","3"])
        self.assertTrue(out["members"][0]["catalog_records"][0]["availability"])
        self.assertFalse(out["members"][2]["catalog_records"])
        self.assertIn("Not matched",out["members"][2]["catalog_status"])
    def test_series_fallback(self):
        out=asyncio.run(series_with_authority(self.s,SeriesAuthority(),"Harbor Mysteries"))
        self.assertEqual(len(out["records"]),3)
    def test_account_disabled_default(self):
        with self.assertRaises(SafeError): self.s.account()
    def test_account_only_fixed_demo(self):
        self.s.demo_identity="demo-reader"
        self.assertEqual(self.s.account()["balance"],"$0.00")
        self.s.demo_identity="someone-else"
        with self.assertRaises(SafeError): self.s.account()
    def test_live_account_disabled_even_if_identity_set(self):
        self.s.mock=False; self.s.demo_identity="demo-reader"
        with self.assertRaises(SafeError): self.s.account()
    def test_isbn_checksum(self):
        self.assertEqual(normalize_isbn("978-0-385-47257-9"),"9780385472579")
        self.assertIsNone(normalize_isbn("9780385472570"))
    def test_projection(self):
        r=dict(id=1,title="A title",author="A writer",subjects=[],series="",volume=None,isbn=None,notes="private",email="private",history="private")
        self.assertNotIn("private",json.dumps(record_view(r)))
    def test_live_public_snapshot_gate(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"index.json"
            p.write_text(json.dumps([{"id":1,"title":"Hidden","public":False},{"id":2,"title":"Visible","public":True,"notes":"SECRET"}]))
            records=load_catalog(p,False)
            self.assertEqual(list(records),[2]); self.assertNotIn("SECRET",str(records))

class ApiTests(unittest.TestCase):
    def api(self,handler): return PublicKoha("https://koha.example",httpx.Client(transport=httpx.MockTransport(handler),follow_redirects=False))
    def test_method_path_allowlist(self):
        for method,path in [("POST","/api/v1/public/libraries"),("GET","/api/v1/patrons"),("GET","/api/v1/public/patrons/1"),("GET","/api/v1/public/biblios/1/ratings"),("GET","/api/v1/public/biblios/1/../patrons")]:
            with self.assertRaises(SafeError): guarded_path(method,path)
    def test_origin_auth_rejected(self):
        for base in ("http://example.org","https://user:pass@example.org","https://example.org/api"):
            with self.assertRaises(SafeError): PublicKoha(base)
    def test_unauthorized_and_redirect_fail_closed(self):
        for status in (401,403,404,302):
            api=self.api(lambda req:httpx.Response(status,headers={"Location":"https://bad.invalid"},json={"details":"secret"}))
            self.assertFalse(api.visible(1))
    def test_filtered_status(self):
        def handler(req):
            self.assertEqual(req.method,"GET")
            self.assertNotIn("authorization",req.headers)
            path=req.url.path
            if path.endswith("/1"): return httpx.Response(200,text="<record/>",headers={"content-type":"application/marcxml+xml"})
            if path.endswith("/libraries"): return httpx.Response(200,json=[{"library_id":"M","name":"Main Library","email":"secret"}])
            return httpx.Response(200,json=[{"holding_library_id":"M","checked_out_date":"2027-01-01","internal_notes":"secret","patron_id":7},{"holding_library_id":"M","checked_out_date":None,"lost_status":0,"damaged_status":0,"withdrawn":0,"effective_not_for_loan_status":0,"restricted_status":0}])
        a=self.api(handler).availability(1)
        self.assertEqual(a["branches"][0]["branch"],"Main Library")
        self.assertEqual(a["branches"][0]["counts"]["Checked out"],1)
        self.assertEqual(a["branches"][0]["counts"]["No checkout shown; verify with library"],1)
        self.assertNotIn("secret",str(a)); self.assertNotIn("patron_id",str(a))
    def test_bounded_pagination(self):
        api=self.api(lambda req:httpx.Response(200,json=[{}]*100))
        rows,truncated=api.rows("/api/v1/public/libraries")
        self.assertEqual(len(rows),1000);self.assertTrue(truncated)
    def test_public_visibility_check(self):
        api=self.api(lambda req:httpx.Response(404))
        s=PatronService(load_catalog(ROOT/"catalog.json",True),api)
        self.assertEqual(s.search("Red October")["records"],[])

class CoversTests(unittest.TestCase):
    def setUp(self): self.s=pub_service(); self.visual=VisualIndex.demo(self.s.records)
    def test_open_library_link(self):
        u=cover_urls({"isbn":"9780385472579"})
        self.assertEqual(u["cover_thumbnail_url"],"https://covers.openlibrary.org/b/isbn/9780385472579-S.jpg?default=false")
    def test_untrusted_url_not_used(self):
        self.assertEqual(cover_urls({"isbn":"https://bad.invalid","olid":"OL12M/../../x"}),{})
    def test_olid(self):
        self.assertIn("/olid/OL7440033M-S.jpg",cover_urls({"olid":"OL7440033M"})["cover_thumbnail_url"])
    def test_text_visual_demo(self):
        hits=self.visual.text("white cover red hammer sickle",self.s,2)
        self.assertEqual(hits["records"][0]["id"],1)
        self.assertIn("not AI",hits["mode"])
    def test_image_visual_demo(self):
        hits=self.visual.image(base64.b64encode(image_bytes()).decode(),self.s,3)
        self.assertTrue(hits["records"])
    def test_bad_base64_or_path(self):
        for x in ("/etc/passwd","https://abc.test/image","!bad!"):
            with self.assertRaises(SafeError):decode_image(x)
    def test_bad_size(self):
        with self.assertRaises(SafeError):decode_image("A"*3_000_000)
    def test_bad_dimensions(self):
        with self.assertRaises(SafeError):safe_image(image_bytes(size=(1,100)))
    def test_model_missing(self):
        with self.assertRaises(SafeError):OpenClipEncoder("/does/not/exist")
    def test_thumbnail_cache_rate_limit_and_privacy(self):
        now=[0]; seen=[]
        def handler(req):
            seen.append(str(req.url)); return httpx.Response(200,content=image_bytes())
        t=CoverThumbs(httpx.Client(transport=httpx.MockTransport(handler)),lambda:now[0])
        a={"cover_approved":True,"isbn":"9780385472579"}
        b={"cover_approved":True,"olid":"OL7440033M"}
        self.assertTrue(t.get(a)); self.assertTrue(t.get(a)); self.assertEqual(len(seen),1)
        with self.assertRaises(SafeError): t.get(b)
        now[0]=3; self.assertTrue(t.get(b))
        self.assertEqual(len(seen),2)
        self.assertTrue(all(x.startswith("https://covers.openlibrary.org/") for x in seen))
        with self.assertRaises(SafeError): t.get({"isbn":"9780385472579"})
    def test_thumbnail_rate_limit_20(self):
        now=[0]
        t=CoverThumbs(httpx.Client(transport=httpx.MockTransport(lambda req:httpx.Response(200,content=image_bytes()))),lambda:now[0])
        for i in range(20):
            now[0]+=2; t.get({"cover_approved":True,"olid":f"OL{i+1}M"})
        now[0]+=2
        with self.assertRaises(SafeError): t.get({"cover_approved":True,"olid":"OL999M"})
    def test_vision_index_admin_guard(self):
        class Encoder:
            model=MODEL_ID
            def image(self,img): return [1.0]+[0.0]*511
        with tempfile.TemporaryDirectory() as d:
            base=Path(d); (base/"test.png").write_bytes(image_bytes())
            manifest=base/"manifest.json"; out=base/"index.json"
            records={1:{"cover_approved":True}}
            manifest.write_text(json.dumps([{"id":1,"file":"test.png","source":"Authorized test image","authorized":True}]))
            self.assertEqual(build_index(manifest,base,records,Encoder(),out),1)
            self.assertEqual(len(VisualIndex.load(Encoder(),out).entries),1)
            manifest.write_text(json.dumps([{"id":1,"file":"../bad.png","source":"Test","authorized":True}]))
            with self.assertRaises(SafeError): build_index(manifest,base,records,Encoder(),out)

class SDKTests(unittest.IsolatedAsyncioTestCase):
    async def test_thumbnail_mcp_binary_content(self):
        s=pub_service();s.mock=False
        s.records[1].update(cover_approved=True,isbn="9780385472579")
        thumbs=CoverThumbs(httpx.Client(transport=httpx.MockTransport(lambda req:httpx.Response(200,content=image_bytes()))))
        async with Client(make_server(s,None,thumbs)) as c:
            result=await c.call_tool("cover_thumbnail",{"record_id":1})
            self.assertFalse(result.is_error)
            self.assertEqual(result.content[0].type,"image")
            self.assertEqual(result.content[0].mime_type,"image/jpeg")
            self.assertIn("openlibrary.org",result.content[1].text)

    async def test_stdio_real_sdk_legacy(self):
        p=StdioServerParameters(command=sys.executable,args=[str(ROOT/"server.py")],env={"PATRON_MODE":"mock","PATRON_DEMO_IDENTITY":"demo-reader"},cwd=ROOT)
        async with Client(p,mode="legacy") as c:
            tools=(await c.list_tools()).tools
            names={t.name for t in tools}
            self.assertEqual(names,{"search_catalog","record_details","branch_availability","books_in_series","cover_thumbnail","search_cover_description","search_cover_image","my_account"})
            account=next(t for t in tools if t.name=="my_account")
            self.assertEqual(account.input_schema.get("properties",{}),{})
            result=await c.call_tool("search_catalog",{"query":"red october","field":"title"})
            self.assertFalse(result.is_error); self.assertIn("Red October",str(result.content))
            result=await c.call_tool("search_cover_description",{"description":"white cover red hammer and sickle"})
            self.assertIn("Red October",str(result.content))
            result=await c.call_tool("books_in_series",{"series_name":"Lantern Bay Mysteries"})
            self.assertIn("Lighthouse Cipher",str(result.content));self.assertIn("Not matched",str(result.content))
            result=await c.call_tool("my_account",{})
            self.assertIn("synthetic demo account",str(result.content))
            result=await c.call_tool("search_cover_image",{"image_base64":base64.b64encode(image_bytes()).decode()})
            self.assertIn("synthetic",str(result.content))
            result=await c.call_tool("cover_thumbnail",{"record_id":1})
            self.assertIn("synthetic",str(result.content))
    async def test_stdio_no_identity_and_staff_tools_absent(self):
        p=StdioServerParameters(command=sys.executable,args=[str(ROOT/"server.py")],env={"PATRON_MODE":"mock","PATRON_DEMO_IDENTITY":""},cwd=ROOT)
        async with Client(p,mode="legacy") as c:
            result=await c.call_tool("my_account",{})
            self.assertIn("disabled",str(result.content))
            result=await c.call_tool("my_account",{"patron_id":12345})
            self.assertNotIn("synthetic demo account",str(result.content))
            result=await c.call_tool("lookup_patron",{"cardnumber":"12345"})
            self.assertTrue(result.is_error)

if __name__=="__main__": unittest.main()
