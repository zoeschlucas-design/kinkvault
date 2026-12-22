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
target = yaml.safe_load(Path("ios/project.yml").read_text())["targets"]["KinkVault"]
assert flow["environment"]["ios_signing"]["bundle_identifier"] == target["settings"]["base"]["PRODUCT_BUNDLE_IDENTIFIER"]
for step in flow["scripts"]:
    subprocess.run(["bash", "-n"], input=step["script"], text=True, check=True)
for path in Path("ios/App").rglob("Contents.json"):
    json.loads(path.read_text())
print("Preview filtering, YAML, shell syntax and icon metadata passed")
