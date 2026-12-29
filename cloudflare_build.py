"""Build the December 5 native release on Cloudflare, without a Windows host.

One-time: upload KinkVault-Cloud-Native-Production.zip to the branch root.
Build: python3 cloudflare_build.py
Deploy: sh .cloud-native/deploy.sh
That script runs wrangler deploy --keep-vars --message "$GIT_SHA".
Workers Builds currently calls `cd .cloud-native && npx wrangler deploy --keep-vars`.
Point the deploy command at deploy.sh so the version message carries the git SHA.
The GIT_SHA var and X-KinkVault-Revision header are in the generated config either way.
Never store application secrets in Git; keep existing Worker secrets.
"""
import hashlib, json, re, os, pathlib, shutil, subprocess, sys, uuid, zipfile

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

# Blue Vault phase 2: the native archive still supplies Admin.jsx and StartupGate.jsx,
# so their leftover cyan accents are recoloured here with the same mapping the repo uses.
_BV_CYAN = re.compile(r"#00e5ff|#00c9e0|#7fe9ff|rgba\(\s*0,\s*229,\s*255", re.I)


def _bv_rgba(rgb, a):
    return "rgb(%s_/_%.2f)" % (rgb, a)


def _bv_fix_line(line):
    if "Loader2" in line:
        line = re.sub(r"#00E5FF", "#0066FF", line, flags=re.I)
    line = re.sub(r"bg-\[#00E5FF\]((?: hover:bg-\[#00c9e0\])?) text-black",
                  lambda m: "bg-[#0066FF]" + (" hover:bg-[#0052D6]" if m.group(1) else "") + " text-white", line, flags=re.I)
    line = line.replace("hover:bg-[#00E5FF] hover:text-black", "hover:bg-[#0066FF] hover:text-white")
    line = line.replace("bg-gradient-to-r from-[#0066FF] to-[#00E5FF] bg-clip-text text-transparent", "text-[#6AA8FF]")
    line = re.sub(r"rgba\(0,\s?229,\s?255,\s?(0?\.\d+)\)", lambda m: "rgba(0,102,255,%s)" % m.group(1), line)
    line = re.sub(r"shadow-\[0_0_10px_#00E5FF\]", "shadow-[0_0_10px_var(--kv-primary)]", line, flags=re.I)

    def op(m):
        pre, a = m.group(1), int(m.group(3)) / 100
        prop = pre.split(":")[-1]
        if prop.startswith("text-"):
            return "%s[#6AA8FF]/%d" % (pre, int(m.group(3)))
        if prop.startswith(("bg-", "from-", "to-")):
            return "%s[%s]" % (pre, _bv_rgba("0_102_255", a))
        return "%s[%s]" % (pre, _bv_rgba("106_168_255", a))

    line = re.sub(r"((?:[a-z-]+:)*(?:bg|text|border|from|to|via)-)\[#(00e5ff|00c9e0)\]/(\d+)", op, line, flags=re.I)
    line = re.sub(r"hover:bg-\[#00c9e0\]", "hover:bg-[#0052D6]", line, flags=re.I)
    line = re.sub(r"hover:text-\[#00c9e0\]", "hover:text-[var(--kv-ice)]", line, flags=re.I)
    line = re.sub(r"((?:[a-z-]+:)*(?:text|accent|fill|stroke|caret|decoration)-)\[#(?:00e5ff|7fe9ff)\]",
                  lambda m: "%s[var(--kv-link)]" % m.group(1), line, flags=re.I)
    line = re.sub(r"(focus(?:-visible)?:border-)\[#00e5ff\]", lambda m: "%s[var(--kv-focus)]" % m.group(1), line, flags=re.I)
    line = re.sub(r"((?:[a-z-]+:)*border(?:-[a-z])?-)\[#00e5ff\]", lambda m: "%s[var(--kv-link)]" % m.group(1), line, flags=re.I)
    line = re.sub(r"((?:[a-z-]+:)*bg-)\[#00e5ff\]", lambda m: "%s[#0066FF]" % m.group(1), line, flags=re.I)
    # Startup/outage screen inline styles: label -> link blue, button -> primary with white text.
    line = line.replace("color:'#00e5ff',fontSize:13", "color:'#6AA8FF',fontSize:13")
    line = line.replace("background:'#00e5ff',color:'#09121b'", "background:'#0066FF',color:'#ffffff'")
    line = re.sub(r"#00E5FF", "#6AA8FF", line, flags=re.I)
    line = re.sub(r"#(00c9e0|7fe9ff)", "#6AA8FF", line, flags=re.I)
    return line


def blue_vault_cyan_cleanup(out):
    for rel in ("frontend/src/pages/Admin.jsx", "frontend/src/components/StartupGate.jsx"):
        path = out / rel
        lines = path.read_text(encoding="utf-8").split("\n")
        for i, line in enumerate(lines):
            if "PRESETS = [" in line:  # announcement colour presets stay selectable
                continue
            lines[i] = _bv_fix_line(line)
        path.write_text("\n".join(lines), encoding="utf-8")
    auth = out / "frontend/src/pages/Auth.jsx"
    text = auth.read_text(encoding="utf-8")
    old = '<Loader2 className="text-[#6AA8FF] animate-spin mx-auto mb-4" size={30} />'
    if old in text:
        auth.write_text(text.replace(old, old.replace("#6AA8FF", "#0066FF")), encoding="utf-8")


def blue_vault_shell(out):
    """Blue Vault theme: fonts, browser colour and sign-in styling. Classes only;
    the sign-in fields, handlers, Google sign-in and routes are unchanged."""
    replace_once(out / "frontend/public/index.html",
                 '<meta name="theme-color" content="#08090C" />',
                 '<meta name="theme-color" content="#0A1020" />')
    replace_once(out / "frontend/public/index.html",
                 '<link href="https://fonts.googleapis.com/css2?family=Inter:wght@600&display=swap" rel="stylesheet" />',
                 '<link href="https://fonts.googleapis.com/css2?family=Instrument+Serif:ital@0;1&family=Plus+Jakarta+Sans:ital,wght@0,400;0,500;0,600;0,700;0,800;1,500&display=swap" rel="stylesheet" />')
    auth = out / "frontend/src/pages/Auth.jsx"
    source = auth.read_text(encoding="utf-8")
    # Blue Vault sign-in styling now lives in the source (phase 2). Keep the old
    # swaps working for older checkouts; fail only if neither version is present.
    swaps = [
        ('    <div className="pointer-events-none absolute inset-0 opacity-[0.12] bg-cover bg-center" style={{ backgroundImage: "url(\'https://images.unsplash.com/photo-1654198340681-a2e0fc449f1b?crop=entropy&cs=srgb&fm=jpg&q=70&w=1200\')" }} />\n',
         ''),
        ('bg-gradient-to-r from-[#0066FF] to-[#00E5FF] bg-clip-text text-transparent',
         'text-[#6AA8FF]'),
        ('className="border border-white/10 bg-[#0A0A0A] p-8 rounded-2xl shadow-[0_30px_80px_-30px_rgba(0,0,0,1),inset_0_1px_0_rgba(255,255,255,0.05)]"',
         'className="kv-auth-panel p-8"'),
        ('const inputCls = "w-full bg-[#141414] border border-[#1C1C1F] text-white px-4 py-3 focus:outline-none focus:border-[#00E5FF] transition-colors placeholder:text-[#52525B] rounded-xl";',
         'const inputCls = "kv-input transition-colors";'),
        ('const btnCls = "w-full bg-[#00E5FF] text-black font-heading uppercase tracking-[0.2em] text-sm py-3.5 rounded-xl hover:bg-[#00c9e0] transition-colors disabled:opacity-50 flex items-center justify-center gap-2";',
         'const btnCls = "kv-button kv-button-primary w-full min-h-[52px] uppercase tracking-[0.14em] text-sm disabled:opacity-50";'),
        ('className="flex items-center justify-center gap-2 border border-[#1C1C1F] text-[#A1A1AA] hover:text-white hover:border-[#2A2A2E] transition-colors py-2.5 font-mono text-xs uppercase rounded-lg"',
         'className="kv-button w-full"'),
        ('border border-[#00E5FF] text-[#ff6666]',
         'border border-[#FF7B97] text-[#FF7B97]'),
        ('bg-[#00E5FF] text-black',
         'bg-[#0066FF] text-white'),
        ('hover:bg-[#00c9e0]',
         'hover:bg-[#0052D6]'),
        ('hover:text-[#00c9e0]',
         'hover:text-[#A9D3FF]'),
        ('bg-[#00E5FF]/15',
         'bg-[#0066FF]/20'),
        ('text-[#00E5FF]',
         'text-[#6AA8FF]'),
        ('text-[#A1A1AA]',
         'text-[#B9C6DC]'),
        ('text-[#52525B]',
         'text-[#8FA0BD]'),
        ('bg-[#1C1C1F]',
         'bg-[#4F6797]/40'),
    ]
    for old, new in swaps:
        if old in source:
            source = source.replace(old, new)
        elif new not in source:
            raise RuntimeError("Unexpected native sign-in source")
    auth.write_text(source, encoding="utf-8")

