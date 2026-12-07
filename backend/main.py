import os, sqlite3, uuid, json, time, asyncio, shutil
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote
import httpx
from fastapi import FastAPI, UploadFile, File, Form, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel
DB=os.getenv('DB_PATH','/data/studio.db')
Path(DB).parent.mkdir(parents=True,exist_ok=True)
STORAGE=Path(os.getenv('STORAGE_DIR','/data/files')).resolve()
STORAGE.mkdir(parents=True,exist_ok=True)
PUBLIC_BASE_URL=os.getenv('PUBLIC_BASE_URL','').rstrip('/')
MAX_UPLOAD=500*1024**2
def db():
    c=sqlite3.connect(DB); c.row_factory=sqlite3.Row; return c
def init():
    with db() as c:
        c.executescript('CREATE TABLE IF NOT EXISTS avatars(id TEXT PRIMARY KEY,name TEXT,key TEXT); CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,data TEXT);')
def save(j):
    with db() as c: c.execute('INSERT OR REPLACE INTO jobs VALUES (?,?)',(j['id'],json.dumps(j)))
def jobs():
    with db() as c: return [json.loads(r['data']) for r in c.execute('SELECT data FROM jobs ORDER BY rowid DESC')]
def get(jid):
    with db() as c: r=c.execute('SELECT data FROM jobs WHERE id=?',(jid,)).fetchone()
    if not r: raise HTTPException(404,'Job not found')
    return json.loads(r['data'])
def path_for(key):
    p=(STORAGE/key).resolve()
    if p!=STORAGE and STORAGE not in p.parents: raise HTTPException(400,'Invalid storage key')
    return p
def sign(key,put=False):
    return PUBLIC_BASE_URL+'/api/files/'+quote(key)
def delete(key):
    try: path_for(key).unlink()
    except FileNotFoundError: pass
def upload(f,key,limit):
    f.file.seek(0,2); n=f.file.tell(); f.file.seek(0)
    if not 0<n<=limit: raise HTTPException(413,'File size invalid')
    dest=path_for(key); dest.parent.mkdir(parents=True,exist_ok=True)
    with open(dest,'wb') as out: shutil.copyfileobj(f.file,out,1024*1024)
async def rp(method,path,body=None):
    async with httpx.AsyncClient(timeout=30) as c:
        r=await c.request(method,'https://api.runpod.ai/v2/'+os.environ['RUNPOD_ENDPOINT_ID']+'/'+path,headers={'Authorization':'Bearer '+os.environ['RUNPOD_API_KEY']},json=body); r.raise_for_status(); return r.json()
async def poll():
    while True:
        for j in jobs():
            try:
                if j['status'] in ('IN_QUEUE','IN_PROGRESS') and j.get('remote'):
                    r=await rp('GET','status/'+j['remote']); j['status']=r['status']; j['progress']=r.get('progress',j.get('progress')); j['output']=r.get('output'); j['execution_ms']=r.get('executionTime'); j['estimated_cost_usd']=(j['execution_ms'] or 0)/3600000*float(os.getenv('GPU_HOURLY_USD','0.75'))
                    if j['status']=='COMPLETED' and not (isinstance(j['output'],dict) and j['output'].get('privacy_pass')): j['status']='REVIEW_BLOCKED'
                    save(j)
                if j['status'] in ('COMPLETED','FAILED','CANCELLED','TIMED_OUT','REVIEW_BLOCKED','SUBMIT_FAILED') and not j.get('deleted') and time.time()>j['created']+int(os.getenv('RAW_RETENTION_SECONDS','3600')):
                    await asyncio.to_thread(delete,j['raw']); await asyncio.to_thread(delete,j['preview']); j['deleted']=True; save(j)
            except Exception: pass # retry on next poll; do not log signed URLs
        await asyncio.sleep(3)
@asynccontextmanager
async def lifespan(app):
    init(); task=asyncio.create_task(poll()); yield; task.cancel()
