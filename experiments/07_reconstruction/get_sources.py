from concurrent.futures import ThreadPoolExecutor
import hashlib,subprocess,json
from pathlib import Path
def fetch(item):
    repo,ref,path,dest,sha=item
    dest.parent.mkdir(exist_ok=True,parents=True)
    for site in [f'https://raw.githubusercontent.com/{repo}/{ref}/',f'https://cdn.jsdelivr.net/gh/{repo}@{ref}/',f'https://raw.githubusercontent.com/{repo}/HEAD/']:
        if not dest.exists():
            subprocess.run(['curl.exe','-fsSL','--connect-timeout','7','--max-time','24',site+path,'-o',str(dest)])
        if dest.exists():
            x=dest.read_bytes()
            assert hashlib.sha1(f"blob {len(x)}\0".encode()+x).hexdigest()==sha,path
            print(dest,flush=True)
            return
    raise ValueError(path)
def main():
    todo=[]
    for repo,file,folder in [('DepthAnything/Depth-Anything-V2','tree','DA'),('Shreeyak/cleargrasp','cgtree','CG')]:
        doc=json.load(open(f'models/{file}.json',encoding='utf-8'))
        for f in doc['tree']:
            path=f['path']
            if f['type']!='blob':continue
            if path.startswith("LICENSE") or (path.endswith('.py') and path.startswith(('depth_anything_v2/','api/modeling/','api/inference_models'))):
                todo.append((repo,doc['sha'],path,Path('models')/folder/path,f['sha']))
    with ThreadPoolExecutor(7) as pool:list(pool.map(fetch,todo))
if __name__=='__main__':main()