def optimize(out):
    # Keep the approved Loader2 spinner while /health retries through a cold boot.
    # Show the existing outage screen only after that window. No auth changes.
    replace_once(out / "frontend/src/components/StartupGate.jsx",
        """import { useEffect, useState } from 'react';
import api from '../lib/api';
import { isHealthy } from '../lib/responseGuard.mjs';
export default function StartupGate({ children }) {
  const [status, setStatus] = useState('checking');
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    let active = true, timer;
    const controller = new AbortController();
    const check = async () => {
      try {
        const result = await api.get('/health', { timeout: 8000, signal: controller.signal });
        if (!isHealthy(result)) throw new Error('Invalid health response');
        if (active) setStatus('ready');
      } catch {
        if (!active) return;
        setStatus('offline');
        timer = setTimeout(check, 10000);
      }
    };
    check();
    return () => { active = false; clearTimeout(timer); controller.abort(); };
  }, [retry]);
  if (status === 'ready') return children;
""",
        """import { useEffect, useState } from 'react';
import { Loader2 } from 'lucide-react';
import api from '../lib/api';
import { isHealthy } from '../lib/responseGuard.mjs';
const BOOT_WINDOW_MS = 90000;
export default function StartupGate({ children }) {
  const [status, setStatus] = useState('checking');
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    let active = true, timer;
    const controller = new AbortController();
    const started = Date.now();
    const delays = [2000, 4000, 8000, 8000];
    let attempt = 0;
    const check = async () => {
      try {
        const result = await api.get('/health', { timeout: 20000, signal: controller.signal });
        if (!isHealthy(result)) throw new Error('Invalid health response');
        if (active) setStatus('ready');
      } catch (error) {
        if (!active || error?.code === 'ERR_CANCELED' || error?.name === 'CanceledError') return;
        if (Date.now() - started >= BOOT_WINDOW_MS) {
          setStatus('offline');
          timer = setTimeout(check, 10000);
          return;
        }
        const delay = delays[Math.min(attempt, delays.length - 1)];
        attempt += 1;
        timer = setTimeout(check, delay);
      }
    };
    check();
    return () => { active = false; clearTimeout(timer); controller.abort(); };
  }, [retry]);
  if (status === 'ready') return children;
  if (status === 'checking') {
    return <main role="status" aria-live="polite" style={{minHeight:'100vh',display:'grid',placeItems:'center',background:'#0d121c'}}>
      <Loader2 className="animate-spin" color="#0066FF" size={40} aria-label="Connecting to KinkVault" />
    </main>;
  }
""")
    # Public, content-hashed CRA bundles contain no user-specific responses.
    # Keep HTML, API, media and every private preview asset non-cacheable.
    replace_once(out / "worker.mjs",
        "const r=await env.ASSETS.fetch(req);const out=new Response(r.body,r);for(const [k,v] of Object.entries(sec))out.headers.set(k,v);return out;",
        r"""const r=await env.ASSETS.fetch(req);const out=new Response(r.body,r);for(const [k,v] of Object.entries(sec))out.headers.set(k,v);
 const type=r.headers.get('Content-Type')||'';
 const hashed=/^\/static\/(?:js|css)\/[a-zA-Z0-9_.-]+\.[A-Za-z0-9_-]{8,64}(?:\.chunk)?\.(?:js|css)$/.test(path);
 const hashedFont=/^\/static\/fonts\/kv-[a-z0-9-]+\.[a-f0-9]{10}\.woff2$/.test(path);
 if(publicHost&&['GET','HEAD'].includes(req.method)&&r.status===200&&hashedFont&&/^font\/woff2\b|^application\/(?:font-woff2|octet-stream)\b/i.test(type)&&!r.headers.has('Set-Cookie')){
  out.headers.set('Cache-Control','public, max-age=31536000, immutable');
 }
 if(publicHost&&['GET','HEAD'].includes(req.method)&&r.status===200&&hashed&&((path.endsWith('.js')&&/^(?:application|text)\/(?:javascript|ecmascript)\b/i.test(type))||(path.endsWith('.css')&&/^text\/css\b/i.test(type)))&&!r.headers.has('Set-Cookie')){
  out.headers.set('Cache-Control','public, max-age=31536000, immutable');
 }
 return out;""")
    # Remove the account-agnostic media-detail prefetch cache from the archive
    # while retaining the production Axios timeout and response guard.
    api = out / "frontend/src/lib/api.js"
    api_source = api.read_text(encoding="utf-8")
    api.write_text(api_source[:api_source.index("const _prefetched")] +
                   api_source[api_source.index("export const avatarSrc"):], encoding="utf-8")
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
    # Read path only. legacy=True keeps the original scan for writes.
    replace_once(sql,
        "    def _read(self,db,q):\n        validate_filter(q)\n",
        """    def _read(self,db,q,legacy=False):
        if not legacy:
            try:
                from indexed_read import try_sql_read
                got=try_sql_read(self,db,q)
            except Exception:
                got=None
            if got is not None:
                return got
        validate_filter(q)
""")
    replace_once(sql,
        "            for old in self._read(db,q):",
        "            for old in self._read(db,q,legacy=True):")
    replace_once(sql,
        "            ds=self._read(db,q)\n            if sort:sorted_docs(ds,sort)\n",
        "            ds=self._read(db,q,legacy=True)\n            if sort:sorted_docs(ds,sort)\n")
    replace_once(sql,
        "            ds=self._read(db,q);ds=ds if many else ds[:1]\n",
        "            ds=self._read(db,q,legacy=True);ds=ds if many else ds[:1]\n")
    replace_once(sql,
        """    def count_documents(self,q,**kwargs):
        if kwargs:raise Unsupported('count options')
        return len(self._load(q))
""",
        """    def count_documents(self,q,**kwargs):
        if kwargs:raise Unsupported('count options')
        try:
            store=getattr(self,'store',None)
            if store is not None and hasattr(store,'ensure'):
                with store.lock:
                    store.ensure(self.name)
            from indexed_read import try_sql_count
            with self.store.connect() as db:
                got=try_sql_count(self,db,q)
        except Exception:
            got=None
        if got is not None:
            return got
        return len(self._load(q))
""")
    replace_once(sql,
        """    def distinct(self,k,q=None):
        out=[];seen=set()
        for d in self._load(q or {}):
""",
        """    def distinct(self,k,q=None):
        q=q or {}
        try:
            store=getattr(self,'store',None)
            if store is not None and hasattr(store,'ensure'):
                with store.lock:
                    store.ensure(self.name)
            from indexed_read import try_sql_distinct
            with self.store.connect() as db:
                got=try_sql_distinct(self,db,k,q)
        except Exception:
            got=None
        if got is not None:
            return got
        out=[];seen=set()
        for d in self._load(q):
""")
    replace_once(sql,
        """    def aggregate(self,pipeline,**kw):
        if kw:raise Unsupported('aggregate options')
        return Cursor(lambda:aggregate(self._load({}),pipeline,self.codec))
""",
        """    def aggregate(self,pipeline,**kw):
        if kw:raise Unsupported('aggregate options')
        def load():
            try:
                store=getattr(self,'store',None)
                if store is not None and hasattr(store,'ensure'):
                    with store.lock:
                        store.ensure(self.name)
                from indexed_read import try_sql_aggregate
                with self.store.connect() as db:
                    got=try_sql_aggregate(self,db,pipeline)
            except Exception:
                got=None
            if got is not None:
                return got
            return aggregate(self._load({}),pipeline,self.codec)
        return Cursor(load)
""")
    replace_once(sql,
        "        return Cursor(lambda:self._load(q or {}),projection)\n",
        """        cur=Cursor(lambda:self._load(q or {}),projection)
        cur.query=q or {}
        cur.collection=self
        return cur
""")
    replace_once(sql,
        """    def rows(self,length=None):
        ds=sorted_docs(self.loader(),self.s)[self.off:];ds=ds[:self.n] if self.n else ds
""",
        """    def rows(self,length=None):
        fast=None
        if getattr(self,'collection',None) is not None and getattr(self,'query',None) is not None:
            try:
                store=getattr(self.collection,'store',None)
                if store is not None and hasattr(store,'ensure'):
                    with store.lock:
                        store.ensure(self.collection.name)
                from indexed_read import try_sql_window
                with self.collection.store.connect() as db:
                    fast=try_sql_window(self.collection,db,self.query,self.s,self.off,self.n,length)
            except Exception:
                fast=None
        if fast is not None:
            return [project(d,self.projection) for d in fast]
        ds=sorted_docs(self.loader(),self.s)[self.off:];ds=ds[:self.n] if self.n else ds
""")
    replace_once(sql,
        """            db.execute('CREATE TABLE IF NOT EXISTS app_ttl (collection TEXT, field TEXT, seconds INTEGER, PRIMARY KEY(collection,field))')
""",
        """            db.execute('CREATE TABLE IF NOT EXISTS app_ttl (collection TEXT, field TEXT, seconds INTEGER, PRIMARY KEY(collection,field))')
            try:
                from indexed_read import ensure_snapshot_indexes
                ensure_snapshot_indexes(db)
            except Exception:
                pass
""")
    bridge = out / "bridge.mjs"
    # Keyset pages. Same rows and order as `? IS NULL OR document_id > ?`,
    # without the OR that keeps SQLite from range-scanning (collection, document_id).
    replace_once(bridge,
        "  const rows=(await env.RECOVERED.prepare(\"SELECT document_id AS id,payload,sha256,payload_bytes AS bytes FROM recovery_documents WHERE collection='notifications' AND json_extract(payload,'$.user_id')=? AND (? IS NULL OR document_id>?) ORDER BY document_id LIMIT 250\").bind(data.user_id,after,after).all()).results;",
        """  const noteSql=after===null
    ?"SELECT document_id AS id,payload,sha256,payload_bytes AS bytes FROM recovery_documents WHERE collection='notifications' AND json_extract(payload,'$.user_id')=? ORDER BY document_id LIMIT 250"
    :"SELECT document_id AS id,payload,sha256,payload_bytes AS bytes FROM recovery_documents WHERE collection='notifications' AND json_extract(payload,'$.user_id')=? AND document_id>? ORDER BY document_id LIMIT 250";
  const noteStmt=after===null?env.RECOVERED.prepare(noteSql).bind(data.user_id):env.RECOVERED.prepare(noteSql).bind(data.user_id,after);
  const rows=(await noteStmt.all()).results;""")
    replace_once(bridge,
        "   const rows=(await env.PREVIEW.prepare('SELECT document_id AS id,payload,deleted FROM preview_documents WHERE collection=? AND (? IS NULL OR document_id>?) ORDER BY document_id LIMIT 100').bind(c,after,after).all()).results;",
        """   const overlaySql=after===null
     ?'SELECT document_id AS id,payload,deleted FROM preview_documents WHERE collection=? ORDER BY document_id LIMIT 100'
     :'SELECT document_id AS id,payload,deleted FROM preview_documents WHERE collection=? AND document_id>? ORDER BY document_id LIMIT 100';
   const overlayStmt=after===null?env.PREVIEW.prepare(overlaySql).bind(c):env.PREVIEW.prepare(overlaySql).bind(c,after);
   const rows=(await overlayStmt.all()).results;""")
    replace_once(bridge,
        "  const rows=(await env.RECOVERED.prepare('SELECT document_id AS id,payload,sha256,payload_bytes AS bytes,chunk_count FROM recovery_documents WHERE collection=? AND (? IS NULL OR document_id>?) ORDER BY document_id LIMIT ?').bind(c,after,after,limit).all()).results;",
        """  const baseSql=after===null
    ?'SELECT document_id AS id,payload,sha256,payload_bytes AS bytes,chunk_count FROM recovery_documents WHERE collection=? ORDER BY document_id LIMIT ?'
    :'SELECT document_id AS id,payload,sha256,payload_bytes AS bytes,chunk_count FROM recovery_documents WHERE collection=? AND document_id>? ORDER BY document_id LIMIT ?';
  const baseStmt=after===null?env.RECOVERED.prepare(baseSql).bind(c,limit):env.RECOVERED.prepare(baseSql).bind(c,after,limit);
  const rows=(await baseStmt.all()).results;""")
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
        try:
            from indexed_read import try_sql_window
            store=getattr(self.collection,'store',None)
            if store is not None and hasattr(store,'ensure'):
                with store.lock:
                    store.ensure(self.collection.name)
            with self.collection.store.connect() as db:
                fast=try_sql_window(self.collection,self.query,self.s,self.off,self.n,length)
        except Exception:
            fast=None
        if fast is not None:
            return [project(d,self.projection) for d in fast]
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
    # Chromium is not on the health, auth, feed, or media path. The native
    # container does not prewarm a browser. Live Browser and the page crawler
    # still install it on first use via remote_browser._install_browser.
    replace_once(docker,
        "RUN pip install --no-cache-dir -r requirements-test.txt && python -m playwright install --with-deps chromium",
        "RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 && rm -rf /var/lib/apt/lists/*\nRUN pip install --no-cache-dir -r requirements-test.txt")
    browser = out / "backend/remote_browser.py"
    replace_once(browser,
        """    for target in ("chromium-headless-shell", "chromium"):
        try:
            logger.info(f"Installing Playwright browser '{target}' into {_BROWSERS_PATH} …")
            subprocess.run([sys.executable, "-m", "playwright", "install", target],
""",
        """    try:
        subprocess.run([sys.executable, "-m", "playwright", "install-deps", "chromium"],
                       check=False, timeout=900,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    except Exception as e:
        logger.error(f"playwright install-deps failed: {e}")
    for target in ("chromium-headless-shell", "chromium"):
        try:
            logger.info(f"Installing Playwright browser '{target}' into {_BROWSERS_PATH} …")
            subprocess.run([sys.executable, "-m", "playwright", "install", target],
""")
    # Readiness is the real /api/health route. It does not require a session.
    replace_once(out / "worker.mjs",
        " defaultPort=8080;\n sleepAfter='30m';\n",
        " defaultPort=8080;\n sleepAfter='30m';\n pingEndpoint='127.0.0.1/api/health';\n")
    replace_once(out / "worker.mjs",
        "export default {async fetch(req,env){",
        r"""const BOOT_BUDGET_MS=90000;
export async function proxyBackend(env,request,budgetMs=BOOT_BUDGET_MS){
 const backend=getContainer(env.BACKEND,'owner-preview');
 const started=Date.now();
 let lastError='container did not become ready';
 while(Date.now()-started<budgetMs){
  const remaining=budgetMs-(Date.now()-started);
  try{
   await backend.startAndWaitForPorts({ports:8080,cancellationOptions:{instanceGetTimeoutMS:Math.min(20000,remaining),portReadyTimeoutMS:remaining,waitInterval:500}});
   const response=await backend.fetch(request);
   if(response.status===500||response.status===503){
    const text=await response.clone().text();
    if(/Failed to start container|no Container instance|not listening|Container request aborted/i.test(text)){
     lastError=text.slice(0,300);
     try{await response.body?.cancel();}catch{}
     if(Date.now()-started>=budgetMs)break;
     await new Promise(resolve=>setTimeout(resolve,1000));
     continue;
    }
   }
   return response;
  }catch(error){
   lastError=error instanceof Error?error.message:String(error);
   if(Date.now()-started>=budgetMs)break;
   await new Promise(resolve=>setTimeout(resolve,1000));
  }
 }
 console.warn('Backend boot window exhausted:',lastError);
 throw new Error('backend boot exhausted');
}
export default {async fetch(req,env){""")
    replace_once(out / "worker.mjs",
        """   const r=await getContainer(env.BACKEND,'owner-preview').fetch(new Request(req,{headers:h}));
""",
        """   const r=await proxyBackend(env,new Request(req,{headers:h}));
""")
    _install_ksi(out)
    _install_sql_mirror(out)
    _install_sql_feed(out)
    _install_read_diagnostics(out)
    _install_sql_shadow(out)
    _install_mongodb(out)

def _install_mongodb(out):
    server = out / "backend/server.py"
    replace_once(server,
        "if os.environ.get('KV_CLOUD_PREVIEW') == '1':\n    from remote_store import RemoteStore",
        """database_backend = os.environ.get('KV_DATABASE_BACKEND', 'd1')
if database_backend == 'mongo':
    from motor.motor_asyncio import AsyncIOMotorClient
    from pymongo import MongoClient

    mongo_url = os.environ['MONGO_URL']
    mongo_database = os.environ['DB_NAME']
    if not mongo_url or not mongo_database:
        raise RuntimeError('MongoDB requires MONGO_URL and DB_NAME')
    client = AsyncIOMotorClient(mongo_url, serverSelectionTimeoutMS=5000, tz_aware=True)
    sync_client = MongoClient(mongo_url, serverSelectionTimeoutMS=5000, tz_aware=True)
    db = client[mongo_database]
    store = None
elif database_backend != 'd1':
    raise RuntimeError('Unsupported database backend')
elif os.environ.get('KV_CLOUD_PREVIEW') == '1':
    from remote_store import RemoteStore""")
    replace_once(server, "db = AsyncDB(store)\nclient = store",
        "if database_backend == 'd1':\n    db = AsyncDB(store)\n    client = store")
    replace_once(server, "def sync_db():\n    return store",
        "def sync_db():\n    return sync_client[mongo_database] if database_backend == 'mongo' else store")
    replace_once(server,
        '    if os.environ.get("KV_CLOUD_PREVIEW") == "1":\n        shadow_status',
        '    if database_backend == "d1" and os.environ.get("KV_CLOUD_PREVIEW") == "1":\n        shadow_status')
    replace_once(server, '    result = await db.command("ping")\n',
        '''    result = await db.command("ping")
    response.headers["X-KinkVault-Database"] = database_backend
    if database_backend == "d1" and os.environ.get("KV_CLOUD_PREVIEW") == "1":
        response.headers["X-KinkVault-Atlas"] = schedule_atlas_readiness()
''')
    replace_once(server, '@app.on_event("startup")\nasync def native_startup():',
        '''atlas_readiness = "pending"
atlas_checked_at = float("-inf")
atlas_readiness_task = None


def check_atlas_readiness():
    from pymongo import MongoClient
    from pymongo.errors import ConfigurationError, InvalidURI, OperationFailure, PyMongoError

    uri = os.environ.get("MONGO_URL")
    name = os.environ.get("DB_NAME")
    if not uri or not name:
        return "missing-config"
    try:
        with MongoClient(uri, connect=False, serverSelectionTimeoutMS=5000,
                         connectTimeoutMS=3000, timeoutMS=5000) as probe:
            target = probe[name]
            target.command("ping")
            for collection in (target.users, target.media):
                if collection.find_one({}, {"_id": 1}) is None:
                    return "missing-data"
    except (ConfigurationError, InvalidURI, ValueError):
        return "invalid-config-or-dns"
    except OperationFailure as error:
        return "auth-failed" if error.code in (13, 18, 8000) else "operation-failed"
    except PyMongoError:
        return "network-or-driver-error"
    return "ready"


async def run_atlas_readiness():
    global atlas_readiness, atlas_checked_at
    atlas_readiness = await asyncio.to_thread(check_atlas_readiness)
    atlas_checked_at = asyncio.get_running_loop().time()
    logger.info("KinkVault Atlas readiness: %s", atlas_readiness)


def schedule_atlas_readiness():
    global atlas_readiness_task
    if asyncio.get_running_loop().time() - atlas_checked_at < 60:
        return atlas_readiness
    if atlas_readiness_task is None or atlas_readiness_task.done():
        atlas_readiness_task = asyncio.create_task(run_atlas_readiness())
    return "pending"


@app.on_event("startup")
async def native_startup():
    if os.environ.get("KV_PROCESSOR_ROLE", "web") != "web":
        # Load process-local configuration without running shared maintenance.
        await _load_ai_overrides()
        init_storage()
        return
    if database_backend == "d1" and os.environ.get("KV_CLOUD_PREVIEW") == "1":
        schedule_atlas_readiness()''')
    replace_once(server, "    client.close()\n",
        "    client.close()\n    if database_backend == 'mongo':\n        sync_client.close()\n")
    replace_once(server, "        await run_in_threadpool(_refresh_legacy_embeddings)",
        "        if database_backend == 'd1':\n            await run_in_threadpool(_refresh_legacy_embeddings)")
    replace_once(out / "backend/requirements-test.txt", "pymongo>=4,<5\n",
        "pymongo>=4,<5\nmotor>=3.7.1,<4\n")
    # Security floors (Dec 16 2026): keep the container on patched releases.
    replace_once(out / "backend/requirements-test.txt", "Pillow>=10,<13\n", "Pillow>=13.0.0,<14\n")
    replace_once(out / "backend/requirements-test.txt", "fastapi>=0.110,<1\n", "fastapi>=0.110,<1\nstarlette>=1.3.1\n")
    with (out / "backend/requirements-test.txt").open("a", encoding="utf-8") as fh:
        fh.write("PyJWT>=2.15.0,<3\naiohttp>=3.14.5\nurllib3>=2.8.0\nrequests>=2.34.2\ncryptography>=50.0.0\n")
    replace_once(out / "worker.mjs", "KV_CLOUD_PREVIEW:'1',",
        "KV_CLOUD_PREVIEW:'1',KV_DISTRIBUTED_JOBS:env.KV_DISTRIBUTED_JOBS||'0',KV_JOB_QUERY_INDEXES:env.KV_JOB_QUERY_INDEXES||'0',KV_DATABASE_BACKEND:env.KV_DATABASE_BACKEND||'d1',MONGO_URL:env.MONGO_URL||'',DB_NAME:env.DB_NAME||'',")

