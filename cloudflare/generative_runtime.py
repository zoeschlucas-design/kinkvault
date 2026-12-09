"""KV-008 generative detail: install Real-ESRGAN + GFPGAN into the generated backend.

Kept apart from super_resolution_runtime.py so the two can change independently.
Runs after install_super_resolution: adds the onnxruntime requirement, the model
files and generative_enhance.py, a tiny hook that passes --generative to the
super-resolution subprocess when the admin setting is on (default on), a record
of which model enhanced each file, and the admin toggle. Originals, revert,
thumbnail refresh and privacy are untouched.
"""
import shutil

REQUIREMENT = "onnxruntime==1.32.0\n"
MARKER = "# ---- KSI (KinkVault Semantic Index)"
RUNTIME = r'''
# ---- Generative detail (KV-008): Real-ESRGAN + GFPGAN for photos, default on.
import generative_enhance as _gen


def _gen_conf(sync=None):
    if sync is None:
        sync = sync_db()
    return _gen.settings(sync.sr_settings.find_one({"_id": "super_resolution"}) or {})


def _gen_args():
    try:
        conf = _gen_conf()
    except Exception as e:
        logger.warning(f"generative settings unreadable, using defaults: {e}")
        conf = _gen.settings({})
    return ["--generative", "--strength", f"{conf['strength']:.2f}"] if conf["generative"] else []


def _gen_model(run):
    out = (getattr(run, "stdout", b"") or b"").decode("utf-8", "ignore")
    return _gen.MODEL_LABEL if _gen.MODEL_LABEL in out else SR_MODEL


class GenSettingsReq(BaseModel):
    generative: Optional[bool] = None
    strength: Optional[float] = None


@api_router.get("/admin/enhance-media/generative")
async def admin_gen_settings(admin: dict = Depends(require_admin)):
    conf = await run_in_threadpool(_gen_conf)
    done = await db.media.count_documents({"sr.status": "enhanced", "sr.model": _gen.MODEL_LABEL})
    return {"generative": conf["generative"], "strength": conf["strength"], "model": _gen.MODEL_LABEL, "enhanced": done}


@api_router.post("/admin/enhance-media/generative")
async def admin_gen_settings_save(req: GenSettingsReq, admin: dict = Depends(require_admin)):
    update = {}
    if req.generative is not None:
        update["generative"] = bool(req.generative)
    if req.strength is not None:
        update["generative_strength"] = min(1.0, max(0.0, float(req.strength)))
    if update:
        await db.sr_settings.update_one({"_id": "super_resolution"}, {"$set": update}, upsert=True)
    return await admin_gen_settings(admin)


'''
HOOK_OLD = "str(SR_SCRIPT), kind, str(local), str(out)]"
HOOK_NEW = "str(SR_SCRIPT), kind, str(local), str(out), *_gen_args()]"
RECORD_OLD = 'record = {"status": "enhanced", "model": SR_MODEL,'
RECORD_NEW = 'record = {"status": "enhanced", "model": _gen_model(run),'


def _once(source, old, new, label):
    if source.count(old) != 1:
        raise RuntimeError(f"Generative patch target changed: {label} ({source.count(old)} matches)")
    return source.replace(old, new, 1)


def patch_server(server):
    server = _once(server, HOOK_OLD, HOOK_NEW, "super-resolution subprocess")
    server = _once(server, RECORD_OLD, RECORD_NEW, "enhanced record model")
    return _once(server, MARKER, RUNTIME + MARKER, "runtime marker")


def patch_admin(admin_text):
    admin_text = _once(admin_text, 'import EnhanceBackfill from "../components/EnhanceBackfill";\n',
                       'import EnhanceBackfill from "../components/EnhanceBackfill";\n'
                       'import GenerativeDetail from "../components/GenerativeDetail";\n', "admin import")
    return _once(admin_text, "      <EnhanceBackfill />\n", "      <EnhanceBackfill />\n      <GenerativeDetail />\n", "admin slot")


def install_generative(root, out):
    backend = out / "backend"
    shutil.copy(root / "cloudflare" / "generative_enhance.py", backend / "generative_enhance.py")
    for folder, names in (("realesrgan", ("realesr-general-x4v3.onnx", "LICENSE")),
                          ("yunet", ("face_detection_yunet_2023mar.onnx", "LICENSE"))):
        target = backend / "models" / folder
        target.mkdir(parents=True, exist_ok=True)
        for name in names:
            shutil.copy(root / "scripts" / "models" / folder / name, target / name)
    server = backend / "server.py"
    server.write_text(patch_server(server.read_text(encoding="utf-8")), encoding="utf-8")
    req = backend / "requirements-test.txt"
    text = req.read_text(encoding="utf-8")
    if REQUIREMENT not in text:
        req.write_text(text.rstrip("\n") + "\n" + REQUIREMENT, encoding="utf-8")
    shutil.copy(root / "frontend" / "src" / "components" / "GenerativeDetail.jsx",
                out / "frontend" / "src" / "components" / "GenerativeDetail.jsx")
    admin = out / "frontend" / "src" / "pages" / "Admin.jsx"
    admin.write_text(patch_admin(admin.read_text(encoding="utf-8")), encoding="utf-8")
