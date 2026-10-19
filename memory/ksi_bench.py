import os, time, random, sys
sys.path.insert(0, "/app/backend")
from dotenv import load_dotenv; load_dotenv("/app/backend/.env")
from pymongo import MongoClient
import ksi, math
db = MongoClient(os.environ["MONGO_URL"])["kv_bench_tmp"]
N = int(sys.argv[1])
if db.ksi_embeddings.count_documents({}) != N:
    db.ksi_embeddings.drop(); db.ksi_content.drop(); db.ksi_content_concept.drop()
    db.ksi_embeddings.create_index([("media_id",1),("scope",1)])
    keys = [f"c{i}" for i in range(80)]
    emb, cont, cc = [], [], []
    for i in range(N):
        mid = f"m{i}"
        emb.append({"media_id": mid, "scope": "content", "vector": [random.random() for _ in range(3072)], "created_at": f"2026-01-01T00:{i%60:02d}"})
        ks = random.sample(keys, 5)
        cont.append({"media_id": mid, "status": "indexed", "concept_dna": {"material": {k: random.random() for k in ks}}})
        cc += [{"media_id": mid, "concept_key": k, "state": "PROBABLE", "confidence": 0.7} for k in ks]
        if len(emb) == 500:
            db.ksi_embeddings.insert_many(emb); emb = []
    if emb: db.ksi_embeddings.insert_many(emb)
    db.ksi_content.insert_many(cont); db.ksi_content_concept.insert_many(cc)
liked = [f"m{i}" for i in range(20)]
t = time.time(); ksi.VECTORS.sync(db, True); print("cold vector load", round(time.time()-t, 2), "s")
t = time.time(); out, _ = ksi.recommend(db, liked, [], [], 40); print("NEW recommend", round(time.time()-t, 3), "s", len(out))
# old algorithm for comparison
def cos(a,b):
    dot=sum(x*y for x,y in zip(a,b)); return dot/(math.sqrt(sum(x*x for x in a))*math.sqrt(sum(y*y for y in b)))
t=time.time()
vecs=[e["vector"] for e in db.ksi_embeddings.find({"media_id":{"$in":liked}})]
cen=[sum(v[i] for v in vecs)/len(vecs) for i in range(3072)]
for c in db.ksi_content.find({}):
    e=db.ksi_embeddings.find_one({"scope":"content","media_id":c["media_id"]}); cos(cen,e["vector"])
print("OLD recommend", round(time.time()-t,2), "s")