def _install_sql_shadow(out):
    replace_once(out / "worker.mjs",
        "SQL_FEED_DIRECT:env.SQL_FEED_DIRECT||'',KV_BRIDGE_URL:",
        "SQL_FEED_DIRECT:env.SQL_FEED_DIRECT||'',SQL_SHADOW_COLLECTIONS:env.SQL_SHADOW_COLLECTIONS||'',KV_BRIDGE_URL:")
    replace_once(out / "bridge.mjs",
        " if(path==='feed-candidates')",
        """ if(path==='sql-shadow-site-settings'){
  const result=await env.SQL.prepare('SELECT id, body_json FROM site_settings ORDER BY id LIMIT 101').all();
  return json({rows:result.results});
 }
 if(path==='sql-shadow-result'){
  const {checked,mismatches,errors}=data;
  if(!Number.isInteger(checked)||checked<0||checked>200||
     !Number.isInteger(mismatches)||mismatches<0||mismatches>checked||![0,1].includes(errors)){
   return json({error:'invalid shadow counters'},400);
  }
  console.info('KinkVault SQL shadow',JSON.stringify({collection:'site_settings',checked,mismatches,errors}));
  return json({ok:true});
 }
 if(path==='feed-candidates')""")
    replace_once(out / "backend/remote_store.py",
        "        self.load_mode={}",
        """        self.load_mode={}
        from sql_shadow import SiteSettingsShadow
        self.site_settings_shadow=SiteSettingsShadow(self)""")
    replace_once(out / "backend/remote_store.py",
        "timeout=(2,5) if action.startswith('feed-') else (15,120)",
        "timeout=(2,5) if action.startswith(('feed-', 'sql-shadow-')) else (15,120)")
    replace_once(out / "backend/remote_store.py",
        """            self.store.ensure(self.name)
            return super()._load(q)""",
        """            self.store.ensure(self.name)
            if self.name=='site_settings' and self.store.load_mode.get(self.name)=='json':
                try:
                    self.store.site_settings_shadow.maybe_start()
                except Exception:
                    pass
            return super()._load(q)""")
    replace_once(out / "backend/remote_store.py",
        "        if prior is not None and revision > prior:",
        "        if self.load_mode.get(c)=='json' and prior is not None and revision > prior:")
    replace_once(out / "backend/server.py",
        """async def health():
    result = await db.command("ping")
""",
        """async def health(response: StarletteResponse):
    result = await db.command("ping")
    if os.environ.get("KV_CLOUD_PREVIEW") == "1":
        shadow_status = store.site_settings_shadow.status()
        response.headers["Server-Timing"] = f'site-settings-shadow;desc="{shadow_status}"'
""")
    shutil.copy(ROOT / "cloudflare" / "sql_shadow.py", out / "backend" / "sql_shadow.py")


def _install_sql_feed(out):
    replace_once(out / "worker.mjs",
        "SQL_READ_COLLECTIONS:env.SQL_READ_COLLECTIONS||'',KV_BRIDGE_URL:",
        "SQL_READ_COLLECTIONS:env.SQL_READ_COLLECTIONS||'',SQL_FEED_DIRECT:env.SQL_FEED_DIRECT||'',KV_BRIDGE_URL:")
    replace_once(out / "bridge.mjs",
        "import {applySqlRead} from './sql-read.mjs';",
        """import {applySqlRead} from './sql-read.mjs';
import {applyFeedCandidates, applyFeedTaste, applyFeedDocuments} from './sql-feed.mjs';""")
    replace_once(out / "bridge.mjs",
        " if(path==='ai-license'){",
        """ if(path==='feed-candidates')return json(await applyFeedCandidates(env,data));
 if(path==='feed-taste')return json(await applyFeedTaste(env,data));
 if(path==='feed-documents')return json(await applyFeedDocuments(env,data,async row=>{
  if(typeof row.payload!=='string'||encoder.encode(row.payload).length!==row.bytes||await hash(row.payload)!==row.sha256)throw Error('recovery integrity');
 }));
 if(path==='ai-license'){""")
    replace_once(out / "backend/remote_store.py",
        "timeout=(15,120),allow_redirects=False)",
        "timeout=(2,5) if action.startswith('feed-') else (15,120),allow_redirects=False)")
    server = out / "backend/server.py"
    replace_once(server,
        "async def _feed_rank(cu, exclude_ids, limit, extra_query):",
        """async def _feed_rank(cu, exclude_ids, limit, extra_query):
    from sql_feed import DirectFeed, FeedUnavailable, enabled
    if enabled() and hasattr(store, 'bridge'):
        try:
            return await _rank_feed(cu, exclude_ids, limit, extra_query, DirectFeed(store))
        except FeedUnavailable:
            logger.warning('Direct feed read failed; using the compatibility path')
    return await _rank_feed(cu, exclude_ids, limit, extra_query)


async def _rank_feed(cu, exclude_ids, limit, extra_query, direct=None):""")
    replace_once(server,
        """    pool = await _candidate_pool(query, cap=1500)
    if not pool:
        return []
""",
        """    if direct is None:
        pool = await _candidate_pool(query, cap=1500)
        if not pool:
            return []
""")
    replace_once(server,
        '            liked_media = await db.media.find({"_id": {"$in": lids}}).to_list(300)',
        """            if direct is None:
                liked_media = await db.media.find({"_id": {"$in": lids}}).to_list(300)
            else:
                liked_media = await run_in_threadpool(direct.liked_media, lids)""")
    replace_once(server,
        """    now = datetime.now(timezone.utc)
    scored = []
    for m in pool:
        views = m.get("views", 0) or 0""",
        """    if direct is not None:
        pool = await run_in_threadpool(direct.candidates, query, tag_weights)
        if not pool:
            return []
    now = datetime.now(timezone.utc)
    scored = []
    for m in pool:
        views = m.get("views", 0) or 0""")
    replace_once(server,
        """    return _diversify(head, limit)

@api_router.get("/feed")""",
        """    ranked = _diversify(head, limit)
    if direct is not None:
        return await run_in_threadpool(direct.documents, ranked, query)
    return ranked

@api_router.get("/feed")""")
    shutil.copy(ROOT / "cloudflare" / "sql_feed.py", out / "backend" / "sql_feed.py")
    shutil.copy(ROOT / "cloudflare" / "sql-feed.mjs", out / "sql-feed.mjs")


def _install_read_diagnostics(out):
    replace_once(out / "backend/server.py",
        """    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
""",
        """    try:
        response = await call_next(request)
    except Exception as error:
        if request.method != "GET" or path not in {
            "/api/feed", "/api/media", "/api/announcement", "/api/site-theme", "/api/tags/popular"
        }:
            raise
        import re
        import traceback
        frames = [
            f"{module}:{frame.f_code.co_name}:{line}"
            for frame, line in traceback.walk_tb(error.__traceback__)
            if (module := frame.f_globals.get("__name__")) in {
                "server", "remote_store", "sql_compat", "sql_read", "indexed_read", "hot_sql"
            } and frame.f_code.co_name.isidentifier() and frame.f_code.co_name.isascii()
        ]
        kind = type(error).__name__
        marker = kind if kind.isascii() and kind.isidentifier() else "Exception"
        if type(error) is RuntimeError and error.args and isinstance(error.args[0], str):
            bridge = re.fullmatch(r"D1 bridge (health|revision|base|overlay|sql-read) HTTP ([0-9]{3})", error.args[0])
            if bridge:
                marker += f" {bridge[1]}:{bridge[2]}"
        marker = " ".join([marker, *frames[-3:]])
        return StarletteResponse("Internal Server Error", status_code=500, media_type="text/plain",
                                 headers={"X-KV-Internal-Read-Error": marker})
    response.headers["X-Content-Type-Options"] = "nosniff"
""")
    replace_once(out / "worker.mjs",
        "const out=new Response(r.body,r);for(const [k,v] of Object.entries(sec))out.headers.set(k,v);return out;",
        """const out=new Response(r.body,r);
   const diagnostic=out.headers.get('X-KV-Internal-Read-Error');
   out.headers.delete('X-KV-Internal-Read-Error');
   if(env.KV_READ_DIAGNOSTICS!=='off'&&r.status===500&&
      ['/api/feed','/api/media','/api/announcement','/api/site-theme','/api/tags/popular'].includes(path)&&
      diagnostic&&/^[A-Za-z0-9_ :-]{1,400}$/.test(diagnostic)){
    console.error('KinkVault backend read failed',path,diagnostic);
   }
   for(const [k,v] of Object.entries(sec))out.headers.set(k,v);return out;""")



def _install_sql_mirror(out):
    # Dual-write stays out of wrangler vars (production sets that itself).
    # SQL_READ_COLLECTIONS is set to media in the generated config. An empty
    # container value, or off, keeps the JSON snapshot for every collection.
    replace_once(out / "worker.mjs",
        "KSI_IMAGE_UNDERSTANDING:env.KSI_IMAGE_UNDERSTANDING||'0',KV_BRIDGE_URL:",
        "KSI_IMAGE_UNDERSTANDING:env.KSI_IMAGE_UNDERSTANDING||'0',SQL_DUAL_WRITE:env.SQL_DUAL_WRITE||'',SQL_READ_COLLECTIONS:env.SQL_READ_COLLECTIONS||'',KV_BRIDGE_URL:")
    replace_once(out / "bridge.mjs",
        "import expected from './expected.json' with {type:'json'};",
        "import expected from './expected.json' with {type:'json'};\nimport {applyMirror} from './sql-mirror.mjs';\nimport {applySqlRead} from './sql-read.mjs';")
    replace_once(out / "bridge.mjs",
        " const data=await req.json();const c=data.collection;\n",
        """ const data=await req.json();const c=data.collection;
 if(path==='sql-mirror'){
  try{await applyMirror(env,data);return json({ok:true});}
  catch{return json({ok:false},500);}
 }
 if(path==='sql-read'){
  try{return json(await applySqlRead(env,data));}
  catch{return json({error:'sql-read'},500);}
 }
""")
    replace_once(out / "backend/remote_store.py",
        "        self.bridge=bridge or Bridge();self.loaded={}",
        """        self.bridge=bridge or Bridge();self.loaded={}
        self.load_mode={}""")
    replace_once(out / "backend/remote_store.py",
        """    def ensure(self,c):
        revision=self.revision(c)
        if self.loaded.get(c)==revision:return
        prior=self.loaded.pop(c,None)
""",
        """    def ensure(self,c):
        revision=self.revision(c)
        from sql_read import read_enabled
        sql_on=read_enabled(c)
        if self.loaded.get(c)==revision and self.load_mode.get(c)==('sql' if sql_on else 'json'):return
        if sql_on:
            self._ensure_from_sql(c,revision)
            return
        prior=self.loaded.pop(c,None)
""")
    replace_once(out / "backend/remote_store.py",
        """            self.loaded[c]=revision
            return
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE');db.execute('DELETE FROM kv_snapshot_documents WHERE collection=?',(c,))
""",
        """            self.loaded[c]=revision
            self.load_mode[c]='json'
            return
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE');db.execute('DELETE FROM kv_snapshot_documents WHERE collection=?',(c,))
""")
    replace_once(out / "backend/remote_store.py",
        """            db.execute('INSERT OR REPLACE INTO kv_snapshot_collections VALUES (?,?)',(c,count))
        self.loaded[c]=revision
""",
        """            db.execute('INSERT OR REPLACE INTO kv_snapshot_collections VALUES (?,?)',(c,count))
        self.loaded[c]=revision
        self.load_mode[c]='json'
""")
    replace_once(out / "backend/remote_store.py",
        """        self.loaded[c]=revision
        self.load_mode[c]='json'

from sql_compat import Cursor, project, matches, validate_filter
""",
        """        self.loaded[c]=revision
        self.load_mode[c]='json'

    def _ensure_from_sql(self,c,revision):
        from sql_read import payloads_from_page
        self.loaded.pop(c,None)
        self.load_mode.pop(c,None)
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE');db.execute('DELETE FROM kv_snapshot_documents WHERE collection=?',(c,))
            count=0;after=None
            while True:
                page=self.bridge.call('sql-read',{'collection':c,'after':after,'limit':50})
                rows=payloads_from_page(page,c)
                if not rows:break
                for row in rows:
                    payload=row['payload']
                    if self.codec.dumps(self.codec.loads(payload)['_id'])!=row['id']:raise RuntimeError('SQL document ID mismatch')
                    db.execute('INSERT INTO kv_snapshot_documents VALUES (?,?,?)',(c,row['id'],payload));count+=1
                after=rows[-1]['id']
            if self.revision(c)!=revision:raise RuntimeError('Preview changed while reading; retry')
            db.execute('INSERT OR REPLACE INTO kv_snapshot_collections VALUES (?,?)',(c,count))
        self.loaded[c]=revision
        self.load_mode[c]='sql'

from sql_compat import Cursor, project, matches, validate_filter
""")
    replace_once(out / "backend/remote_store.py",
        """                        for batch in batches:
                            response=self.store.bridge.call('commit',{'collection':self.name,'revision':self.store.loaded[self.name],'operation':uuid.uuid4().hex,'changes':batch})
                            if response['revision']!=self.store.loaded[self.name]+1:raise RuntimeError('Unexpected revision')
                            self.store.loaded[self.name]=response['revision']
""",
        """                        for batch in batches:
                            operation=uuid.uuid4().hex
                            response=self.store.bridge.call('commit',{'collection':self.name,'revision':self.store.loaded[self.name],'operation':operation,'changes':batch})
                            if response['revision']!=self.store.loaded[self.name]+1:raise RuntimeError('Unexpected revision')
                            self.store.loaded[self.name]=response['revision']
                            try:
                                from sql_mirror import schedule
                                schedule(self.name,operation,batch)
                            except Exception:
                                import logging
                                logging.getLogger('sql_mirror').warning('sql mirror schedule failed collection=%s',self.name)
""")