app=FastAPI(lifespan=lifespan)
@app.get('/api/health')
def health(): return {'ok':True,'commercial_approved':os.getenv('LICENSE_APPROVAL')=='true'}
@app.get('/api/files/{key:path}')
def get_file(key:str):
    p=path_for(key)
    if not p.is_file(): raise HTTPException(404,'File not found')
    return FileResponse(p)
@app.put('/api/files/{key:path}')
async def put_file(key:str,request:Request):
    p=path_for(key); p.parent.mkdir(parents=True,exist_ok=True)
    n=0
    try:
        with open(p,'wb') as out:
            async for chunk in request.stream():
                n+=len(chunk)
                if n>MAX_UPLOAD: raise HTTPException(413,'File size invalid')
                out.write(chunk)
    except Exception:
        p.unlink(missing_ok=True); raise
    return {'ok':True,'bytes':n}
@app.get('/api/avatars')
def avatars():
    with db() as c: return [{**dict(r),'url':sign(r['key'])} for r in c.execute('SELECT * FROM avatars')]
@app.post('/api/avatars')
def add_avatar(name:str=Form(...),file:UploadFile=File(...)):
    ext=Path(file.filename or '').suffix.lower()
    if ext not in ('.jpg','.jpeg','.png'): raise HTTPException(400,'JPEG or PNG required')
    aid=uuid.uuid4().hex; key='avatars/'+aid+ext; upload(file,key,10*1024**2)
    with db() as c: c.execute('INSERT INTO avatars VALUES (?,?,?)',(aid,name[:80],key))
    return {'id':aid}
@app.post('/api/jobs')
async def submit(file:UploadFile=File(...),avatar_id:str=Form(...),consent:bool=Form(False),enhance:bool=Form(False)):
    if not consent: raise HTTPException(400,'Confirm own footage and authorized avatar')
    if os.getenv('LICENSE_APPROVAL')!='true': raise HTTPException(403,'Commercial model audit not approved')
    if not PUBLIC_BASE_URL: raise HTTPException(503,'Set PUBLIC_BASE_URL to a URL the RunPod worker can reach')
    ext=Path(file.filename or '').suffix.lower()
    if ext not in ('.mp4','.mov','.mkv','.webm'): raise HTTPException(400,'Unsupported video')
    with db() as c: a=c.execute('SELECT * FROM avatars WHERE id=?',(avatar_id,)).fetchone()
    if not a: raise HTTPException(404,'Avatar not found')
    jid=uuid.uuid4().hex; raw='raw/'+jid+ext; out='outputs/'+jid+'.mp4'; preview='previews/'+jid+'.mp4'
    await asyncio.to_thread(upload,file,raw,500*1024**2)
    j=dict(id=jid,raw=raw,out=out,preview=preview,status='SUBMIT_FAILED',created=time.time(),name=Path(file.filename).name,deleted=False); save(j)
    try:
        r=await rp('POST','run',{'input':{'video_url':sign(raw),'avatar_url':sign(a['key']),'output_upload_url':sign(out,True),'preview_upload_url':sign(preview,True),'enhance':enhance}}); j.update(remote=r['id'],status=r['status']); save(j)
    except Exception: raise HTTPException(502,'Submission failed; check endpoint configuration')
    return {'id':jid}
@app.get('/api/jobs')
def list_jobs(): return jobs()
@app.get('/api/jobs/{jid}')
def detail(jid:str):
    j=get(jid)
    if j['status']=='COMPLETED': j['result_url']=sign(j['out']); j['before_url']=None if j.get('deleted') else sign(j['preview'])
    return j
@app.delete('/api/jobs/{jid}/original')
def purge(jid:str):
    j=get(jid)
    if j['status'] not in ('COMPLETED','FAILED','CANCELLED','TIMED_OUT','REVIEW_BLOCKED','SUBMIT_FAILED'): raise HTTPException(409,'Job still running')
    delete(j['raw']); delete(j['preview']); j['deleted']=True; save(j); return {'ok':True}
