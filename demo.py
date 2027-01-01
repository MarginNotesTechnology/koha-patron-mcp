"""Run a real SDK stdio demo. Prints only synthetic fixture data."""
import asyncio,json,sys
from pathlib import Path
from mcp import Client,StdioServerParameters
ROOT=Path(__file__).resolve().parent
async def main():
    params=StdioServerParameters(command=sys.executable,args=[str(ROOT/"server.py")],env={"PATRON_MODE":"mock","PATRON_DEMO_IDENTITY":"demo-reader"},cwd=ROOT)
    async with Client(params,mode="legacy") as c:
        for name,args in [
            ("search_catalog",{"query":"cold war"}),
            ("branch_availability",{"record_id":1}),
            ("search_cover_description",{"description":"white cover with red hammer and sickle"}),
            ("books_in_series",{"series_name":"Lantern Bay Mysteries","author":"Avery Reed"}),
            ("my_account",{})
        ]:
            out=await c.call_tool(name,args)
            assert not out.is_error, name
            result=out.structured_content
            if result is None:
                result=json.loads(out.content[0].text)
            print("\n"+name+"\n"+json.dumps(result,indent=2,ensure_ascii=False))
if __name__=="__main__":asyncio.run(main())
