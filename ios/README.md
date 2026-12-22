# KinkVault internal iPhone build

This SwiftUI target uses the production API at kinkvault.online. It supports existing accounts, in-memory sign-in, activity visibility and the latest 30 saved entries. No registration, web view, external links or full media viewer are included. Pull down to refresh. Closing the process clears the session.

## Before running Codemagic

1. Confirm the main app identifier online.kinkvault.app in both project.yml and the root codemagic.yaml matches Apple Developer and an App Store Connect app record. Do not reuse the admin app ID.
2. Confirm the Codemagic team has the OriDeploy integration, an Apple Distribution certificate and matching App Store provisioning profile. Choose a build number above previous uploads.
3. Run ios-internal from the branch containing these files. Codemagic generates the project with XcodeGen and copies the existing 1024 px icon. It exports an internal-only IPA and uploads to App Store Connect without external beta or public review submission. After processing, assign the build to an internal group if automatic distribution is off.
4. Test sign-in, activity changes, saved entries, sign-out, network loss and the app switcher on a physical device. Apple review and distribution eligibility remain separate questions.

## Preview review

Deploy the backend changes separately before using previews. An older server may return full web metadata. The app ignores those fields and displays placeholders when ios_preview is absent. The new GET /api/saved?ios=true returns only IDs and approved preview paths. This limits the native interface, not the member's existing web API permissions.

An authenticated administrator can PUT /api/admin/ios-preview/{media_id} with JSON {"reviewed_thumb":"exact storage path"} after inspecting that specific non-explicit image thumbnail. Use {"reviewed_thumb":null} to revoke. Approval assumes immutable thumbnail paths. Changed paths require fresh approval. Revocations apply on refresh and cannot retract downloaded bytes. No items are approved automatically.

Run python ios/check.py from the repository root with PyYAML installed for local checks.
