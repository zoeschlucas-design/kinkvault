"""Build the December 5 native release on Cloudflare, without a Windows host.

One-time: upload KinkVault-Cloud-Native-Production.zip to the branch root.
Build: python3 cloudflare_build.py
Deploy: cd .cloud-native && npx wrangler deploy --keep-vars
Set KV_OVERLAY_D1_ID to the existing kinkvault-preview-edits-dec04 UUID,
or grant the build token D1 list access for automatic discovery.
Never store application secrets in Git; keep existing Worker secrets.
"""
import hashlib, json, os, pathlib, shutil, subprocess, sys, uuid, zipfile

ROOT = pathlib.Path(__file__).resolve().parent
OUT = ROOT / ".cloud-native"
ARCHIVE = ROOT / "KinkVault-Cloud-Native-Production.zip"
EXPECTED_SHA = "ec2e3f9272d9f537d3b7d95809d8ee332dc9ccafbaa06079bae5d02dbce0fc82"
BASE = "403811aa-1e32-4e12-8ea8-c8329b5e043a"
ACCOUNT = "dfc9fcc2fd8feb14fe36496681b97198"

def replace_once(path, old, new):
    source = path.read_text(encoding="utf-8")
    if source.count(old) != 1:
        raise RuntimeError(f"Unexpected native source: {path.name}")
    path.write_text(source.replace(old, new, 1), encoding="utf-8")

