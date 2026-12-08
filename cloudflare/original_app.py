"""Package the original application without editing its source files."""
import json
import shutil


def install_original_app(root, out):
    target = out / "backend"
    for path in target.glob("*.py"):
        path.unlink()
    for source in (root / "backend").glob("*.py"):
        shutil.copyfile(source, target / source.name)
    shutil.copyfile(root / "cloudflare" / "original_asgi.py", target / "cloudflare_asgi.py")

    dependencies = target / "requirements-test.txt"
    with dependencies.open("a", encoding="utf-8") as requirements:
        requirements.write("resend==2.35.0\nstripe>=12,<18\ndiscord.py==2.7.1\ngoogle-genai==2.9.0\n")

    dockerfile = target / "Dockerfile"
    entrypoint = dockerfile.read_text(encoding="utf-8")
    if entrypoint.count('"server:app"') != 1:
        raise RuntimeError("Unexpected Cloudflare container entry point")
    dockerfile.write_text(entrypoint.replace('"server:app"', '"cloudflare_asgi:app"'), encoding="utf-8")

    shutil.rmtree(out / "frontend")
    shutil.copytree(
        root / "frontend", out / "frontend",
        ignore=shutil.ignore_patterns(".env", ".env.*", "node_modules", "build", "wrangler.jsonc", "package-lock.json"),
    )
    package = out / "frontend" / "package.json"
    manifest = json.loads(package.read_text(encoding="utf-8"))
    manifest.setdefault("devDependencies", {})["ajv"] = "8.17.1"
    package.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    worker = out / "worker.mjs"
    script = worker.read_text(encoding="utf-8")
    previous = "'VAPID_PUBLIC_KEY','VAPID_PRIVATE_KEY','VAPID_SUBJECT'"
    integrations = (
        "R2_PUBLIC_BASE", "ADMIN_EMAIL", "RESEND_API_KEY", "SENDER_EMAIL",
        "DISCORD_CLIENT_ID", "DISCORD_CLIENT_SECRET", "STRIPE_SECRET_KEY",
        "STRIPE_WEBHOOK_SECRET", "EMERGENT_LLM_KEY", "GEMINI_API_KEY",
        "CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN", "CLOUDFLARE_VISION_MODEL",
    )
    if script.count(previous) != 1:
        raise RuntimeError("Unexpected Cloudflare environment allowlist")
    worker.write_text(
        script.replace(previous, previous + "," + ",".join(repr(name) for name in integrations)),
        encoding="utf-8",
    )
