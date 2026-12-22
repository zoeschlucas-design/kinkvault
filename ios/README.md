# KinkVault for iPhone

The SwiftUI target uses https://kinkvault.online/api. The default workflow creates an internal-only TestFlight archive. It does not deploy the backend or publish a public App Store release.

## Build

1. Pushes to ios/internal-testflight request an internal device build when the Codemagic GitHub webhook is connected. For a manual build, select the main KinkVault repository in Codemagic, branch `ios/internal-testflight`, workflow `ios-internal`. Check the main app record and profile use `online.kinkvault.app` and that OriDeploy can upload to that app. Keep the admin profile separate.
2. Use a build number higher than the previous upload for this version. Codemagic copies the 1024 px icon from the frontend, generates the Xcode project and signs the IPA. The iPhone target requires iOS 16 or later.
3. After processing, complete export compliance in App Store Connect and assign the build to the internal test group. The workflow does not submit to external beta or public review.

## Authentication and rollout

The client includes the archive Origin on every write, uses bearer tokens in memory and refuses API redirects. Email and password login uses the existing auth/login response. A missing mobile/me capability endpoint leaves the app in compatibility mode. Relaunch requires login. Verify the sign-in error displayed on the phone if production rejects a request. Google sign-in and a separate app-specific PIN are not included. Lock uses the iPhone's own biometric or passcode authentication.

The website and app use the same production Cloudflare Worker and MongoDB database. The production source is on the cloudflare-performance branch. Commit 99a784a installs cloudflare/mobile.py through cloudflare/mobile_install.py in cloudflare_build.py. The backend directory on this iOS branch is a local reference for tests. Do not deploy it over the live site. Keep the Cloudflare branch's privacy checks and production build hooks when changing the API.

An anonymous GET to /api/mobile/me should return 401. A signed-in request must return 200 and the signed-in user ID. After a server update, use More → Settings → Retry mobile connection or sign out and back in. Older TestFlight builds require a fresh sign-in. A 404 indicates the route is missing. Network failures can also cause compatibility mode. The app keeps basic member features and admin-only moderation in that mode.

## Media and privacy

Unreviewed media shows a pending preview. Inspect the actual item using the web moderation tools first. On iPhone, open More → Admin → Media approvals or Story approvals. Search by ID or title. Approve only the reviewed revision or mark it web only to display the rope card. A post's menu also links to its review page. This release uses manual review. Approval binds to the title, storage keys and story text. A key change or revocation removes it on refresh. Do not overwrite the same key with different content. Previously downloaded bytes cannot be recalled. The older saved-thumbnail API does not grant full-media approval. All moderation routes require server-side admin authorization. Text comments, names and messages are user generated and require moderation. Review the full service against Apple's rules before considering public distribution.

Private collections are account-scoped. Incognito pauses new watch events and activity visibility. It does not erase past history, operational logs or interactions. JSON export contains account details, post metadata, authored stories and messages, saved lists and interaction history. It excludes binary media and credentials.

Account deletion requires the exact username and the acting member's password. Administrator accounts are protected. There is no undo period. Access is disabled immediately, then a worker removes primary account records and queues storage cleanup. Storage failures are retried. Monitor mobile_files and the maintenance logs. Audit entries, report details, third-party services, CDN caches, backups and ancillary import or billing records require separate retention handling. Verify storage ownership and any shared objects in staging before enabling production erasure.

## Optional Apple notifications

In Apple Developer enable Push Notifications for the app and regenerate the distribution profile. Set ENABLE_APPLE_PUSH=1 in Codemagic only with that profile. Configure APNS_TEAM_ID, APNS_KEY_ID and APNS_PRIVATE_KEY in the backend secret store. Never commit signing keys. Register from Settings on the device. Delivery is bound to an active session. The default build has in-app notifications only.

## Validation

Run `python ios/check.py` at the repository root with PyYAML installed. Run `python tests/mobile_integration.py` from backend with its dependencies, Python 3.11+ and mongomock-motor installed. This standalone integration process uses a mock database and storage and intentionally fails one upload before retrying.

In TestFlight verify the gate and email login, all seven navigation controls, small-screen text, keyboard avoidance, quick lock, app switcher privacy, review and revocation, media playback and paging, collection isolation, message requests, interrupted upload and scheduled release. Check compatibility mode separately. Use disposable staging records for all destructive tests.

## Photo Library uploads

On iOS 16 and later the system Photos picker grants access to one selected photo or video at a time. It does not request full library access. The app keeps a protected temporary copy during the upload. JPEG and PNG files retain their original metadata. HEIC and other supported still images are rendered to an upright JPEG with a maximum edge of 8192 pixels. Live Photos import as stills. MOV and MP4 video transfers use files. The title and final publication confirmation are still required.

For device verification, cancel the picker, select an iCloud-only HEIC, and check that upload stays disabled until import finishes and a title is present. Replace the choice with a large video, pause and resume, and test switching to Browse Files. Verify scheduling with a disposable staging post.
