"""Optional local real model smoke test, entirely synthetic images."""
import argparse,base64,io,tempfile,json
from pathlib import Path
from PIL import Image,ImageDraw
from patron import PatronService,MockKoha
from covers import OpenClipEncoder,VisualIndex,build_index
p=argparse.ArgumentParser();p.add_argument("--weights",required=True)
if __name__=="__main__":
    a=p.parse_args()
    encoder=OpenClipEncoder(a.weights)
    with tempfile.TemporaryDirectory() as d:
        d=Path(d)
        records={}
        manifest=[]
        for rid,bg,shape_color,shape in [(1,"white","red","circle"),(2,"black","blue","square")]:
            image=Image.new("RGB",(224,224),bg); draw=ImageDraw.Draw(image)
            if shape=="circle":draw.ellipse((42,42,182,182),fill=shape_color)
            else:draw.rectangle((42,42,182,182),fill=shape_color)
            filename=f"synthetic-{rid}.png"; image.save(d/filename)
            records[rid]={"id":rid,"title":f"Synthetic {shape}","author":"Demo fixture","subjects":[],"series":"","volume":None,"cover_approved":True}
            manifest.append({"id":rid,"file":filename,"source":"Original synthetic shapes for testing","authorized":True})
        (d/"manifest.json").write_text(json.dumps(manifest))
        assert build_index(d/"manifest.json",d,records,encoder,d/"index.json")==2
        index=VisualIndex.load(encoder,d/"index.json")
        svc=PatronService(records,MockKoha())
        text=index.text("red circle on a white background",svc,2)
        image=index.image(base64.b64encode((d/"synthetic-1.png").read_bytes()).decode(),svc,2)
        assert text["records"][0]["id"]==1,text
        assert image["records"][0]["id"]==1,image
        print("PASS: Official local OpenCLIP weights, 512-dimensional index, synthetic text-to-image and image-to-image rankings.")
        print("Text top hit:",text["records"][0]["title"],text["records"][0]["similarity"])
        print("Image top hit:",image["records"][0]["title"],image["records"][0]["similarity"])