def _install_ksi(out):
    import importlib.util
    spec = importlib.util.spec_from_file_location("kinkvault_ksi_install", ROOT / "cloudflare" / "ksi_install.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.install(out, replace_once, ROOT)


def perf_shell(out):
    """KV-002 mobile performance: self-hosted fonts (no render-blocking Google CSS), analytics loaded
    after the page is interactive, and route-level code splitting. No visual or auth change."""
    html = out / "frontend/public/index.html"
    text = html.read_text(encoding="utf-8")
    # WD-KV-09 (Dec 16 2026): allow pinch zoom. The ZIP index.html disables it; repo index.html is not copied.
    text = text.replace(", maximum-scale=1, user-scalable=no, viewport-fit=cover", ", viewport-fit=cover")
    html.write_text(text, encoding="utf-8")
    text = html.read_text(encoding="utf-8")
    zoom_js = out / "frontend/src/index.js"
    if zoom_js.is_file():
        js = zoom_js.read_text(encoding="utf-8")
        start = js.find("// Block pinch-to-zoom")
        if start != -1:
            end = js.find("{ passive: false },", start)
            end = js.find(");", end) + 2
            js = js[:start] + "// Pinch-to-zoom allowed (WD-KV-09).\n" + js[end:]
            zoom_js.write_text(js, encoding="utf-8")
    fonts_css = (ROOT / "frontend/fonts.css").read_text(encoding="utf-8").strip()
    for filename in ("privacy.html", "data-deletion.html", "policy.css"):
        shutil.copyfile(ROOT / "frontend/public" / filename, out / "frontend/public" / filename)
    fonts_dir = ROOT / "frontend/public/static/fonts"
    shutil.copytree(fonts_dir, out / "frontend/public/static/fonts", dirs_exist_ok=True)
    # Mockup hero art (Dec 16 2026 redesign): served as static files from /heroes/.
    shutil.copytree(ROOT / "frontend/public/heroes", out / "frontend/public/heroes", dirs_exist_ok=True)
    preload = "".join(
        '<link rel="preload" as="font" type="font/woff2" crossorigin href="/static/fonts/%s" />\n        ' % f.name
        for f in sorted(fonts_dir.glob("*.woff2"))
        if f.name.endswith("-normal-latin." + f.name.split(".")[-2] + ".woff2") or "-normal-latin." in f.name)
    text, n = re.subn(r'<link href="https://fonts\.googleapis\.com/css2[^>]*/>', lambda m: preload + "<style>" + fonts_css + "</style>", text)
    if n != 1:
        raise RuntimeError("Google Fonts link not found in index.html")
    for host in ("https://fonts.googleapis.com", "https://fonts.gstatic.com"):
        text = re.sub(r'\s*<link rel="preconnect" href="%s"[^>]*/>' % re.escape(host), "", text)
    # Third-party trackers are removed outright (owner decision): the PostHog snippet that came with the
    # Emergent template, and Emergent's builder script if the archive ever carries it. Fail loudly on return.
    text, n = re.subn(r"<script>\s*!\(function \(t, e\) \{.*?posthog\.init\(.*?\}\);\s*<\/script>", "", text, flags=re.S)
    if n != 1:
        raise RuntimeError("PostHog snippet not found in index.html")
    text = re.sub(r'\s*<script[^>]*src="https://assets\.emergent\.sh/[^"]*"[^>]*><\/script>', "", text)
    for banned in ("posthog", "emergent.sh", "emergent-main"):
        if banned in text.lower():
            raise RuntimeError("Third-party tracker still present in index.html: " + banned)
    # Start the health probe while the bundle downloads; StartupGate uses it for its first check only.
    early = ("<script>try{window.__kvHealth=fetch('/api/health',{credentials:'same-origin',cache:'no-store'})"
             ".then(function(r){return r.ok?r.json():null}).catch(function(){return null})}catch(e){}<" + "/script>\n        ")
    text, n = re.subn(r"(<title>)", lambda m: early + m.group(1), text, count=1)
    if n != 1:
        raise RuntimeError("title tag not found in index.html")
    html.write_text(text, encoding="utf-8")
    gate = out / "frontend/src/components/StartupGate.jsx"
    replace_once(gate, "    const check = async () => {\n      try {\n        const result = await api.get('/health',",
        "    const check = async () => {\n      try {\n"
        "        const early = window.__kvHealth; window.__kvHealth = null;\n"
        "        if (early) { const body = await early; if (active && body && body.ok === true) { setStatus('ready'); return; } }\n"
        "        const result = await api.get('/health',")



def perf_routes(out):
    """Route-level code splitting. Runs last so every installer that edits App.js has finished."""
    app = out / "frontend/src/App.js"
    src = app.read_text(encoding="utf-8")
    pages = re.findall(r'^import (\w+) from "@/pages/(\w+)";\n', src, re.M)
    lazy_names = []
    for name, page in pages:
        if page == "Feed":
            continue
        src = src.replace('import %s from "@/pages/%s";\n' % (name, page), "const %s = lazyPage(() => import(\"@/pages/%s\"));\n" % (name, page), 1)
        lazy_names.append(name)
    if len(lazy_names) < 20 or "Admin" not in lazy_names:
        raise RuntimeError("Unexpected App.js page imports")
    helper = """import { lazy, Suspense } from "react";
import { Loader2 } from "lucide-react";

// A stale tab can ask for a chunk that a newer deploy replaced: reload once to pick up the new build.
const lazyPage = (load) => lazy(() => load().then((m) => { try { sessionStorage.removeItem("kv_chunk_reload"); } catch {} return m; }).catch((error) => {
  let seen = true;
  try { seen = sessionStorage.getItem("kv_chunk_reload") === "1"; sessionStorage.setItem("kv_chunk_reload", "1"); } catch {}
  if (seen) throw error;
  window.location.reload();
  return new Promise(() => {});
}));
const RouteSpinner = () => <div className="flex justify-center py-32" role="status"><Loader2 className="animate-spin text-[#0066FF]" size={30} aria-label="Loading" /></div>;
"""
    # keep the stylesheet import first; hoisted helpers go after the import block
    # imports are hoisted, so the helper only has to precede the first lazy const
    at = src.index("const " + lazy_names[0] + " = lazyPage(")
    src = src[:at] + helper + src[at:]
    if src.count("<Routes>") != 2 or src.count("</Routes>") != 2:
        raise RuntimeError("Unexpected App.js routes")
    src = src.replace("<Routes>", "<Suspense fallback={<RouteSpinner />}><Routes>").replace("</Routes>", "</Routes></Suspense>")
    app.write_text(src, encoding="utf-8")

def prepare(mongo_only=False):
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
    for component in (
        "frontend/src/index.css",
        "frontend/src/components/AgeGate.jsx",
        "frontend/src/components/CommentThread.jsx",
        "frontend/src/components/ActivityStatus.jsx",
        "frontend/src/components/PushControls.jsx",
        "frontend/src/components/VerifiedSpotlight.jsx",
        "frontend/src/pages/Members.jsx",
        "frontend/src/components/ArchiveParts.jsx",
        "frontend/src/pages/Archive.jsx",
        "frontend/src/components/community.css",
        "frontend/src/lib/useFitHeight.js",
        "frontend/src/components/editorial-leather.webp",
        # Neon Vault redesign (Dec 16 2026): shared UI primitives and the design layer Layout.jsx imports.
        "frontend/src/components/kv-ui.jsx",
        "frontend/src/components/neon-vault.css",
        # Bulk delete select mode (Dec 16 2026).
        "frontend/src/components/BulkSelect.jsx",
        "frontend/src/components/Layout.jsx",
        "frontend/src/components/MediaCard.jsx",
        "frontend/src/components/PostCard.jsx",
        "frontend/src/components/SearchBox.jsx",
        "frontend/src/pages/Feed.jsx",
        "frontend/src/pages/MediaDetail.jsx",
        "frontend/src/components/VisionDiagnostic.jsx",
        "frontend/src/components/UntitledBackfill.jsx",
        "frontend/src/components/PixelatedCleanup.jsx",
        "frontend/src/lib/visionStatus.js",
        "frontend/src/components/SiteTheme.jsx",
        "frontend/src/components/FeedFYP.jsx",
        "frontend/src/pages/Profile.jsx",
        "frontend/src/pages/Explore.jsx",
        "frontend/src/pages/Saved.jsx",
        "frontend/src/pages/ForYou.jsx",
        "frontend/src/pages/AiSearch.jsx",
        "frontend/src/pages/ConceptPage.jsx",
        # Studios directory and studio pages; routes are added by cloudflare/studio_directory.py.
        "frontend/src/pages/Studios.jsx",
        "frontend/src/pages/StudioPage.jsx",
        # Blue Vault phase 2: older pages whose archive copy matched the repo.
        "frontend/src/components/AnnouncementBar.jsx",
        "frontend/src/components/ConnectionGuard.jsx",
        "frontend/src/components/ConnectionsModal.jsx",
        "frontend/src/components/DonorBadge.jsx",
        "frontend/src/components/DownloadButton.jsx",
        "frontend/src/components/MediaCarousel.jsx",
        "frontend/src/components/NotificationBell.jsx",
        "frontend/src/components/ScheduleControl.jsx",
        "frontend/src/components/StoryCard.jsx",
        "frontend/src/components/ThemeEditor.jsx",
        "frontend/src/pages/About.jsx",
        "frontend/src/pages/Donate.jsx",
        "frontend/src/pages/Support.jsx",
        "frontend/src/pages/OAuthCallback.jsx",
        "frontend/src/components/AdminNav.jsx",
        "frontend/src/pages/Chat.jsx",
        "frontend/src/pages/Concepts.jsx",
        "frontend/src/pages/SeedrImport.jsx",
        "frontend/src/pages/Stories.jsx",
        "frontend/src/pages/KinkHistory.jsx",
        "frontend/src/pages/kinkHistoryStories.mjs",
        "frontend/src/pages/StoryReader.jsx",
        "frontend/src/pages/StoryReview.jsx",
        "frontend/src/pages/StoryUpload.jsx",
        "frontend/src/pages/Upload.jsx",
    ):
        shutil.copyfile(ROOT / component, OUT / component)
    replace_once(OUT / "frontend/src/App.js",
                 'import Stories from "@/pages/Stories";',
                 'import Stories from "@/pages/Stories";\nimport KinkHistory from "@/pages/KinkHistory";')
    replace_once(OUT / "frontend/src/App.js", '        <Route path="/stories" element={<Stories />} />',
                 '        <Route path="/kink-history" element={<KinkHistory />} />\n'
                 '        <Route path="/stories" element={<Stories />} />')
    replace_once(OUT / "frontend/src/App.js",
                 'import Stories from "@/pages/Stories";',
                 'import Stories from "@/pages/Stories";\nimport Support from "@/pages/Support";')
    replace_once(OUT / "frontend/src/App.js", '        <Route path="/stories" element={<Stories />} />',
                 '        <Route path="/support" element={<Support />} />\n'
                 '        <Route path="/donate" element={<Support />} />\n'
                 '        <Route path="/stories" element={<Stories />} />')
    shutil.copytree(ROOT / "frontend/public/history-media",
                    OUT / "frontend/public/history-media", dirs_exist_ok=True)
    blue_vault_shell(OUT)
    blue_vault_cyan_cleanup(OUT)
    perf_shell(OUT)
    # Outage screen copy (owner request t231u). Label, layout, Try again and auto-retry unchanged.
    gate = OUT / "frontend/src/components/StartupGate.jsx"
    replace_once(gate, "'Backend temporarily unavailable'", '"We\'re a little TIED up right now"')
    replace_once(gate, "'The frontend is online, but the application API is not ready. This page will retry automatically.'",
                 "'Give us a few moments to work out the KINKS. This page will retry automatically.'")
    admin = OUT / "frontend/src/pages/Admin.jsx"
    admin_text = admin.read_text(encoding="utf-8")
    admin_text = admin_text.replace('retryRound: data.retry_round', 'progressState: data.progress_state, dispatchReason: data.dispatch_reason, retryRound: data.retry_round', 1)
    admin_text = admin_text.replace('{retryLabel(p) &&', '{p.progressState && <p role="status" className="text-[11px] text-[#A1A1AA] mb-1.5">{({queued: "Queued", starting_processor: "Starting processor", waiting_for_resources: "Waiting for resources", processing: "Processing", running: "Processing", retrying: "Waiting to retry", interrupted: "Interrupted", failed: "Dispatch failed", completed: "Completed", stopped: "Stopped"})[p.progressState] || p.progressState}{p.dispatchReason ? ` · ${p.dispatchReason}` : ""}</p>}{retryLabel(p) &&', 1)
    admin_text = admin_text.replace('<main className="flex-1 min-w-0">', '<main className={`kv-admin-workspace kv-admin-${tab} flex-1 min-w-0`}>', 1)
    admin_text = admin_text.replace('className="max-w-[1600px] mx-auto', 'className="kv-admin-redesign max-w-[1600px] mx-auto', 1)
    auth_page = OUT / "frontend/src/pages/Auth.jsx"
    auth_source = auth_page.read_text(encoding="utf-8")
    auth_source = auth_source.replace('className="relative w-full max-w-md fade-up"', 'className="kv-auth-redesign relative w-full max-w-md fade-up"')
    auth_source = auth_source.replace('<Flame className="text-white" size={22} strokeWidth={2.5} fill="white" />', '<span className="kv-auth-mark" aria-hidden="true">K</span>')
    auth_source = auth_source.replace('const Shell = ({ children })', 'const Shell = ({ children })')
    auth_page.write_text(auth_source, encoding="utf-8")
    import_page = OUT / "frontend/src/pages/ImportUrl.jsx"
    import_source = (ROOT / "frontend/src/pages/ImportUrl.jsx").read_text(encoding="utf-8")
    import_source = import_source.replace('className="max-w-[1200px] mx-auto', 'className="kv-create-redesign max-w-[1200px] mx-auto', 1)
    import_page.write_text(import_source, encoding="utf-8")
    # Operational monitoring patch against the native source, preserving native admin handlers.
    admin_text = admin_text.replace('const tick = async () => {', 'const tick = async () => { let failed = false;', 1)
    admin_text = admin_text.replace('if (!stop) setErr(true);', 'failed = true; if (!stop) setErr(true);', 1)
    admin_text = admin_text.replace('if (!stop) setTimeout(tick, 4000);', 'if (!stop) setTimeout(tick, document.hidden ? 60000 : (failed ? 15000 : 4000));')
    admin_text = admin_text.replace('const overall = cachePct;', 'const overall = Math.max(cachePct, s.cpu?.percent ?? 0, s.memory?.percent ?? 0, s.disk?.percent ?? 0);')
    admin_text = admin_text.replace('· media cache at {overall.toFixed(0)}%', '· highest resource utilization {overall.toFixed(0)}%')
    admin_text = admin_text.replace('{verdict}</p>', '{err ? "Latest refresh failed; displayed metrics may be stale." : overall >= 90 ? "High resource utilization. Review the individual gauges." : overall >= 75 ? "Elevated resource utilization." : "Resource utilization within normal thresholds."}</p>')
    admin_text = admin_text.replace('{ost.word === "Healthy" ? "All Systems Healthy" : `System ${ost.word}`}', '{err ? "Metrics stale" : ost.word === "Healthy" ? "Resources healthy" : `System ${ost.word}`}')
    admin_text = admin_text.replace('Live · server', '{err ? "Stale" : "Last sampled"} · server')
    admin_text = admin_text.replace('last ~2 minutes · each point is a 4-second sample', 'last 30 samples · slower polling when hidden')
    # Keep the existing two-process ceiling; reduce new admissions under memory pressure.
    native_backend = OUT / "backend/server.py"
    # Install authenticated preference endpoints before the router is registered.
    anchor = '@api_router.get("/site-theme")'
    replace_once(native_backend, anchor, """class HistorySyncReq(BaseModel):
    enabled: bool

class HistoryEntryReq(BaseModel):
    id: str
    position: float = 0
    duration: float = 0

@api_router.get("/me/viewing-history")
async def get_viewing_history(user: dict = Depends(get_current_user)):
    return {"enabled": bool(user.get("history_enabled", False)), "entries": user.get("viewing_history", []) if user.get("history_enabled") else []}

@api_router.put("/me/viewing-history")
async def set_viewing_history(req: HistorySyncReq, user: dict = Depends(get_current_user)):
    values = {"history_enabled": req.enabled}
    if not req.enabled:
        values["viewing_history"] = []
    await db.users.update_one({"_id": user["_id"]}, {"$set": values})
    return {"enabled": req.enabled}

@api_router.delete("/me/viewing-history")
async def clear_viewing_history(user: dict = Depends(get_current_user)):
    await db.users.update_one({"_id": user["_id"]}, {"$set": {"viewing_history": [], "history_enabled": False}})
    return {"enabled": False}

@api_router.post("/me/viewing-history")
async def record_viewing_history(req: HistoryEntryReq, user: dict = Depends(get_current_user)):
    if not user.get("history_enabled") or not ObjectId.is_valid(req.id):
        return {"recorded": False}
    media = await db.media.find_one({"_id": ObjectId(req.id), "is_private": {"$ne": True}}, {"_id": 1})
    if not media or not (0 <= req.position <= req.duration <= 864000):
        return {"recorded": False}
    entry = {"id": req.id, "at": int(time.time()*1000), "position": req.position, "duration": req.duration}
    result = await db.users.update_one({"_id": user["_id"], "history_enabled": True}, [{"$set": {"viewing_history": {"$slice": [{"$concatArrays": [[entry], {"$filter": {"input": {"$ifNull": ["$viewing_history", []]}, "as": "item", "cond": {"$ne": ["$item.id", req.id]}}}]}, 100]}}}])
    return {"recorded": bool(result.matched_count)}

class CollectionSyncReq(BaseModel):
    rows: list
    revision: int = 0

@api_router.get("/me/collections")
async def get_personal_collections(user: dict = Depends(get_current_user)):
    return user.get("personal_collections") or {"rows": [], "revision": 0}

@api_router.put("/me/collections")
async def put_personal_collections(req: CollectionSyncReq, user: dict = Depends(get_current_user)):
    if len(req.rows) > 30 or req.revision < 0:
        raise HTTPException(status_code=400, detail="Invalid collections")
    rows = []
    seen = set()
    for row in req.rows:
        if not isinstance(row, dict):
            raise HTTPException(status_code=400, detail="Invalid collection")
        cid, name, items = row.get("id"), row.get("name"), row.get("items")
        if not isinstance(cid, str) or not re.fullmatch(r"[a-zA-Z0-9-]{1,64}", cid) or cid in seen or not isinstance(name, str) or not 1 <= len(name.strip()) <= 60 or not isinstance(items, list) or len(items) > 200 or any(not isinstance(i, str) or not ObjectId.is_valid(i) for i in items):
            raise HTTPException(status_code=400, detail="Invalid collection")
        seen.add(cid)
        rows.append({"id": cid, "name": name.strip(), "items": list(dict.fromkeys(items))})
    value = {"rows": rows, "revision": req.revision + 1}
    condition = {"_id": user["_id"], "personal_collections.revision": req.revision}
    if req.revision == 0:
        condition = {"_id": user["_id"], "$or": [{"personal_collections.revision": 0}, {"personal_collections": {"$exists": False}}]}
    result = await db.users.update_one(condition, {"$set": {"personal_collections": value}})
    if not result.matched_count:
        raise HTTPException(status_code=409, detail="Collections changed on another device; reload first")
    return value

class PersonalDisplayReq(BaseModel):
    compact: bool = False
    reduceMotion: bool = False
    hideFeatured: bool = False

@api_router.get("/me/display-preferences")
async def get_display_preferences(user: dict = Depends(get_current_user)):
    return PersonalDisplayReq(**(user.get("display_preferences") or {})).dict()

@api_router.put("/me/display-preferences")
async def put_display_preferences(req: PersonalDisplayReq, user: dict = Depends(get_current_user)):
    value = req.dict()
    await db.users.update_one({"_id": user["_id"]}, {"$set": {"display_preferences": value}})
    return value

class ExperimentalDisplayReq(BaseModel):
    minimal_home: bool = True

@api_router.get("/experimental-display")
async def get_experimental_display():
    row = await db.site_settings.find_one({"_id": "experimental_display"}) or {}
    return {"minimal_home": bool(row.get("minimal_home", True))}

@api_router.put("/admin/experimental-display")
async def put_experimental_display(req: ExperimentalDisplayReq, admin: dict = Depends(require_admin)):
    await db.site_settings.update_one({"_id": "experimental_display"}, {"$set": req.dict()}, upsert=True)
    return req.dict()

""" + anchor)
    # Recent popularity: preserve existing visibility filters and cap the time window.
    # Native snapshots differ; only enable trending when the exact ranking block is unique.
    trending_source = native_backend.read_text(encoding="utf-8")
    trending_anchor = '    if sort == "popular":\n        sort_field = [("featured", -1), ("likes_count", -1)]'
    if trending_source.count(trending_anchor) == 1:
        replace_once(native_backend, trending_anchor, '    if sort == "trending":\n        query = {"$and": [query, {"created_at": {"$gte": (datetime.now(timezone.utc) - __import__("datetime").timedelta(days=7)).isoformat()}}]}\n        sort_field = [("likes_count", -1), ("created_at", -1), ("_id", -1)]\n    elif sort == "popular":\n        sort_field = [("featured", -1), ("likes_count", -1)]')
    else:
        print("Trending ranking patch skipped: native ranking block differs; existing ranking retained.")
    admin_text = admin_text.replace('<ThemeEditor />', '<ThemeEditor /><ExperimentalDisplayControl />')
    admin_text += """
function ExperimentalDisplayControl() {
  const {user}=useAuth();
  const [value,setValue]=useState(null);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  useEffect(()=>{if(user?.role==="admin")api.get("/experimental-display").then(({data})=>setValue(data.minimal_home)).catch(()=>setError("Unable to load feature settings."))},[user?.role]);
  if(user?.role!=="admin")return null;
  return <section className="aurora-history"><h2>Experimental features</h2><label><input type="checkbox" checked={value===true} disabled={busy||value===null} onChange={async e=>{const next=e.target.checked;setBusy(true);try{await api.put("/admin/experimental-display",{minimal_home:next});setValue(next);setError("")}catch{setError("Unable to save feature settings.")}finally{setBusy(false)}}}/> Allow minimal homepage</label>{error&&<p role="alert">{error}</p>}</section>;
}
"""

    replace_once(native_backend, "_FFMPEG_SEMAPHORE = threading.BoundedSemaphore(2)", """class _AdaptiveFFmpegGate:
    def __init__(self):
        self.condition = threading.Condition()
        self.active = 0
    def acquire(self):
        with self.condition:
            while True:
                limit = 1
                try:
                    import psutil
                    limit = 1 if psutil.virtual_memory().percent >= 80 else 2
                except Exception:
                    pass
                if self.active < limit:
                    self.active += 1
                    return True
                self.condition.wait(timeout=2)
    def release(self):
        with self.condition:
            if self.active <= 0:
                raise RuntimeError("FFmpeg gate released without admission")
            self.active -= 1
            self.condition.notify_all()
    def __enter__(self):
        self.acquire()
        return self
    def __exit__(self, *args):
        self.release()
_FFMPEG_SEMAPHORE = _AdaptiveFFmpegGate()""")

    # Untitled-post jobs share the background progress panel and its Stop button.
    kind_map = 'titles: "data", thumbnails: "data" };'
    if admin_text.count(kind_map) != 1:
        raise RuntimeError("Admin job kind map changed")
    admin_text = admin_text.replace(kind_map, 'titles: "data", thumbnails: "data", untitled: "data" };', 1)
    content_start = admin_text.index("function Content() {")
    progress = admin_text.index("      <BackfillProgress", content_start)
    admin.write_text('import VisionDiagnostic from "../components/VisionDiagnostic";\n'
                     'import UntitledBackfill from "../components/UntitledBackfill";\n'
                     'import PixelatedCleanup from "../components/PixelatedCleanup";\n' +
                     admin_text[:progress] + '      <VisionDiagnostic />\n      <UntitledBackfill />\n      <PixelatedCleanup />\n' + admin_text[progress:],
                     encoding="utf-8")

    # Do not restore legacy Stripe navigation or the legacy verification banner.
    layout = OUT / "frontend/src/components/Layout.jsx"
    layout_source = layout.read_text(encoding="utf-8")
    layout_source = "".join(line for line in layout_source.splitlines(keepends=True)
                            if 'to="/donate"' not in line and "<VerifyBanner />" not in line)
    layout.write_text(layout_source, encoding="utf-8")

    server = OUT / "backend/server.py"
    shutil.copyfile(ROOT / "backend/community_support.py", OUT / "backend/community_support.py")
    shutil.copyfile(ROOT / "backend/community_stripe.py", OUT / "backend/community_stripe.py")
    stripe_requirements = OUT / "backend/requirements-test.txt"
    if not re.search(r"(?im)^httpx(?:[<=>~!\[]|\s|$)", stripe_requirements.read_text(encoding="utf-8")):
        with stripe_requirements.open("a", encoding="utf-8") as handle:
            handle.write("\nhttpx>=0.28,<1\n")
    replace_once(server, "app.include_router(api_router)",
                 "from community_support import install_routes as install_community_support_routes\n"
                 "install_community_support_routes(api_router, db, require_admin, get_current_user)\n"
                 "app.include_router(api_router)")
    discovery_start = '@api_router.get("/search/suggest")'
    discovery_end = '@api_router.get("/media/{media_id}")'
    authored_server = (ROOT / "backend/server.py").read_text(encoding="utf-8")
    oauth_start = '@api_router.get("/auth/{provider}/start")'
    social_routes = authored_server[authored_server.index("_SOCIAL_LINK_PROVIDERS ="):authored_server.index(oauth_start)]
    replace_once(server, oauth_start, social_routes + oauth_start)
    replace_once(OUT / "worker.mjs", "SESSION_SECRET:env.SESSION_SECRET,",
                 "SESSION_SECRET:env.SESSION_SECRET,VIMEO_CLIENT_ID:env.VIMEO_CLIENT_ID||'',"
                 "VIMEO_CLIENT_SECRET:env.VIMEO_CLIENT_SECRET||'',"
                 "FACEBOOK_CLIENT_ID:env.FACEBOOK_CLIENT_ID||'',FACEBOOK_CLIENT_SECRET:env.FACEBOOK_CLIENT_SECRET||'',"
                 "INSTAGRAM_CLIENT_ID:env.INSTAGRAM_CLIENT_ID||'',INSTAGRAM_CLIENT_SECRET:env.INSTAGRAM_CLIENT_SECRET||'',"
                 "TIKTOK_CLIENT_ID:env.TIKTOK_CLIENT_ID||'',TIKTOK_CLIENT_SECRET:env.TIKTOK_CLIENT_SECRET||'',"
                 "SOCIAL_LINK_ENCRYPTION_KEY:env.SOCIAL_LINK_ENCRYPTION_KEY||'',"
                 "KINKVAULT_STRIPE_SECRET_KEY:env.KINKVAULT_STRIPE_SECRET_KEY||'',"
                 "KINKVAULT_STRIPE_WEBHOOK_SECRET:env.KINKVAULT_STRIPE_WEBHOOK_SECRET||'',"
                 "KINKVAULT_STRIPE_ACCOUNT_ID:env.KINKVAULT_STRIPE_ACCOUNT_ID||'',")
    native_server = server.read_text(encoding="utf-8")
    discovery = authored_server[authored_server.index("def _public_discovery_media"):
                                authored_server.index(discovery_end, authored_server.index(discovery_start))]
    replace_once(server, native_server[native_server.index(discovery_start):
                                      native_server.index(discovery_end, native_server.index(discovery_start))],
                 discovery)

    replace_once(OUT / "worker.mjs", "import {bridge} from './bridge.mjs';",
        "import {bridge} from './bridge.mjs';\nimport {checkAtlasFromWorker} from './atlas-worker-probe.mjs';")
    replace_once(OUT / "worker.mjs", "export class Backend extends Container {",
        """export class Backend extends Container {
  async fetch(request) {
    if (request.url !== 'https://atlas-probe.internal/status') return super.fetch(request);
    if (this.env.KV_DATABASE_BACKEND !== 'd1' || this.env.KV_ATLAS_WORKER_PROBE !== '1') {
      return new Response('disabled');
    }
    const latest = await this.ctx.storage.get('atlas-worker-probe-do');
    if (latest && Date.now() - latest.checkedAt <= 60 * 1000) {
      return new Response(latest.status);
    }
    if (!this.atlasProbeTask) {
      this.atlasProbeTask = checkAtlasFromWorker(this.env).then(async status => {
        await this.ctx.storage.put('atlas-worker-probe-do', {status, checkedAt: Date.now()});
        console.info('KinkVault Atlas Worker probe:', status);
      }).catch(() => {
        console.warn('KinkVault Atlas Worker probe status unavailable');
      }).finally(() => {
        this.atlasProbeTask = undefined;
      });
      this.ctx.waitUntil(this.atlasProbeTask);
    }
    return new Response('pending');
  }""")
    # Preserve original handlers and named Durable Object exports.
    (OUT / "warm-worker.mjs").write_text("""import original, {proxyBackend} from './worker.mjs';
import {getContainer} from '@cloudflare/containers';
import {Backend} from './worker.mjs';
// Separate namespaces; no public routing or job execution until the migration is enabled.
export class AIBackend extends Backend {
  constructor(ctx, env) {
    super(ctx, env);
    this.envVars = {...this.envVars, KV_PROCESSOR_ROLE: 'ai', KV_DISTRIBUTED_JOBS: '0'};
    delete this.envVars.KINKVAULT_STRIPE_SECRET_KEY;
    delete this.envVars.KINKVAULT_STRIPE_WEBHOOK_SECRET;
    delete this.envVars.KINKVAULT_STRIPE_ACCOUNT_ID;
  }
}
export class MediaBackend extends Backend {
  constructor(ctx, env) {
    super(ctx, env);
    this.envVars = {...this.envVars, KV_PROCESSOR_ROLE: 'media', KV_DISTRIBUTED_JOBS: '0'};
    delete this.envVars.KINKVAULT_STRIPE_SECRET_KEY;
    delete this.envVars.KINKVAULT_STRIPE_WEBHOOK_SECRET;
    delete this.envVars.KINKVAULT_STRIPE_ACCOUNT_ID;
  }
}

async function dispatchProcessor(env, role, take = true) {
  const binding = role === 'ai' ? env.AI_BACKEND : env.MEDIA_BACKEND;
  const token = env.BRIDGE_TOKEN;
  if (!binding || !token) throw new Error('Processor binding or credential unavailable');
  const headers = {Authorization: 'Bearer ' + token, 'Content-Type': 'application/json'};
  const url = 'https://processor.internal/api/internal/processor/';
  const web = getContainer(env.BACKEND, 'owner-preview');
  const processor = getContainer(binding, role);
  let sample = {role, available: false};
  const report = async (stage, reason, status) => {
    const response = await web.fetch(new Request(url + 'metrics-report', {
      method: 'POST', headers, body: JSON.stringify({...sample, stage, reason, status})
    }));
    await response.arrayBuffer();
    if (!response.ok) throw new Error('Processor report HTTP ' + response.status);
  };
  let stage = 'starting_processor';
  let status;
  try {
    if (take) await report(stage);
    const health = await processor.fetch(new Request(url + 'metrics', {headers, signal: AbortSignal.timeout(30000)}));
    status = health.status;
    if (!health.ok) throw new Error('Processor metrics HTTP ' + status);
    const metrics = await health.json();
    if (metrics.role !== role) throw new Error('Processor metrics role mismatch');
    sample = metrics;
    if (!take) {
      await report('online');
      return;
    }
    stage = 'telemetry_recording';
    await report('starting_processor');
    stage = 'processor_acceptance';
    const response = await processor.fetch(new Request(url + 'take', {method: 'POST', headers, signal: AbortSignal.timeout(20000)}));
    status = response.status;
    if (!response.ok) throw new Error('Processor acceptance HTTP ' + status);
    const result = await response.json();
    if (!result.ok || !['processing', 'waiting_for_resources', 'busy', 'idle', 'failed'].includes(result.stage)) {
      throw new Error('Invalid processor acceptance response');
    }
    await report(result.stage, result.reason);
    // One follow-up fills spare AI capacity without waking an idle processor in a loop.
    if (role === 'ai' && result.accepted && result.free_slots > 0) {
      try { await env.AI_JOBS.send({role}); }
      catch { console.warn('AI follow-up dispatch failed; scheduled dispatch will retry'); }
    }
  } catch (error) {
    try { await report('failed', stage, status); }
    catch { console.warn('Processor diagnostic report unavailable', role); }
    throw error;
  }
}

async function consumeProcessor(batch, env, role) {
  for (const message of batch.messages) {
    try {
      await dispatchProcessor(env, role);
      message.ack();
    } catch (error) {
      console.warn('Processor invocation failed', role, String(error));
      message.retry({delaySeconds: 30});
    }
  }
}
import {publicListKey, readCachedList, revalidateList, storeCachedList} from './public-cache.mjs';
export * from './worker.mjs';

function withRevision(response, env) {
  if (!env || !env.GIT_SHA) return response;
  try {
    response.headers.set('X-KinkVault-Revision', env.GIT_SHA);
    return response;
  } catch {
    if (response.webSocket) return response;
    const headers = new Headers(response.headers);
    headers.set('X-KinkVault-Revision', env.GIT_SHA);
    return new Response(response.body, { status: response.status, statusText: response.statusText, headers });
  }
}

export default {
  ...original,
  async queue(batch, env, ctx) {
    if (batch.queue === 'kinkvault-ai-jobs') return consumeProcessor(batch, env, 'ai');
    if (batch.queue === 'kinkvault-media-jobs') return consumeProcessor(batch, env, 'media');
    return original.queue.call(original, batch, env, ctx);
  },
  async fetch(req, env, ctx) {
    if (new URL(req.url).pathname === '/__internal/kri-analysis') {
      if (req.method !== 'POST' || !env.BRIDGE_TOKEN || req.headers.get('Authorization') !== 'Bearer ' + env.BRIDGE_TOKEN) return new Response('Forbidden', {status: 403});
      if (!env.AI) return new Response('AI unavailable', {status: 503});
      const raw = await req.text();
      if (raw.length > 12000) return new Response('Too large', {status: 413});
      let data; try { data = JSON.parse(raw); } catch { return new Response('Invalid request', {status: 400}); }
      if (!Array.isArray(data) || data.length > 48 || !data.every(x => x && ['cpu','ram','db_ms'].every(k => typeof x[k] === 'number' && Number.isFinite(x[k])) && typeof x.limited === 'boolean')) return new Response('Invalid telemetry', {status: 400});
      const samples = data.map(({cpu,ram,db_ms,limited}) => ({cpu,ram,db_ms,limited}));
      try {
        const result = await env.AI.run('@cf/meta/llama-3.1-8b-instruct', {messages:[{role:'system',content:'Analyze infrastructure telemetry only. Give concise advisory recommendations, uncertainty, and safe verification steps. CPU and RAM are percentages; db_ms is ping latency, not query execution time. Never claim measured cost or query targeting. Do not execute changes.'},{role:'user',content:JSON.stringify(samples)}],max_tokens:500});
        if (typeof result?.response !== 'string') return new Response('Unexpected AI output', {status: 502});
        return Response.json({recommendation:result.response.slice(0,4000)}, {headers:{'Cache-Control':'no-store'}});
      } catch { return new Response('AI analysis unavailable', {status: 502}); }
    }
    if (new URL(req.url).pathname === '/__internal/processor-notify') {
      if (req.method !== 'POST' || !env.BRIDGE_TOKEN || req.headers.get('Authorization') !== 'Bearer ' + env.BRIDGE_TOKEN) return new Response('Forbidden', {status: 403});
      let data; try { data = await req.json(); } catch { return new Response('Invalid request', {status: 400}); }
      const queue = data?.role === 'ai' ? env.AI_JOBS : data?.role === 'media' ? env.MEDIA_JOBS : null;
      if (!['ai', 'media'].includes(data?.role)) return new Response('Invalid processor', {status: 400});
      if (!queue) return new Response('Processor queue binding unavailable', {status: 503});
      try { await queue.send({role: data.role}); }
      catch { return new Response('Processor queue send failed', {status: 503}); }
      return new Response(null, {status: 204});
    }
    if (new URL(req.url).pathname.startsWith('/api/internal/processor/')) return new Response('Not found', {status: 404});
    const key = new URL(req.url).origin === env.PUBLIC_APP_URL && env.KV_DATABASE_BACKEND !== 'mongo'
      ? publicListKey(req) : null;
    const origin = (request) => original.fetch.call(original, request, env, ctx);
    if (key) {
      const hit = await readCachedList(caches.default, key);
      if (hit) {
        if (hit.stale) revalidateList(ctx, caches.default, key, req, origin);
        return withRevision(hit.response, env);
      }
    }
    const response = await origin(req);
    if (response.ok && env.KV_ATLAS_WORKER_PROBE === '1' && new URL(req.url).pathname === '/api/health') {
      try {
        const diagnostic = await getContainer(env.BACKEND, 'owner-preview')
          .fetch('https://atlas-probe.internal/status');
        response.headers.set('X-KinkVault-Atlas-Worker', diagnostic.ok ? await diagnostic.text() : 'unavailable');
      } catch {
        response.headers.set('X-KinkVault-Atlas-Worker', 'unavailable');
      }
    }
    if (!key) return withRevision(response, env);
    const stored = await storeCachedList(caches.default, key, response);
    return withRevision(stored, env);
  },
  async scheduled(event, env, ctx) {
    if (env.KV_DATABASE_BACKEND !== 'mongo') ctx.waitUntil(Promise.allSettled(
      ['RECOVERED', 'PREVIEW'].map(async name => {
        try {
          await env[name].prepare('SELECT 1 AS warm').first();
        } catch (error) {
          console.warn('D1 warm probe failed:', name, String(error));
        }
      })
    ));
    // Start the container and hold this cron invocation through boot.
    // /api/health is the real route; it is not a public cron path and it does not bypass auth.
    try {
      const response = await proxyBackend(env, new Request('https://kinkvault.online/api/health'));
      await response.arrayBuffer();
      if (!response.ok) console.warn('Backend warm health status:', response.status);
    } catch (error) {
      console.warn('Backend warm probe failed:', String(error));
    }
    if (env.BRIDGE_TOKEN) {
      try {
        const response = await getContainer(env.BACKEND, 'owner-preview').fetch(
          new Request('https://processor.internal/api/internal/processor/pending', {
            headers: {Authorization: 'Bearer ' + env.BRIDGE_TOKEN}
          }));
        if (!response.ok) throw new Error('Pending jobs HTTP ' + response.status);
        const pending = await response.json();
        await Promise.all(['ai', 'media'].map(async role => {
          const ready = pending.roles?.includes(role);
          if (!ready && !pending.active_roles?.includes(role)) return;
          try {
            // Recover durable jobs even if the queue producer or consumer is unavailable.
            await dispatchProcessor(env, role, ready);
          } catch (error) {
            console.warn('Processor scheduled dispatch failed', role, String(error));
          }
        }));
      } catch (error) {
        console.warn('Processor pending discovery failed', String(error));
      }
    } else {
      console.warn('Processor dispatch skipped: BRIDGE_TOKEN binding missing');
    }
    if (typeof original.scheduled === 'function') {
      return original.scheduled.call(original, event, env, ctx);
    }
  }
};
""", encoding="utf-8")
    (OUT / "deploy.sh").write_text("""#!/bin/sh
set -eu
cd "$(dirname "$0")"
message="${WORKERS_CI_COMMIT_SHA:-}"
if [ -z "$message" ]; then
  message="$(git -C .. rev-parse HEAD 2>/dev/null || true)"
fi
if [ -z "$message" ]; then
  message="unknown"
fi
exec npx wrangler deploy --keep-vars --message "$message"
""", encoding="utf-8")
    os.chmod(OUT / "deploy.sh", 0o755)
    for name in ("indexed_read.py", "hot_sql.py", "extended_json.py", "sql_mirror.py", "sql_read.py"):
        shutil.copy(ROOT / "cloudflare" / name, OUT / "backend" / name)
    shutil.copy(ROOT / "cloudflare" / "sql-mirror.mjs", OUT / "sql-mirror.mjs")
    shutil.copy(ROOT / "cloudflare" / "sql-read.mjs", OUT / "sql-read.mjs")
    shutil.copy(ROOT / "cloudflare" / "public-cache.mjs", OUT / "public-cache.mjs")
    shutil.copy(ROOT / "cloudflare" / "atlas-worker-probe.mjs", OUT / "atlas-worker-probe.mjs")
    package = OUT / "package.json"
    dependencies = json.loads(package.read_text(encoding="utf-8"))
    dependencies["dependencies"]["mongodb"] = "6.21.0"
    package.write_text(json.dumps(dependencies, indent=2) + "\n", encoding="utf-8")
    verify(OUT)
    if mongo_only:
        from cloudflare.mongo_runtime import install_mongo_runtime

        shutil.copy(ROOT / "cloudflare" / "ai_metadata.py", OUT / "backend" / "ai_metadata.py")
        shutil.copy(ROOT / "cloudflare" / "pixel_scan.py", OUT / "backend" / "pixel_scan.py")
        shutil.copy(ROOT / "cloudflare" / "vision-errors.mjs", OUT / "vision-errors.mjs")
        install_mongo_runtime(OUT)
        from cloudflare.privacy_patch import install_member_privacy

        install_member_privacy(ROOT, OUT)
        from cloudflare.security_patch import install as install_security_fixes

        install_security_fixes(OUT)
        from cloudflare.admin_ops import install_models

        install_models(OUT, ROOT)
        from cloudflare.admin_ops import install_scenes

        install_scenes(OUT, ROOT)
        from cloudflare.admin_ops import install_dashboard

        install_dashboard(OUT, ROOT)
        from cloudflare.smart_collections import install as install_smart_collections

        install_smart_collections(ROOT, OUT)
        from cloudflare.super_resolution_runtime import install_super_resolution

        install_super_resolution(ROOT, OUT)
        from cloudflare.generative_runtime import install_generative

        install_generative(ROOT, OUT)
        from cloudflare.category_runtime import install_category_runtime

        install_category_runtime(ROOT, OUT)

        from cloudflare.duplicate_runtime import install_duplicates

        install_duplicates(ROOT, OUT)

        from cloudflare.job_runtime import install_job_reliability

        install_job_reliability(ROOT, OUT)
        backend = OUT / "backend/server.py"
        replace_once(backend,
            "ext: str, raise_errors: bool = False):",
            "ext: str, raise_errors: bool = False, refresh_metadata: bool = False):")
        replace_once(backend, "def _ai_retag_worker(m):", "def _ai_retag_worker(m, refresh_metadata=False):")
        replace_once(backend,
            '    """Batch Backfill: for videos always rebuild the thumbnail with the content-frame\n'
            '    picker (so title-slide covers are replaced), then re-run AI tagging for every file."""',
            '    """Refresh AI metadata and generate missing video covers."""')
        replace_once(backend,
            '    if m.get("media_type") == "video":\n        try:\n'
            '            generate_and_store_thumb(m["id"], m.get("author_id"), "video", m["storage_path"], ext)',
            '    if m.get("media_type") == "video" and not m.get("thumb_path"):\n'
            '        try:\n'
            '            latest = sync_db().media.find_one({"_id": ObjectId(m["id"]), "storage_path": m["storage_path"], '
            '"is_deleted": {"$ne": True}}, {"thumb_path": 1})\n'
            '            if latest is None:\n                return _ai_backfill_review(m)\n'
            '            if not latest.get("thumb_path"):\n'
            '                generate_and_store_thumb(m["id"], m.get("author_id"), "video", m["storage_path"], ext)')
        replace_once(backend,
            "    res = analyze_media_ai(m[\"id\"], m[\"storage_path\"], m.get(\"media_type\", \"image\"), ext, raise_errors=True)\n"
            "    if res is False:\n        return _ai_backfill_review(m)\n    return True\n\ndef _ai_data_worker(m):",
            "    res = analyze_media_ai(m[\"id\"], m[\"storage_path\"], m.get(\"media_type\", \"image\"), ext, "
            "raise_errors=True, refresh_metadata=refresh_metadata)\n"
            "    if res is False:\n        return _ai_backfill_review(m)\n    return True\n\n"
            "def _ai_refresh_worker(m):\n    return _ai_retag_worker(m, refresh_metadata=True)\n\ndef _ai_data_worker(m):")
        replace_once(backend,
            "async def admin_backfill_retag(staff: dict = Depends(require_staff), limit: int = 100000):",
            "async def admin_backfill_retag(staff: dict = Depends(require_staff), limit: int = 100000, refresh_metadata: bool = False, uncapped: bool = False):")
        replace_once(backend,
            '    """Batch Backfill: re-run AI tagging on the ENTIRE library AND rebuild every video\n'
            '    cover from a real content frame. One file at a time, auto-retries, safe to leave running."""',
            '    """Refresh library metadata with bounded concurrency and fill missing video covers."""\n'
            '    if uncapped and staff.get("role") != "admin":\n'
            '        raise HTTPException(status_code=403, detail="Admin access required for uncapped backfill")')
        replace_once(backend,
            '    job_id = _create_backfill_job("ai-retag", total, "sequential")',
            '    job_id = _create_backfill_job("ai-retag", total, "fast")\n'
            '    if uncapped:\n'
            '        await db.backfill_jobs.update_one({"job_id": job_id}, {"$set": {"cost_cap_override": 0}})')
        replace_once(backend, "args=(job_id, q, _ai_retag_worker, limit, 1, 2.0, True)",
            "args=(job_id, q, _ai_refresh_worker if refresh_metadata else _ai_retag_worker, limit, 4, 0.0, True)")
        admin = OUT / "frontend/src/pages/Admin.jsx"
        replace_once(admin, "<Content />", "<Content isAdmin={isAdmin} />")
        replace_once(admin, "function Content()", "function Content({ isAdmin })")
        replace_once(admin,
            'Re-tag ALL ${aiTotal || ""} files with the current AI model AND rebuild every video cover from a real content frame (skipping title slides)? Runs one file at a time and keeps going until done — safe to leave running.',
            'Refresh titles and AI tags for all ${aiTotal || ""} posts, including previously processed media, and fill missing video covers? Locked titles and manually added tags are kept. This run uses AI credits.${isAdmin ? " No per-job spending cap applies." : ""}')
        replace_once(admin, '"/admin/backfill-retag", "data", setAiBackfilling, "Batch Backfill (re-tag + covers)"',
            '`/admin/backfill-retag?refresh_metadata=true${isAdmin ? "&uncapped=true" : ""}`, "data", setAiBackfilling, "Batch Backfill"')
        replace_once(admin,
            'BATCH BACKFILL: re-tag the ENTIRE library with the current AI model and rebuild every video cover from a real content frame. One file at a time; leave it running.',
            'Refresh titles and AI tags across the library and fill missing video covers.')
        from cloudflare.media_dispatch import install as install_media_dispatch
        install_media_dispatch(OUT, replace_once)
        from cloudflare.studio_detection import install as install_studio_detection
        install_studio_detection(OUT, replace_once)
        from cloudflare.video_conversion import install as install_video_conversion
        install_video_conversion(OUT, replace_once)
        from cloudflare.remote_import import install as install_remote_import
        install_remote_import(ROOT, OUT)
        replace_once(backend,
            '        "title": title.strip(),\n        "description": description.strip(),\n        "media_type": media_type,',
            '        "title": upload_display_title(title, media_type),\n        "original_filename": (file.filename or "").replace(chr(92), "/").rsplit("/", 1)[-1][:255],\n'
            '        "description": description.strip(),\n        "media_type": media_type,')
        replace_once(backend, '        "title": session["title"].strip(),',
            '        "title": upload_display_title(session["title"], media_type),\n'
            '        "original_filename": (session.get("filename") or "").replace(chr(92), "/").rsplit("/", 1)[-1][:255],')
        replace_once(backend, '                "title": (dl.get("title") or it.get("name") or "RapidSeedbox file").strip()[:200],',
            '                "title": (dl.get("title") or it.get("name") or "RapidSeedbox file").strip()[:200],\n'
            '                "original_filename": (it.get("name") or dl.get("title") or "").replace(chr(92), "/").rsplit("/", 1)[-1][:255],')
        shutil.copy(ROOT / "cloudflare" / "studio_admin.py", OUT / "backend" / "studio_admin.py")
        shutil.copy(ROOT / "frontend" / "src" / "components" / "StudioManager.jsx",
                    OUT / "frontend" / "src" / "components" / "StudioManager.jsx")
        replace_once(OUT / "backend" / "server.py", "app.include_router(api_router)",
                     "from studio_admin import install_routes as install_studio_routes\n"
                     "install_studio_routes(api_router, db, require_admin, media_url)\n"
                     "app.include_router(api_router)")
        admin = OUT / "frontend" / "src" / "pages" / "Admin.jsx"
        replace_once(admin, 'import { AdminNav } from "../components/AdminNav";',
                     'import { AdminNav } from "../components/AdminNav";\n'
                     'import StudioManager from "../components/StudioManager";')
        replace_once(admin, '    { id: "duplicates", label: "Duplicates", icon: Files },',
                     '    { id: "studios", label: "Studios", icon: Files, adminOnly: true },\n'
                     '    { id: "duplicates", label: "Duplicates", icon: Files },')
        replace_once(admin, '{tab === "duplicates" && <Duplicates />}',
                     '{tab === "studios" && isAdmin && <StudioManager />}\n'
                     '      {tab === "duplicates" && <Duplicates />}')

        from cloudflare.fast_feed_runtime import install_fast_feed

        install_fast_feed(ROOT, OUT)
        # Keyword warming is shared maintenance, not processor initialization.
        replace_once(OUT / "backend/server.py",
            "async def _ksi_warm_keywords():\n",
            "async def _ksi_warm_keywords():\n    import os\n    if os.environ.get('KV_PROCESSOR_ROLE', 'web') != 'web':\n        return\n")

        from cloudflare.media_cache import install_media_cache

        install_media_cache(ROOT, OUT)
        from cloudflare.metadata_locks import install as install_metadata_locks

        install_metadata_locks(ROOT, OUT)
        from cloudflare.studio_directory import install as install_studio_directory

        install_studio_directory(ROOT, OUT)

        from cloudflare.private_mode import install as install_private_mode

        install_private_mode(ROOT, OUT)
        # Media pipeline performance overrides run last so they replace earlier definitions.
        from cloudflare.media_perf import install as install_media_perf

        install_media_perf(ROOT, OUT)
        from cloudflare.bulk_delete import install as install_bulk_delete, install_admin as install_bulk_delete_admin

        install_bulk_delete(ROOT, OUT)
        install_bulk_delete_admin(OUT)
        from cloudflare.kink_history import install as install_kink_history

        install_kink_history(ROOT, OUT, replace_once)
        from cloudflare.icloud_import import install as install_icloud_import

        install_icloud_import(ROOT, OUT, replace_once)
        perf_routes(OUT)
        from cloudflare.mobile_install import install as install_mobile
        install_mobile(ROOT, OUT)
        # Only coalesce identical, non-cancellable public tag lookups in flight.
        # Never retain completed responses or share personalized requests.
        api_path = OUT / "frontend/src/lib/api.js"
        with api_path.open("a", encoding="utf-8") as handle:
            handle.write("""
// Session-local diagnostic counters only; no URLs, account IDs or content.
const kvPerf = {requests:0, errors:0, totalMs:0, longTasks:0, longTaskMs:0, lcpMs:null};
api.interceptors.request.use(config => { config.kvStarted = performance.now(); return config; });
function kvRecord(config, failed) {
  if (!config || !Number.isFinite(config.kvStarted)) return;
  kvPerf.requests++; kvPerf.errors += failed ? 1 : 0;
  kvPerf.totalMs += Math.max(0, performance.now()-config.kvStarted);
}
api.interceptors.response.use(response => {kvRecord(response.config,false);return response;}, error => {kvRecord(error.config,true);return Promise.reject(error);});
if (typeof window !== "undefined") {
  window.kvPerformance = () => ({...kvPerf, meanApiMs:kvPerf.requests?Math.round(kvPerf.totalMs/kvPerf.requests):null});
  if (typeof PerformanceObserver !== "undefined") {
    try { new PerformanceObserver(list => {for(const e of list.getEntries()){kvPerf.longTasks++;kvPerf.longTaskMs+=e.duration;}}).observe({type:"longtask",buffered:true}); } catch {}
    try { new PerformanceObserver(list => {for(const e of list.getEntries())kvPerf.lcpMs=Math.round(e.startTime);}).observe({type:"largest-contentful-paint",buffered:true}); } catch {}
  }
}
const kvOriginalGet = api.get.bind(api);
const kvPendingTags = new Map();
api.get = function(url, config) {
  if (url !== "/tags/popular" || config?.signal || config?.cancelToken ||
      config?.headers || config?.auth || config?.adapter ||
      Object.keys(config || {}).some(k => k !== "params")) return kvOriginalGet(url, config);
  const key = JSON.stringify(config?.params || {});
  if (kvPendingTags.has(key)) return kvPendingTags.get(key);
  const pending = kvOriginalGet(url, config).finally(() => {
    if (kvPendingTags.get(key) === pending) kvPendingTags.delete(key);
  });
  kvPendingTags.set(key, pending);
  return pending;
};
""")

def revision():
    sha=os.environ.get("WORKERS_CI_COMMIT_SHA","").strip()
    if not sha:
        try:
            sha=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip()
        except (OSError, subprocess.CalledProcessError):
            sha="unknown"
    if any(ch in sha for ch in "\r\n\x00"):
        raise RuntimeError("Refusing to stamp a revision that is not a single line")
    return sha

def verify(out):
    docker=(out/"backend/Dockerfile").read_text(encoding="utf-8")
    if "playwright install" in docker:
        raise RuntimeError("Production image still installs Chromium")
    if "pip install --no-cache-dir -r requirements-test.txt" not in docker:
        raise RuntimeError("Production image lost its Python dependencies")
    requirements=(out/"backend/requirements-test.txt").read_text(encoding="utf-8")
    if "playwright>=" not in requirements:
        raise RuntimeError("Playwright Python package missing; live browser import would crash")
    browser=(out/"backend/remote_browser.py").read_text(encoding="utf-8")
    if "install-deps" not in browser:
        raise RuntimeError("Live browser runtime installer was not updated")
    worker=(out/"worker.mjs").read_text(encoding="utf-8")
    for needle in ("pingEndpoint='127.0.0.1/api/health'","export async function proxyBackend","startAndWaitForPorts","Backend is starting or unavailable","/api/cron/"):
        if needle not in worker:
            raise RuntimeError(f"Worker patch missing: {needle}")
    gate=(out/"frontend/src/components/StartupGate.jsx").read_text(encoding="utf-8")
    for needle in ("BOOT_WINDOW_MS = 90000","timeout: 20000","Loader2","We're a little TIED up right now"):
        if needle not in gate:
            raise RuntimeError(f"StartupGate patch missing: {needle}")
    if "timeout: 8000" in gate:
        raise RuntimeError("StartupGate still aborts health at 8 seconds")
    warm=(out/"warm-worker.mjs").read_text(encoding="utf-8")
    for needle in ("proxyBackend","X-KinkVault-Revision","original.scheduled","SELECT 1 AS warm","publicListKey","storeCachedList"):
        if needle not in warm:
            raise RuntimeError(f"Warm worker missing: {needle}")
    if "private, no-store" not in worker:
        raise RuntimeError("Worker lost private no-store")
    bridge=(out/"bridge.mjs").read_text(encoding="utf-8")
    if "? IS NULL OR document_id" in bridge:
        raise RuntimeError("D1 paging still uses the OR predicate")
    if "document_id>?" not in bridge:
        raise RuntimeError("D1 keyset paging missing")
    adapter=(out/"backend/sql_compat.py").read_text(encoding="utf-8")
    for needle in ("legacy=True","try_sql_read","try_sql_count","try_sql_aggregate","try_sql_window"):
        if needle not in adapter:
            raise RuntimeError(f"Adapter read path missing: {needle}")
    if not (out/"backend/indexed_read.py").is_file() or not (out/"public-cache.mjs").is_file():
        raise RuntimeError("Indexed read helpers were not copied into the build")
    deploy=(out/"deploy.sh").read_text(encoding="utf-8")
    if "--message" not in deploy or "WORKERS_CI_COMMIT_SHA" not in deploy:
        raise RuntimeError("Deploy script does not stamp the git SHA")
    ksi=(out/"backend/ksi.py").read_text(encoding="utf-8")
    if "from ksi_query import run_search" not in ksi or "from ksi_query import index_vectors" not in ksi:
        raise RuntimeError("KSI search patch missing")
    if "bge-reranker-base" not in bridge or "bge-m3" not in bridge or "vector-get" not in bridge:
        raise RuntimeError("KSI bridge patch missing")
    if "KSI_INDEX:env.KSI_INDEX||'v1'" not in worker:
        raise RuntimeError("KSI flags missing from the container env")
    server=(out/"backend/server.py").read_text(encoding="utf-8")
    if "KSI_EMBED_BACKFILL" not in server:
        raise RuntimeError("KSI backfill gate missing")
    tick=server.split("async def native_tick",1)[1].split("@app.on_event",1)[0]
    if "backfill" in tick:
        raise RuntimeError("Cron tick must not run the embedding backfill")
    hydration=server.split("async def _media_by_ids",1)[1].split("async def _concept_counts",1)[0]
    if 'hidden": {"$ne": True}' not in hydration:
        raise RuntimeError("KSI hydration still misses hidden media")
    if not (out/"backend/ksi_rank.py").is_file() or not (out/"backend/ksi_query.py").is_file():
        raise RuntimeError("KSI helpers were not copied")
    cache=(out/"public-cache.mjs").read_text(encoding="utf-8")
    if "/ksi/" in cache or "/related" in cache or "/foryou" in cache:
        raise RuntimeError("KSI responses must not enter the shared public cache")
    if "try_sql_read" not in adapter or "class RecentMediaCursor" not in (out/"backend/remote_store.py").read_text(encoding="utf-8"):
        raise RuntimeError("Adapter read path missing")
    remote=(out/"backend/remote_store.py").read_text(encoding="utf-8")
    if "from sql_mirror import schedule" not in remote:
        raise RuntimeError("SQL mirror is not scheduled after the preview commit")
    if "SQL_DUAL_WRITE:env.SQL_DUAL_WRITE||''" not in (out/"worker.mjs").read_text(encoding="utf-8"):
        raise RuntimeError("Dual-write flag must default to empty")
    if "SQL_READ_COLLECTIONS:env.SQL_READ_COLLECTIONS||''" not in (out/"worker.mjs").read_text(encoding="utf-8"):
        raise RuntimeError("SQL read flag must default to empty when the var is unset")
    if "path==='sql-mirror'" not in bridge:
        raise RuntimeError("SQL mirror route missing")
    if "path==='sql-read'" not in bridge or "applySqlRead" not in bridge:
        raise RuntimeError("SQL read route missing")
    if "Cache-Control':'no-store'" not in bridge and '"Cache-Control":"no-store"' not in bridge and "no-store" not in bridge:
        raise RuntimeError("SQL bridge responses must stay uncached")
    if not (out/"backend/sql_mirror.py").is_file() or not (out/"sql-mirror.mjs").is_file():
        raise RuntimeError("SQL mirror files were not copied")
    if not (out/"backend/sql_read.py").is_file() or not (out/"sql-read.mjs").is_file():
        raise RuntimeError("SQL read files were not copied")
    if "read_enabled" not in remote or "_ensure_from_sql" not in remote or "load_mode" not in remote:
        raise RuntimeError("Media SQL read path must fall back to JSON when the flag is off")
    if remote.find("def _ensure_from_sql") > remote.find("class RecentMediaCursor"):
        raise RuntimeError("SQL snapshot load must be a RemoteStore method")
    generated=config("00000000-0000-4000-8000-000000000001")
    sql=[item for item in generated["d1_databases"] if item.get("binding")=="SQL"]
    if sql!=[{"binding":"SQL","database_name":"kinkvault-sql","database_id":"c31d8612-6372-4762-a14d-39aa6abd3d38"}]:
        raise RuntimeError("Production config must bind kinkvault-sql as SQL")
    if "SQL_DUAL_WRITE" in generated["vars"]:
        raise RuntimeError("Dual-write flag must stay unset in the generated config")
    if "SQL_READ_COLLECTIONS" not in os.environ and generated["vars"].get("SQL_READ_COLLECTIONS")!="media":
        raise RuntimeError("Deployed config must enable SQL reads for media only")

def config(overlay=None):
    if overlay is not None:
        overlay=str(uuid.UUID(overlay))
        if overlay==BASE:raise RuntimeError("Overlay cannot be recovered database")
    sha=revision()
    result = {
        "name":"kinkvault-cloud-preview","account_id":ACCOUNT,"main":"warm-worker.mjs",
        "compatibility_date":"2026-12-01","workers_dev":True,"preview_urls":False,
        "assets":{"directory":"./frontend/build","binding":"ASSETS","not_found_handling":"single-page-application","run_worker_first":True},
        "containers":[{"class_name":"Backend","image":"./backend/Dockerfile","instance_type":"standard-2","max_instances":1}],
        "durable_objects":{"bindings":[{"name":"BACKEND","class_name":"Backend"}]},
        "migrations":[{"tag":"v1","new_sqlite_classes":["Backend"]}],
        "r2_buckets":[{"binding":"BUCKET","bucket_name":"kinkvault"}],
        "ai":{"binding":"AI"},"vectorize":[{"binding":"VECTORS","index_name":"kinkvault-ksi-bge-v1"},{"binding":"VECTORS_V2","index_name":"kinkvault-ksi-bge-m3-v2"}],
        "queues":{"producers":[{"binding":"JOBS","queue":"kinkvault-native-jobs"}],"consumers":[{"queue":"kinkvault-native-jobs","max_batch_size":1,"max_batch_timeout":5,"max_retries":5,"max_concurrency":1,"dead_letter_queue":"kinkvault-native-jobs-dead"}]},
        "triggers":{"crons":["*/5 * * * *"]},
        "vars":{
            "PREVIEW_URL": "https://kinkvault-cloud-preview.zoeschlucas.workers.dev",
            "PUBLIC_APP_URL": "https://kinkvault.online",
            "NATIVE_RELEASE": "1",
            "GIT_SHA": sha,
            "DB_NAME": "kinkvault",
            "KV_DISTRIBUTED_JOBS": os.environ.get("KV_DISTRIBUTED_JOBS", "1"),
            "KV_FAST_FEED": os.environ.get("KV_FAST_FEED", "1"),
            "KSI_INDEX": os.environ.get("KSI_INDEX", "v2"),
        },
        "routes":[{"pattern":"kinkvault.online","custom_domain":True}],
        # Workers Builds runs `npx wrangler preview` on this branch. The block
        # is empty on purpose: routes, cron, and production data bindings stay
        # on the top-level config and are not copied into the preview.
        "previews":{}
    }
    # Preserve deployed Durable Object migration history and bindings permanently.
    # Consumer attachment remains opt-in independently of infrastructure.
    result["containers"].extend([
        {"class_name":"AIBackend","image":"./backend/Dockerfile","instance_type":"standard-2","max_instances":1},
        {"class_name":"MediaBackend","image":"./backend/Dockerfile","instance_type":"standard-4","max_instances":1},
    ])
    result["durable_objects"]["bindings"].extend([
        {"name":"AI_BACKEND","class_name":"AIBackend"},
        {"name":"MEDIA_BACKEND","class_name":"MediaBackend"},
    ])
    result["migrations"].append({"tag":"v2-processors","new_sqlite_classes":["AIBackend","MediaBackend"]})
    result["queues"]["producers"].extend([
        {"binding":"AI_JOBS","queue":"kinkvault-ai-jobs"},
        {"binding":"MEDIA_JOBS","queue":"kinkvault-media-jobs"},
    ])
    if os.environ.get("KV_ATTACH_PROCESSOR_CONSUMERS", "1") == "1":
        for role in ("ai", "media"):
            result["queues"]["consumers"].append({
                "queue": f"kinkvault-{role}-jobs", "max_batch_size": 1,
                "max_batch_timeout": 5, "max_retries": 5, "max_concurrency": 1,
                "dead_letter_queue": f"kinkvault-{role}-dead",
            })
    if overlay is not None:
        # Historical migration test fixture only. Production calls config() without an overlay.
        result["d1_databases"] = [
            {"binding":"RECOVERED","database_name":"kinkvault-recovery-dec02","database_id":BASE},
            {"binding":"PREVIEW","database_name":"kinkvault-preview-edits-dec04","database_id":overlay},
            {"binding":"SQL","database_name":"kinkvault-sql","database_id":"c31d8612-6372-4762-a14d-39aa6abd3d38"},
        ]
        result["vars"].update({
            "KV_DATABASE_BACKEND": os.environ.get("KV_DATABASE_BACKEND", "mongo"),
            "KV_ATLAS_WORKER_PROBE": os.environ.get("KV_ATLAS_WORKER_PROBE", "0"),
            "SQL_READ_COLLECTIONS": os.environ.get("SQL_READ_COLLECTIONS", "media"),
            "SQL_FEED_DIRECT": os.environ.get("SQL_FEED_DIRECT", "1"),
            "SQL_SHADOW_COLLECTIONS": os.environ.get("SQL_SHADOW_COLLECTIONS", "site_settings"),
        })
    return result

def run(*args,cwd=OUT,env=None):
    subprocess.run(args,cwd=cwd,env=env,check=True)

def audit_processor_startup():
    import ast
    source = OUT / "backend" / "server.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    hooks = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for decorator in node.decorator_list:
                if isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Attribute) and decorator.func.attr == "on_event" and decorator.args and isinstance(decorator.args[0], ast.Constant) and decorator.args[0].value == "startup":
                    hooks.append((node.lineno, node.name))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("on_event", "add_event_handler") and node.args and isinstance(node.args[0], ast.Constant) and node.args[0].value == "startup":
            hooks.append((node.lineno, node.func.attr))
    print("Processor startup audit (generated server.py):", sorted(set(hooks)), flush=True)
    # Startup audit reviewed; consumers are persistent, with explicit rollback override.
    if os.environ.get("KV_ATTACH_PROCESSOR_CONSUMERS", "1") == "1" and os.environ.get("KV_STARTUP_AUDIT_APPROVED", "1") != "1":
        raise RuntimeError("Processor startup audit approval required before attaching consumers")


