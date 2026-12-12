import base64, binascii, io, json, mimetypes, os, re, secrets, shutil, subprocess, sys, tempfile, threading, webbrowser, zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs, urlencode, quote
from PIL import Image, ImageOps
import cv2, numpy as np, requests
try:
    from pillow_heif import register_heif_opener
    register_heif_opener()
except ImportError: pass
ROOT=Path(__file__).resolve().parent
MODELS=ROOT/'models'
MODEL_BASE='https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/'
MODEL_FILES=[('face_detection_yunet/face_detection_yunet_2023mar.onnx',200000),('face_recognition_sface/face_recognition_sface_2021dec.onnx',30000000)]
EXT={'.jpg','.jpeg','.png','.webp','.bmp','.tif','.tiff','.heic','.heif','.avif'}
LIMIT=100*1024*1024
TOKEN=secrets.token_urlsafe(32)
LOCK=threading.RLock()
JOB=None
HOST='127.0.0.1'

def drive_folder(url):
    u=urlparse(url.strip())
    if u.scheme!='https' or u.hostname!='drive.google.com' or u.username or u.password or u.port not in (None,443): raise ValueError('Paste a valid https://drive.google.com folder link.')
    m=re.search(r'/folders/([A-Za-z0-9_-]+)(?:/|$)',u.path)
    if not m: raise ValueError('Use a folder link, not a single photo link.')
    k=parse_qs(u.query).get('resourcekey',[''])[0]
    if k and not re.fullmatch(r'[A-Za-z0-9_-]+',k): raise ValueError('Invalid Drive resource key.')
    return m.group(1),k

def safe_name(name):
    name=re.split(r'[/\\]',str(name))[-1]
    name=re.sub(r'[\x00-\x1f<>:"|?*]','_',name).strip(' .')
    return name[:180] or 'photo.jpg'

def get_model():
    MODELS.mkdir(exist_ok=True)
    paths=[]
    for rel,minimum in MODEL_FILES:
        target=MODELS/Path(rel).name
        if not target.exists() or target.stat().st_size<minimum:
            temp=target.with_suffix('.part')
            try:
                with requests.get(MODEL_BASE+rel,stream=True,timeout=(15,90)) as r:
                    r.raise_for_status()
                    with temp.open('wb') as f:
                        for chunk in r.iter_content(1024*1024): f.write(chunk)
                if temp.stat().st_size<minimum: raise RuntimeError('Model download incomplete. Try again.')
                temp.replace(target)
            finally: temp.unlink(missing_ok=True)
        paths.append(str(target))
    return cv2.FaceDetectorYN.create(paths[0],'',(320,320),0.72,0.3,5000),cv2.FaceRecognizerSF.create(paths[1],'')

def image_bgr(raw):
    with Image.open(io.BytesIO(raw)) as im:
        im=ImageOps.exif_transpose(im).convert('RGB')
        im.thumbnail((2800,2800),Image.Resampling.LANCZOS)
        return cv2.cvtColor(np.asarray(im),cv2.COLOR_RGB2BGR)

def features(raw,det,rec):
    img=image_bgr(raw); h,w=img.shape[:2]
    det.setInputSize((w,h)); _,faces=det.detect(img)
    if faces is None: return []
    out=[]
    for face in faces:
        if min(face[2],face[3])<18: continue
        try: out.append(rec.feature(rec.alignCrop(img,face)).copy())
        except cv2.error: continue
    return out

def update(job,**kw):
    with LOCK: job.update(kw)

def public_listing(folder,key):
    url='https://drive.google.com/drive/folders/'+folder+('?' + urlencode({'resourcekey':key}) if key else '')
    cmd=[sys.executable,'-m','gdown','--folder','--json','--quiet','--no-cookies','--timeout','30',url]
    try: p=subprocess.run(cmd,capture_output=True,text=True,timeout=240)
    except subprocess.TimeoutExpired: raise RuntimeError('Drive folder listing timed out. Try the official API option.')
    if p.returncode: raise RuntimeError('Could not list the public folder. Confirm Anyone with the link, or use the official API option.')
    try: items=json.loads(p.stdout)
    except ValueError: raise RuntimeError('Unexpected Drive listing response. Try the official API option.')
    if not isinstance(items,list): raise RuntimeError('Unexpected Drive listing response.')
    result=[]
    for i in items:
        name=safe_name(i.get('path',''))
        url=i.get('url',''); u=urlparse(url)
        if Path(name).suffix.lower() in EXT and u.scheme=='https' and u.hostname in ('drive.google.com','drive.usercontent.google.com'):
            result.append({'name':name,'url':url})
    return result

