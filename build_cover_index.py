import argparse
from patron import load_catalog
from covers import OpenClipEncoder,build_index

p=argparse.ArgumentParser()
p.add_argument("--catalog",required=True)
p.add_argument("--manifest",required=True)
p.add_argument("--images",required=True)
p.add_argument("--weights",required=True)
p.add_argument("--out",required=True)
if __name__=="__main__":
    a=p.parse_args()
    print(f"Indexed {build_index(a.manifest,a.images,load_catalog(a.catalog,False),OpenClipEncoder(a.weights),a.out)} authorized covers.")