def build():
    prepare(mongo_only=True)
    from cloudflare.status_components import install as install_status_components
    install_status_components(ROOT, OUT)
    shutil.copy(ROOT / "cloudflare" / "status-health.mjs", OUT / "status-health.mjs")
    warm_path = OUT / "warm-worker.mjs"
    warm = warm_path.read_text(encoding="utf-8")
    if "statusHealth" not in warm:
        imp = "import {getContainer} from '@cloudflare/containers';\n"
        if warm.count(imp) != 1:
            raise RuntimeError("warm worker import anchor changed")
        warm = warm.replace(imp, imp + "import {statusHealth} from './status-health.mjs';\n", 1)
        hook = "  async fetch(req, env, ctx) {\n"
        if warm.count(hook) != 1:
            raise RuntimeError("warm worker fetch anchor changed")
        warm = warm.replace(hook, hook + "    if (new URL(req.url).pathname === '/api/health' && req.method === 'GET') {\n"
                            "      return withRevision(await statusHealth(req, env, (request) => original.fetch.call(original, request, env, ctx)), env);\n"
                            "    }\n", 1)
        warm_path.write_text(warm, encoding="utf-8")
    audit_processor_startup()
    run("node","--check","worker.mjs")
    run("node","--check","warm-worker.mjs")
    run("npm","install","--no-audit","--no-fund")
    generated=config()
    if generated["vars"].get("NATIVE_RELEASE")!="1" or not generated["vars"].get("GIT_SHA"):
        raise RuntimeError("Revision stamp missing from Wrangler config")
    if generated["name"]!="kinkvault-cloud-preview":
        raise RuntimeError("Refusing to change the production Worker name")
    if generated.get("previews")!={} or "routes" in generated["previews"] or "triggers" in generated["previews"]:
        raise RuntimeError("Preview config must stay empty so it does not take production routes or cron")
    (OUT/"wrangler.json").write_text(json.dumps(generated,indent=2))
    # Workers Builds runs `npx wrangler preview` from the repo root. Wrangler
    # follows .wrangler/deploy/config.json to the config this build just wrote.
    redirect=ROOT/".wrangler"/"deploy"
    redirect.mkdir(parents=True,exist_ok=True)
    (redirect/"config.json").write_text(json.dumps({"configPath":"../../.cloud-native/wrangler.json"})+"\n")
    # `cd .cloud-native && npx wrangler deploy` also walks parent directories.
    # A redirect next to wrangler.json is found first and points at that same
    # file, so the parent redirect cannot replace the production config.
    local=OUT/".wrangler"/"deploy"
    local.mkdir(parents=True,exist_ok=True)
    (local/"config.json").write_text(json.dumps({"configPath":"../../wrangler.json"})+"\n")
    front=OUT/"frontend"
    # Internal build changelog: commit identifiers and dates only, no private commit messages.
    try:
        history = subprocess.check_output(["git","log","-30","--format=%h %cs"],cwd=ROOT,text=True,timeout=10)
    except (OSError, subprocess.SubprocessError):
        history = "Git history unavailable in build checkout.\
"
    (OUT/"BUILD_CHANGELOG.txt").write_text(history,encoding="utf-8")
    vite_frontend(front)
    run("npm","install","--legacy-peer-deps","--no-audit","--no-fund",cwd=front)
    env=dict(os.environ,REACT_APP_BACKEND_URL="",CI="false",GENERATE_SOURCEMAP="false",DISABLE_ESLINT_PLUGIN="true",NODE_OPTIONS="--max-old-space-size=4096")
    run("npm","run","build",cwd=front,env=env)
    if not (front/"build/index.html").is_file():raise RuntimeError("Frontend build missing")
    run(sys.executable,"-m","compileall","-q","backend")
    print("KinkVault cloud build prepared. Existing runtime secrets must remain on the Worker.")