def api_listing(folder,key,api):
    result=[]; stack=[(folder,key)]; visited=set()
    with requests.Session() as s:
        while stack:
            fid,rkey=stack.pop()
            if fid in visited: continue
            visited.add(fid); page=None
            while True:
                params={'key':api,'q':f"'{fid}' in parents and trashed = false",'fields':'nextPageToken,files(id,name,mimeType,resourceKey,size)','pageSize':100,'supportsAllDrives':'true','includeItemsFromAllDrives':'true'}
                if page: params['pageToken']=page
                headers={'X-Goog-Drive-Resource-Keys':fid+'/'+rkey} if rkey else {}
                r=s.get('https://www.googleapis.com/drive/v3/files',params=params,headers=headers,timeout=45)
                if not r.ok: raise RuntimeError(f'Drive API listing failed (HTTP {r.status_code}). Check key, folder sharing and Drive API activation.')
                obj=r.json()
                for f in obj.get('files',[]):
                    if f['mimeType']=='application/vnd.google-apps.folder': stack.append((f['id'],f.get('resourceKey','')))
                    elif f['mimeType'].startswith('image/') or Path(f['name']).suffix.lower() in EXT:
                        result.append({'name':safe_name(f['name']),'id':f['id'],'resource':f.get('resourceKey',''),'size':f.get('size')})
                page=obj.get('nextPageToken')
                if not page: break
    return result

def retrieve(item,api,tmp):
    if api:
        if item.get('size') and int(item['size'])>LIMIT: raise ValueError('Photo exceeds 100 MB limit.')
        headers={'X-Goog-Drive-Resource-Keys':item['id']+'/'+item['resource']} if item.get('resource') else {}
        with requests.get('https://www.googleapis.com/drive/v3/files/'+quote(item['id'],safe=''),params={'key':api,'alt':'media','supportsAllDrives':'true'},headers=headers,stream=True,timeout=(15,60)) as r:
            if not r.ok: raise ValueError(f'Drive download failed (HTTP {r.status_code}).')
            out=io.BytesIO()
            for chunk in r.iter_content(1024*256):
                out.write(chunk)
                if out.tell()>LIMIT: raise ValueError('Photo exceeds 100 MB limit.')
            return out.getvalue()
    path=tmp/'incoming'
    try:
        cmd=[sys.executable,'-m','gdown','--quiet','--no-cookies','--timeout','30','-O',str(path),item['url']]
        p=subprocess.run(cmd,capture_output=True,timeout=150)
        if p.returncode or not path.is_file(): raise ValueError('Drive download failed or was restricted.')
        if path.stat().st_size>LIMIT: raise ValueError('Photo exceeds 100 MB limit.')
        return path.read_bytes()
    finally: path.unlink(missing_ok=True)

def run_job(job,folder,key,api,selfie):
    try:
        update(job,stage='Preparing face models')
        det,rec=get_model()
        refs=features(selfie,det,rec)
        selfie=None
        if len(refs)!=1: raise ValueError('Your selfie must contain exactly one clearly visible face. Try another photo.')
        update(job,stage='Reading Google Drive folder')
        items=api_listing(folder,key,api) if api else public_listing(folder,key)
        update(job,total=len(items),stage='Comparing faces')
        if not items: raise ValueError('No supported image files were found in the folder.')
        for n,item in enumerate(items,1):
            if job['cancel'].is_set(): break
            try:
                raw=retrieve(item,api,job['dir'])
                found=features(raw,det,rec)
                score=max((float(rec.match(refs[0],f,cv2.FaceRecognizerSF_FR_COSINE)) for f in found),default=-1.0)
                if score>=0.25:
                    idx=str(n); path=job['dir']/(idx+'.original'); path.write_bytes(raw)
                    with Image.open(io.BytesIO(raw)) as im:
                        im=ImageOps.exif_transpose(im).convert('RGB'); im.thumbnail((650,650)); im.save(job['dir']/(idx+'.jpg'),'JPEG',quality=83)
                    with LOCK: job['matches'].append({'id':idx,'name':item['name'],'score':round(score,5)})
                if not found:
                    with LOCK: job['no_face']+=1
            except Exception as e:
                with LOCK: job['errors'].append({'name':item['name'],'reason':str(e)[:160]})
            finally: update(job,processed=n)
        update(job,stage='Stopped' if job['cancel'].is_set() else 'Complete',done=True)
    except Exception as e: update(job,stage='Error',error=str(e)[:500],done=True)