def optimize(out):
    # Mount the real application immediately; retain the existing outage screen
    # only after a failed health check. Never bypass Worker authentication.
    replace_once(out / "frontend/src/components/StartupGate.jsx",
        "  if (status === 'ready') return children;",
        "  if (status !== 'offline') return children;")
    # Public, content-hashed CRA bundles contain no user-specific responses.
    # Keep HTML, API, media and every private preview asset non-cacheable.
    replace_once(out / "worker.mjs",
        "const r=await env.ASSETS.fetch(req);const out=new Response(r.body,r);for(const [k,v] of Object.entries(sec))out.headers.set(k,v);return out;",
        r"""const r=await env.ASSETS.fetch(req);const out=new Response(r.body,r);for(const [k,v] of Object.entries(sec))out.headers.set(k,v);
 const type=r.headers.get('Content-Type')||'';
 const hashed=/^\/static\/(?:js|css)\/[a-zA-Z0-9_.-]+\.[a-f0-9]{8,64}(?:\.chunk)?\.(?:js|css)$/.test(path);
 if(publicHost&&['GET','HEAD'].includes(req.method)&&r.status===200&&hashed&&((path.endsWith('.js')&&/^(?:application|text)\/(?:javascript|ecmascript)\b/i.test(type))||(path.endsWith('.css')&&/^text\/css\b/i.test(type)))&&!r.headers.has('Set-Cookie')){
  out.headers.set('Cache-Control','public, max-age=31536000, immutable');
 }
 return out;""")
    # Gallery cards already prefer thumb_url and lazy-load images. Do not
    # start detail/related requests or full-size downloads on hover or touch.
    card = out / "frontend/src/components/MediaCard.jsx"
    replace_once(card, 'import { mediaSrc, prefetchMedia } from "../lib/api";',
        'import { mediaSrc } from "../lib/api";')
    replace_once(card,
        '      onMouseEnter={() => prefetchMedia(item.id)}\n      onTouchStart={() => prefetchMedia(item.id)}\n      onFocus={() => prefetchMedia(item.id)}\n',
        '')
    replace_once(card, 'loading="lazy"', 'loading="lazy" decoding="async"')
    api = out / "frontend/src/lib/api.js"
    # Other callers may still prefetch metadata, but never original image bytes.
    replace_once(api,
        '    if (d?.media_type === "image" && d.url) { const im = new Image(); im.src = mediaSrc(d.url); }\n',
        '')
    replace_once(api,
        '  if (imgUrl) { const im = new Image(); im.src = mediaSrc(imgUrl); }\n',
        '')
    remote = out / "backend/remote_store.py"
    # Reuse a complete immutable base after a later revision; all overlay rows
    # are persistent upserts or tombstones, never removed by the native bridge.
    # An interrupted read/write invalidates loaded and forces a full reload.
    replace_once(remote,
        """        self.loaded.pop(c,None)
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE');db.execute('DELETE FROM kv_snapshot_documents WHERE collection=?',(c,))
            count=0;after=None
""",
        """        prior=self.loaded.pop(c,None)
        if prior is not None and revision > prior:
            with self.connect() as db:
                db.execute('BEGIN IMMEDIATE')
                after=None
                while True:
                    rows=self.bridge.call('overlay',{'collection':c,'after':after})['rows']
                    if not rows:break
                    for row in rows:
                        if row['deleted']:
                            db.execute('DELETE FROM kv_snapshot_documents WHERE collection=? AND document_id=?',(c,row['id']))
                        else:
                            p=row['payload']
                            if self.codec.dumps(self.codec.loads(p)['_id'])!=row['id']:raise RuntimeError('Overlay document ID mismatch')
                            db.execute('INSERT OR REPLACE INTO kv_snapshot_documents VALUES (?,?,?)',(c,row['id'],p))
                    after=rows[-1]['id']
                if self.revision(c)!=revision:raise RuntimeError('Preview changed while reading; retry')
            self.loaded[c]=revision
            return
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE');db.execute('DELETE FROM kv_snapshot_documents WHERE collection=?',(c,))
            count=0;after=None
""")
    sql = out / "backend/sql_compat.py"
    replace_once(sql,
        """        if ident is not MISSING and not isinstance(ident,(dict,list,re.Pattern)):
            sql+=' AND document_id=?';args.append(self.codec.dumps(ident))
""",
        """        if isinstance(ident,dict) and set(ident)=={'$in'} and isinstance(ident['$in'],list) and len(ident['$in'])<=500 and all(isinstance(x,(str,self.codec.ObjectId)) for x in ident['$in']):
            if not ident['$in']:return []
            sql+=' AND document_id IN ('+','.join('?' for _ in ident['$in'])+')'
            args.extend(self.codec.dumps(x) for x in ident['$in'])
        elif ident is not MISSING and not isinstance(ident,(dict,list,re.Pattern)):
            sql+=' AND document_id=?';args.append(self.codec.dumps(ident))
""")
    # Index the exact local media date ordering. Keep original Python filters
    # (including privacy, hidden/deleted status and exclusion predicates).
    # Only use the bounded cursor when dates are strings/null and no TTL applies.
    replace_once(remote,
        "        self.bridge=bridge or Bridge();self.loaded={}\n",
        """        self.bridge=bridge or Bridge();self.loaded={}
        with self.connect() as db:
            db.execute("CREATE INDEX IF NOT EXISTS kv_media_recent_v1 ON kv_snapshot_documents(json_extract(payload,'$.created_at') DESC,document_id ASC) WHERE collection='media'")
            db.execute("CREATE INDEX IF NOT EXISTS kv_media_date_type_v1 ON kv_snapshot_documents(json_type(payload,'$.created_at')) WHERE collection='media'")
""")
    replace_once(remote, "class RemoteCollection(Collection):\n",
        """from sql_compat import Cursor, project, matches, validate_filter

class RecentMediaCursor(Cursor):
    def __init__(self, collection, query, projection):
        super().__init__(lambda:collection._load(query),projection)
        self.collection=collection;self.query=query

    def rows(self,length=None):
        if self.s != [('created_at',-1)] or not self.n or self.off<0 or (length is not None and length<0):
            return super().rows(length)
        cap=min(self.n,length) if length is not None else self.n
        if not cap:return []
        store=self.collection.store
        validate_filter(self.query)
        with store.lock:
            store.ensure('media')
            with store.connect() as db:
                ttl=db.execute("SELECT 1 FROM app_ttl WHERE collection='media' LIMIT 1").fetchone()
                unusual=db.execute("SELECT 1 FROM kv_snapshot_documents WHERE collection='media' AND json_type(payload,'$.created_at') NOT IN ('text','null') LIMIT 1").fetchone()
                if not ttl and not unusual:
                    result=[];matched=0
                    rows=db.execute("SELECT payload FROM kv_snapshot_documents WHERE collection='media' ORDER BY json_extract(payload,'$.created_at') DESC,document_id ASC")
                    for (raw,) in rows:
                        doc=store.codec.loads(raw)
                        if not matches(doc,self.query):continue
                        matched+=1
                        if matched<=self.off:continue
                        result.append(project(doc,self.projection))
                        if len(result)>=cap:break
                    return result
        return super().rows(length)

class RemoteCollection(Collection):
    def find(self,q=None,projection=None,**kwargs):
        cursor=super().find(q,projection,**kwargs)
        if self.name=='media':
            return RecentMediaCursor(self,q or {},projection)
        return cursor
""")
    # Keep the previously required libatomic fix, and separate dependency and
    # Chromium layers for smaller later updates. No change to app capabilities.
    docker = out / "backend/Dockerfile"
    replace_once(docker,
        "RUN pip install --no-cache-dir -r requirements-test.txt && python -m playwright install --with-deps chromium",
        "RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 && rm -rf /var/lib/apt/lists/*\nRUN pip install --no-cache-dir -r requirements-test.txt\nRUN python -m playwright install --with-deps chromium")

