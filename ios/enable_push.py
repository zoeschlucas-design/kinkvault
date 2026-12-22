"""Codemagic runs this once in its checkout, only with a push-capable profile."""
from pathlib import Path

path = Path(__file__).with_name("project.yml")
spec = path.read_text()
anchor = '        SWIFT_VERSION: "5.0"'
if spec.count(anchor) != 1:
    raise RuntimeError("Check project settings before adding Apple push")
if "CODE_SIGN_ENTITLEMENTS:" not in spec:
    path.write_text(spec.replace(anchor, anchor + """
        CODE_SIGN_ENTITLEMENTS: Push.entitlements
        SWIFT_ACTIVE_COMPILATION_CONDITIONS: "$(inherited) APPLE_PUSH" """.rstrip()))