def make_zip(job,ids):
    chosen=set(ids); dest=job['dir']/'download.zip'
    with zipfile.ZipFile(dest,'w',compression=zipfile.ZIP_STORED) as z:
        for m in job['matches']:
            if m['id'] in chosen: z.write(job['dir']/(m['id']+'.original'),m['id']+'_'+m['name'])
    return dest

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*a): pass
    def respond(self,status,data,kind='application/json',extra=None):
        if isinstance(data,dict): data=json.dumps(data).encode()
        self.send_response(status); self.send_header('Content-Type',kind); self.send_header('Content-Length',str(len(data))); self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff'); self.send_header('Referrer-Policy','no-referrer'); self.send_header('X-Frame-Options','DENY')
        for k,v in (extra or {}).items(): self.send_header(k,v)
        self.end_headers(); self.wfile.write(data)
    def file(self,path,kind,name=None):
        self.send_response(200); self.send_header('Content-Type',kind); self.send_header('Content-Length',str(path.stat().st_size)); self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff')
        if name: self.send_header('Content-Disposition',"attachment; filename*=UTF-8''"+quote(name,safe=''))
        self.end_headers()
        with path.open('rb') as f: shutil.copyfileobj(f,self.wfile)
    def allowed(self):
        return self.headers.get('Host')==f'{HOST}:{self.server.server_port}' and self.headers.get('X-FaceFind-Token')==TOKEN
    def do_GET(self):
        global JOB
        if self.headers.get('Host')!=f'{HOST}:{self.server.server_port}': return self.respond(403,{'error':'Invalid host.'})
        u=urlparse(self.path); route=u.path
        if route=='/': return self.respond(200,(ROOT/'index.html').read_text(encoding='utf8').replace('__TOKEN__',TOKEN).encode(),'text/html; charset=utf-8')
        if not self.allowed() and parse_qs(u.query).get('token',[''])[0]!=TOKEN: return self.respond(403,{'error':'Access denied.'})
        with LOCK:
            j=JOB
            if route=='/status':
                if not j: return self.respond(200,{'stage':'Ready','done':True,'matches':[],'total':0,'processed':0,'errors':[],'no_face':0})
                return self.respond(200,{k:v for k,v in j.items() if k not in ('dir','cancel')})
            m=re.fullmatch(r'/(preview|original)/(\d+)',route)
            if j and m:
                item=next((a for a in j['matches'] if a['id']==m[2]),None)
                if item:
                    if m[1]=='preview': return self.file(j['dir']/(m[2]+'.jpg'),'image/jpeg')
                    return self.file(j['dir']/(m[2]+'.original'),'application/octet-stream',item['name'])
        return self.respond(404,{'error':'Not found.'})
    def do_POST(self):
        global JOB
        if not self.allowed(): return self.respond(403,{'error':'Access denied.'})
        try:
            n=int(self.headers.get('Content-Length','0'))
            if n<0 or n>25*1024*1024: raise ValueError('Request too large. Use a selfie below 15 MB.')
            data=json.loads(self.rfile.read(n) or b'{}')
            if self.path=='/start':
                folder,key=drive_folder(data.get('link','')); api=str(data.get('api','')).strip()
                if not data.get('consent'): raise ValueError('Please confirm you have permission to process these photos.')
                if api and not re.fullmatch(r'[A-Za-z0-9_-]{10,200}',api): raise ValueError('Invalid API key format.')
                raw=base64.b64decode(data.get('selfie',''),validate=True)
                if not raw or len(raw)>15*1024*1024: raise ValueError('Choose a selfie below 15 MB.')
                with LOCK:
                    if JOB and not JOB['done']: raise ValueError('A scan is running. Stop it first.')
                    if JOB: shutil.rmtree(JOB['dir'],ignore_errors=True)
                    JOB={'dir':Path(tempfile.mkdtemp(prefix='facefind-')),'cancel':threading.Event(),'stage':'Starting','done':False,'total':0,'processed':0,'no_face':0,'matches':[],'errors':[],'error':''}
                    threading.Thread(target=run_job,args=(JOB,folder,key,api,raw),daemon=True).start()
                return self.respond(200,{'ok':True})
            with LOCK:
                if self.path=='/stop':
                    if JOB: JOB['cancel'].set()
                    return self.respond(200,{'ok':True})
                if self.path=='/clear':
                    if JOB and not JOB['done']: raise ValueError('Stop the scan and wait for it to finish first.')
                    if JOB: shutil.rmtree(JOB['dir'],ignore_errors=True); JOB=None
                    return self.respond(200,{'ok':True})
                if self.path=='/zip' and JOB and JOB['done']:
                    if not data.get('ids'): raise ValueError('Select at least one photo.')
                    path=make_zip(JOB,data['ids']); return self.file(path,'application/zip','My_Photos.zip')
            return self.respond(400,{'error':'Action unavailable while scanning.'})
        except (ValueError,TypeError,binascii.Error) as e: return self.respond(400,{'error':str(e)})
        except Exception: return self.respond(500,{'error':'Unexpected local error. Try again.'})

def main():
    global JOB
    port=int(os.environ.get('FACEFIND_PORT','8765'))
    server=ThreadingHTTPServer((HOST,port),Handler)
    url=f'http://{HOST}:{port}/'; print('FaceFind running at '+url+'\nPress Ctrl+C to stop.',flush=True)
    if '--no-browser' not in sys.argv: webbrowser.open(url)
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally:
        server.server_close()
        if JOB: JOB['cancel'].set(); shutil.rmtree(JOB['dir'],ignore_errors=True)
if __name__=='__main__': main()