def prepare():
    if not ARCHIVE.is_file():
        raise SystemExit("Upload the original native production ZIP to this branch first.")
    if hashlib.sha256(ARCHIVE.read_bytes()).hexdigest()!=EXPECTED_SHA:
        raise SystemExit("Native production ZIP checksum mismatch.")
    if OUT.exists():shutil.rmtree(OUT)
    OUT.mkdir()
    with zipfile.ZipFile(ARCHIVE) as z:
        for info in z.infolist():
            p=pathlib.PurePosixPath(info.filename)
            if p.is_absolute() or '..' in p.parts:raise RuntimeError("Invalid archive path")
            if not info.is_dir() and (p.parts[0] in ('backend','frontend') or info.filename in ('worker.mjs','bridge.mjs','expected.json','monitor.mjs','package.json','receipts.sql')):
                z.extract(info,OUT)
    optimize(OUT)
    # Preserve original handlers and named Durable Object exports.
    (OUT / "warm-worker.mjs").write_text("""import original from './worker.mjs';
export * from './worker.mjs';
export default {
  ...original,
  async scheduled(event, env, ctx) {
    ctx.waitUntil(Promise.allSettled(
      ['RECOVERED', 'PREVIEW'].map(async name => {
        try {
          await env[name].prepare('SELECT 1 AS warm').first();
        } catch (error) {
          console.warn('D1 warm probe failed:', name, String(error));
        }
      })
    ));
    // Exercise the actual application health route, without bypassing auth.
    ctx.waitUntil((async () => {
      try {
        const response = await original.fetch.call(original,
          new Request('https://kinkvault.online/api/health'), env, ctx);
        await response.arrayBuffer();
        if (!response.ok) console.warn('Backend warm health status:', response.status);
      } catch (error) {
        console.warn('Backend warm probe failed:', String(error));
      }
    })());
    if (typeof original.scheduled === 'function') {
      return original.scheduled.call(original, event, env, ctx);
    }
  }
};
""", encoding="utf-8")

def config(overlay):
    overlay=str(uuid.UUID(overlay))
    if overlay==BASE:raise RuntimeError("Overlay cannot be recovered database")
    return {
        "name":"kinkvault-cloud-preview","account_id":ACCOUNT,"main":"warm-worker.mjs",
        "compatibility_date":"2026-12-01","workers_dev":True,"preview_urls":False,
        "assets":{"directory":"./frontend/build","binding":"ASSETS","not_found_handling":"single-page-application","run_worker_first":True},
        "containers":[{"class_name":"Backend","image":"./backend/Dockerfile","instance_type":"standard-2","max_instances":1}],
        "durable_objects":{"bindings":[{"name":"BACKEND","class_name":"Backend"}]},
        "migrations":[{"tag":"v1","new_sqlite_classes":["Backend"]}],
        "d1_databases":[{"binding":"RECOVERED","database_name":"kinkvault-recovery-dec02","database_id":BASE},{"binding":"PREVIEW","database_name":"kinkvault-preview-edits-dec04","database_id":overlay}],
        "r2_buckets":[{"binding":"BUCKET","bucket_name":"kinkvault"}],
        "ai":{"binding":"AI"},"vectorize":[{"binding":"VECTORS","index_name":"kinkvault-ksi-bge-v1"}],
        "queues":{"producers":[{"binding":"JOBS","queue":"kinkvault-native-jobs"}],"consumers":[{"queue":"kinkvault-native-jobs","max_batch_size":1,"max_batch_timeout":5,"max_retries":5,"max_concurrency":1,"dead_letter_queue":"kinkvault-native-jobs-dead"}]},
        "triggers":{"crons":["*/5 * * * *"]},
        "vars":{"PREVIEW_URL":"https://kinkvault-cloud-preview.zoeschlucas.workers.dev","PUBLIC_APP_URL":"https://kinkvault.online","NATIVE_RELEASE":"1"},
        "routes":[{"pattern":"kinkvault.online","custom_domain":True}]
    }

def run(*args,cwd=OUT,env=None):
    subprocess.run(args,cwd=cwd,env=env,check=True)

def build():
    prepare()
    run("node","--check","worker.mjs")
    run("node","--check","warm-worker.mjs")
    run("npm","install","--no-audit","--no-fund")
    overlay=os.environ.get("KV_OVERLAY_D1_ID")
    if not overlay:
        env=dict(os.environ,CLOUDFLARE_ACCOUNT_ID=ACCOUNT)
        out=subprocess.check_output(["npx","wrangler","d1","list","--json"],cwd=OUT,env=env,text=True)
        rows=json.loads(out)
        ids={r["name"]:r.get("uuid") or r.get("id") for r in rows}
        if ids.get("kinkvault-recovery-dec02")!=BASE:raise RuntimeError("Recovered database identity mismatch")
        overlay=ids["kinkvault-preview-edits-dec04"]
    (OUT/"wrangler.json").write_text(json.dumps(config(overlay),indent=2))
    front=OUT/"frontend"
    run("npm","install","--legacy-peer-deps","--no-audit","--no-fund",cwd=front)
    env=dict(os.environ,REACT_APP_BACKEND_URL="",CI="false",GENERATE_SOURCEMAP="false",DISABLE_ESLINT_PLUGIN="true",NODE_OPTIONS="--max-old-space-size=4096")
    run("npm","run","build",cwd=front,env=env)
    if not (front/"build/index.html").is_file():raise RuntimeError("Frontend build missing")
    run(sys.executable,"-m","compileall","-q","backend")
    print("KinkVault cloud build prepared. Existing runtime secrets must remain on the Worker.")

if __name__=="__main__":
    if "--prepare-only" in sys.argv:prepare()
    else:build()
