import os, subprocess, tempfile, time, json, re, threading
from pathlib import Path
from urllib.parse import urlparse
import requests, cv2, numpy as np, runpod
from runpod.serverless import progress_update

def update(job,**data):
    try: progress_update(job,json.dumps(data))
    except Exception: pass

def urlcheck(url):
    p=urlparse(url); allowed=os.environ['STORAGE_HOST'].lower()
    if p.scheme!='https' or p.hostname!=allowed or p.username or p.password or p.port not in (None,443): raise ValueError('Storage URL not allowed')
    return url

def download(url,path,limit):
    with requests.get(urlcheck(url),stream=True,timeout=(15,90),allow_redirects=False) as r:
        r.raise_for_status()
        if r.status_code!=200: raise ValueError('Download failed')
        n=0
        with open(path,'wb') as f:
            for b in r.iter_content(1024*1024):
                n+=len(b)
                if n>limit: raise ValueError('File too large')
                f.write(b)

def put(url,path):
    with open(path,'rb') as f:
        r=requests.put(urlcheck(url),data=f,timeout=(15,300),allow_redirects=False)
        if not 200<=r.status_code<300: raise ValueError('Upload failed')

def run(args): subprocess.run(args,check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
def probe(path):
    r=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(path)])); v=next(s for s in r['streams'] if s['codec_type']=='video'); return v,r

def verify(original,result,avatar,job):
    # YuNet and SFace ONNX files must be provided with separately audited rights.
    det=cv2.FaceDetectorYN.create(os.environ['YUNET_MODEL'],'',(320,320),0.75,0.3,5000)
    rec=cv2.FaceRecognizerSF.create(os.environ['SFACE_MODEL'],'')
    def faces(im):
        h,w=im.shape[:2]; scale=min(1,960/max(h,w)); small=cv2.resize(im,(round(w*scale),round(h*scale))); det.setInputSize((small.shape[1],small.shape[0])); _,f=det.detect(small)
        if f is None:return []
        return [(row,rec.feature(rec.alignCrop(small,row))) for row in f]
    ref=faces(cv2.imread(str(avatar)))
    if len(ref)!=1: raise ValueError('Avatar must contain exactly one detectable face')
    a,b=cv2.VideoCapture(str(original)),cv2.VideoCapture(str(result)); total=int(a.get(cv2.CAP_PROP_FRAME_COUNT)); checked=0; start=time.monotonic()
    try:
        while True:
            ok,x=a.read(); ok2,y=b.read()
            if ok!=ok2: return False,checked,'Frame count mismatch'
            if not ok: break
            fx,fy=faces(x),faces(y)
            # Strict single-presenter workflow: reject missed detections and extra faces.
            if len(fx)!=1 or len(fy)!=1: return False,checked,'Uncertain face count'
            sim=float(rec.match(fx[0][1],fy[0][1],cv2.FaceRecognizerSF_FR_COSINE)); target=float(rec.match(ref[0][1],fy[0][1],cv2.FaceRecognizerSF_FR_COSINE))
            if sim>=float(os.getenv('LEAK_THRESHOLD','0.30')) or target<float(os.getenv('AVATAR_THRESHOLD','0.35')): return False,checked,'Identity similarity check failed'
            checked+=1
            if checked%30==0:update(job,stage='privacy_check',frames=checked,total=total,fps=round(checked/max(.01,time.monotonic()-start),2))
    finally:a.release();b.release()
    return checked>0,checked,'Heuristic check only; manually review every output'

def handler(job):
    if os.getenv('LICENSE_APPROVAL')!='true': raise RuntimeError('Commercial audit not approved on worker')
    for k in ('YUNET_MODEL','SFACE_MODEL'):
        if not Path(os.environ[k]).is_file(): raise RuntimeError('Audited verification weights missing')
    i=job['input']; start=time.monotonic()
    with tempfile.TemporaryDirectory(prefix='avatar-') as tmp:
        p=Path(tmp); raw=p/'input'; source=p/'avatar.jpg'; normalized=p/'before.mp4'; swapped=p/'swap.mp4'; final=p/'final.mp4'; update(job,stage='download')
        download(i['video_url'],raw,500*1024**2); download(i['avatar_url'],source,10*1024**2)
        v,info=probe(raw)
        if float(info['format']['duration'])>300: raise ValueError('Maximum duration is 300 seconds')
        # Normalize variable FPS and rotation; preserve displayed dimensions and audio content.
        run(['ffmpeg','-nostdin','-y','-i',str(raw),'-map','0:v:0','-map','0:a:0?','-vf','fps='+v['avg_frame_rate'],'-c:v','libx264','-crf','17','-pix_fmt','yuv420p','-c:a','aac','-b:a','192k','-map_metadata','-1','-movflags','+faststart',str(normalized)])
        nv,_=probe(normalized); total=int(nv.get('nb_frames',0)); update(job,stage='facefusion',total=total)
        args=['python3','facefusion.py','headless-run','--source-paths',str(source),'--target-path',str(normalized),'--output-path',str(swapped),'--temp-path',str(p/'temp'),'--jobs-path',str(p/'jobs'),'--processors','face_swapper']
        if i.get('enhance'): args+=['face_enhancer']
        args+=['--face-swapper-model','ghost_2_256','--face-selector-mode','one','--face-mask-types','box','occlusion','--execution-providers','cuda','--output-video-encoder','libx264']
        if i.get('enhance'):args+=['--face-enhancer-model','gfpgan_1.4','--face-enhancer-blend','40']
        proc=subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,bufsize=1); t=time.monotonic(); last=0
        try:
            for line in proc.stdout:
                m=re.search(r'(\d+)\s*/\s*(\d+)\s*\[',line)
                if m and time.monotonic()-last>2:
                    n=int(m[1]); update(job,stage='facefusion',frames=n,total=int(m[2]),fps=round(n/max(.01,time.monotonic()-t),2)); last=time.monotonic()
            if proc.wait()!=0 or not swapped.exists(): raise RuntimeError('FaceFusion failed; inspect deployment configuration')
        finally:
            if proc.poll() is None:proc.kill();proc.wait()
        # Remux the normalized original audio, never generated audio.
        run(['ffmpeg','-nostdin','-y','-i',str(swapped),'-i',str(normalized),'-map','0:v:0','-map','1:a:0?','-c','copy','-map_metadata','-1','-movflags','+faststart',str(final)])
        fv,_=probe(final)
        if (fv['width'],fv['height'])!=(nv['width'],nv['height']): raise RuntimeError('Resolution mismatch')
        passed,n,reason=verify(normalized,final,source,job)
        if not passed:return {'privacy_pass':False,'checked_frames':n,'reason':reason}
        update(job,stage='upload'); put(i['preview_upload_url'],normalized); put(i['output_upload_url'],final)
        return {'privacy_pass':True,'checked_frames':n,'reason':reason,'width':fv['width'],'height':fv['height'],'worker_seconds':round(time.monotonic()-start,2)}

if __name__=='__main__':runpod.serverless.start({'handler':handler})
