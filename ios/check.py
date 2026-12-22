"""Run from repository root without a database or Apple SDK."""
import ast
import json
from pathlib import Path
import subprocess
import yaml

server = Path("backend/server.py")
tree = ast.parse(server.read_text())
functions = [n for n in tree.body if isinstance(n, ast.FunctionDef)
             and n.name in {"media_url", "ios_saved_card"}]
scope = {}
exec(compile(ast.Module(body=functions, type_ignores=[]), str(server), "exec"), scope)
card = scope["ios_saved_card"]
item = dict(_id="123", thumb_path="thumbs/a.jpg", media_type="image",
            storage_path="original.jpg", title="private")
hidden = {"id": "123", "ios_preview": None}
assert card(item) == hidden
item["ios_reviewed_thumb"] = item["thumb_path"]
assert card(item) == {"id": "123", "ios_preview": "/api/files/thumbs/a.jpg"}
for flag in ["hidden", "is_private", "moderation_removed", "is_deleted"]:
    assert card({**item, flag: True}) == hidden
for change in [{"thumb_path": "new.jpg"}, {"media_type": "video"}, {"thumb_path": None}]:
    assert card({**item, **change}) == hidden

flow = yaml.safe_load(Path("codemagic.yaml").read_text())["workflows"]["ios-internal"]
assert flow["triggering"]["events"] == ["push"]
assert flow["triggering"]["branch_patterns"] == [{"pattern": "ios/internal-testflight", "include": True, "source": True}]
assert flow["publishing"]["app_store_connect"]["submit_to_app_store"] is False
target = yaml.safe_load(Path("ios/project.yml").read_text())["targets"]["KinkVault"]
assert flow["environment"]["ios_signing"]["bundle_identifier"] == target["settings"]["base"]["PRODUCT_BUNDLE_IDENTIFIER"]
for step in flow["scripts"]:
    subprocess.run(["bash", "-n"], input=step["script"], text=True, check=True)
for path in Path("ios/App").rglob("Contents.json"):
    json.loads(path.read_text())
print("Preview filtering, YAML, shell syntax and icon metadata passed")

import tempfile
import shutil
import plistlib
from xml.etree import ElementTree

app = Path("ios/App")
for font in target["info"]["properties"]["UIAppFonts"]:
    assert (app / "Fonts" / font).is_file()
for icon in (app / "Assets.xcassets").glob("*.imageset"):
    filename = json.loads((icon / "Contents.json").read_text())["images"][0]["filename"]
    if filename.endswith(".png"):
        assert (icon / filename).read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    else:
        ElementTree.parse(icon / filename)
assert plistlib.loads(Path("ios/Push.entitlements").read_bytes())["aps-environment"] == "production"
with tempfile.TemporaryDirectory() as temp:
    for file in ["enable_push.py", "project.yml"]:
        shutil.copy(Path("ios") / file, temp)
    subprocess.run(["python3", "enable_push.py"], cwd=temp, check=True)
    settings = yaml.safe_load((Path(temp) / "project.yml").read_text())["targets"]["KinkVault"]["settings"]["base"]
    assert settings["CODE_SIGN_ENTITLEMENTS"] == "Push.entitlements"
    assert "APPLE_PUSH" in settings["SWIFT_ACTIVE_COMPILATION_CONDITIONS"]
source = (app / "KinkVault.swift").read_text()
assert 'request.setValue("https://kinkvault.online", forHTTPHeaderField: "Origin")' in source
assert "auth/login" in source and "mobile/me" in source
print("Checked bundled resources, Apple push variant and sign-in header")

import re
web = (app / "SharedFrontend.swift").read_text()
rules = json.loads(web.split('#"""', 1)[1].split('"""#', 1)[0])
def blocked(url, kind):
    state = False
    for rule in rules:
        trigger = rule["trigger"]
        if kind in trigger.get("resource-type", [kind]) and re.search(trigger["url-filter"], url):
            state = rule["action"]["type"] == "block"
    return state

origin = "https://kinkvault.online"
for kind in ("image", "media"):
    assert blocked(origin+"/api/files/unreviewed", kind)
    assert blocked(origin+"/api/chat-files/unreviewed", kind)
    assert blocked(origin+".example.org/api/mobile/visual/id", kind)
    assert not blocked(origin+"/api/mobile/visual/id?index=0", kind)
assert not blocked(origin+"/iphone-rope.svg", "image")
assert "SharedFrontend()" in source and "HttpOnly" in source and "cookie.isHTTPOnly" in web
assert ".nonPersistent()" in web and "KinkVaultNative/1" in web
print("Checked shared frontend session and media rule patterns")

# Reassess this declaration if the app adds non-exempt cryptography.
assert target["info"]["properties"]["ITSAppUsesNonExemptEncryption"] is False
print("Checked export compliance declaration")