def vite_frontend(front):
    """Build the generated frontend with Vite instead of CRA/craco (Dec 16 2026)."""
    shutil.copyfile(ROOT / "frontend" / "vite.config.mjs", front / "vite.config.mjs")
    html = (front / "public" / "index.html").read_text(encoding="utf-8")
    html = html.replace("%PUBLIC_URL%", "")
    if 'src="/src/index.js"' not in html:
        html = html.replace("</body>", '    <script type="module" src="/src/index.js"></script>\n    </body>', 1)
    (front / "index.html").write_text(html, encoding="utf-8")
    pkg_path = front / "package.json"
    pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
    pkg["scripts"] = {"start": "vite", "build": "vite build", "preview": "vite preview"}
    # Patched releases (same majors) for the generated production frontend.
    if "axios" in pkg.get("dependencies", {}):
        pkg["dependencies"]["axios"] = "1.22.0"
    if "react-router-dom" in pkg.get("dependencies", {}):
        pkg["dependencies"]["react-router-dom"] = "7.18.7"
    for section in ("dependencies", "devDependencies"):
        for name in ("react-scripts", "cra-template", "@craco/craco", "@emergentbase/visual-edits", "zod", "@hookform/resolvers", "date-fns", "dayjs", "lodash", "swr",
                     "@types/lodash", "dotenv", "eslint-plugin-import", "eslint-plugin-jsx-a11y",
                     "@babel/plugin-proposal-private-property-in-object"):
            pkg.get(section, {}).pop(name, None)
    pkg.setdefault("devDependencies", {}).update({"vite": "8.4.4", "@vitejs/plugin-react": "6.3.1"})
    pkg.pop("overrides", None)
    pkg.pop("resolutions", None)
    pkg_path.write_text(json.dumps(pkg, indent=2) + "\n", encoding="utf-8")

if __name__=="__main__":
    if "--prepare-mongo-only" in sys.argv:prepare(mongo_only=True)
    elif "--prepare-only" in sys.argv:prepare()
    else:build()
