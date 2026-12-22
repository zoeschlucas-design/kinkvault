# KinkVault for iPhone

SwiftUI handles age confirmation and email sign-in. Once signed in, the app displays the production KinkVault website in a private WebKit session. Settings → This iPhone opens native tools including device lock, notifications, account deletion, admin tools and a Photos picker. WebKit receives a secure HttpOnly session cookie scoped to /api. The shell requires the KinkVaultNative/1 bridge from production bfb58c4 or later and restricts media before loading the first page. Signing out or locking discards the web session. Save drafts before locking. The web age prompt can appear again after unlocking.

The SwiftUI target uses https://kinkvault.online/api. The default workflow creates an internal-only TestFlight archive. It does not deploy the backend or publish a public App Store release.

## Build

1. Pushes to ios/internal-testflight request an internal device build when the Codemagic GitHub webhook is connected. For a manual build, select the main KinkVault repository in Codemagic, branch `ios/internal-testflight`, workflow `ios-internal`. Check the main app record and profile use `online.kinkvault.app` and that OriDeploy can upload to that app. Keep the admin profile separate.
2. Use a build number higher than the previous upload for this version. Codemagic copies the 1024 px icon from the frontend, generates the Xcode project and signs the IPA. The iPhone target requires iOS 16 or later.
3. After processing, complete export compliance in App Store Connect and assign the build to the internal test group. The workflow does not submit to external beta or public review.

## Authentication and rollout

The client includes the archive Origin on every write, uses bearer tokens in memory and refuses API redirects. Email and password login uses the existing auth/login response. A missing mobile/me capability endpoint leaves the app in compatibility mode. Relaunch requires login. Verify the sign-in error displayed on the phone if production rejects a request. Google sign-in and a separate app-specific PIN are not included. Lock uses the iPhone's own biometric or passcode authentication.

The website and app use the same production Cloudflare Worker and MongoDB database. The production source is on the cloudflare-performance branch. Commit 99a784a installs cloudflare/mobile.py through cloudflare/mobile_install.py in cloudflare_build.py. The backend directory on this iOS branch is a local reference for tests. Do not deploy it over the live site. Keep the Cloudflare branch's privacy checks and production build hooks when changing the API.

An anonymous GET to /api/mobile/me must return 401. Check the signed-in identity after deployment and ensure that the website is sending the native ready message.

## Media and privacy

The shared frontend requests display states from /api/mobile/screen and uses /api/mobile/visual/{id} for authorized assets. The server checks the current revision on each load. Unknown items remain pending and restricted posts show the rope artwork. Website-hosted avatars and covers enter the scanner queue on demand. External photos and chat attachments without a screened route are unavailable. Keep storage keys immutable. Device controls are under Settings → This iPhone. Check moderation and Apple review requirements separately before public release.

Private collections are account-scoped. Incognito pauses new watch events and activity visibility. It does not erase past history, operational logs or interactions. JSON export contains account details, post metadata, authored stories and messages, saved lists and interaction history. It excludes binary media and credentials.

Account deletion requires the exact username and the acting member's password. Administrator accounts are protected. There is no undo period. Access is disabled immediately, then a worker removes primary account records and queues storage cleanup. Storage failures are retried. Monitor mobile_files and the maintenance logs. Audit entries, report details, third-party services, CDN caches, backups and ancillary import or billing records require separate retention handling. Verify storage ownership and any shared objects in staging before enabling production erasure.

## Optional Apple notifications

In Apple Developer enable Push Notifications for the app and regenerate the distribution profile. Set ENABLE_APPLE_PUSH=1 in Codemagic only with that profile. Configure APNS_TEAM_ID, APNS_KEY_ID and APNS_PRIVATE_KEY in the backend secret store. Never commit signing keys. Register from Settings on the device. Delivery is bound to an active session. The default build has in-app notifications only.

## Validation

Run `python ios/check.py` at the repository root with PyYAML installed. Run `python tests/mobile_integration.py` from backend with its dependencies, Python 3.11+ and mongomock-motor installed. This standalone integration process uses a mock database and storage and intentionally fails one upload before retrying.

In TestFlight verify the gate and email login, all seven navigation controls, small-screen text, keyboard avoidance, quick lock, app switcher privacy, review and revocation, media playback and paging, collection isolation, message requests, interrupted upload and scheduled release. Verify raw files, external media and cross-origin navigation remain blocked. Use disposable staging records for all destructive tests.

## Messages

Production 106aa4b adds a native chat handoff, the shared typing endpoint and on-demand private attachment screening. Test /chat and /chat/{conversation ID} with two accounts on iPhone and web. Typing expires after six seconds. The latest outgoing message shows the read time when shared. Incognito and hidden activity suppress these signals. Verify an empty caption, retry after a failed transfer, a revoked conversation and lock during preview. Native attachments are limited to one file of up to 25 MiB per message. PDF, TXT and ZIP are downloaded without inline preview or malware scanning. Photos and videos open in Quick Look after clearance.

## Photo Library uploads

In the native upload tool on iOS 16 and later the system Photos picker grants access to one selected photo or video at a time. It does not request full library access. The app keeps a protected temporary copy during the upload. JPEG and PNG files retain their original metadata. HEIC and other supported still images are rendered to an upright JPEG with a maximum edge of 8192 pixels. Live Photos import as stills. MOV and MP4 video transfers use files. The title and final publication confirmation are still required.

For device verification, cancel the picker, select an iCloud-only HEIC, and check that upload stays disabled until import finishes and a title is present. Replace the choice with a large video, pause and resume, and test switching to Browse Files. Verify scheduling with a disposable staging post.
