# KinkVault for iPhone

This branch opens native SwiftUI screens after sign-in. Profile.swift and Navigation.swift adapt Profile.jsx, Layout.jsx and neon-vault.css from website revision 106aa4b. ProfileHero comes from the website’s hero-87.webp. The native app uses the same authenticated backend and keeps the website deployment independent.

Home highlights up to five approved photos from the personalized feed. Archive months come from /archive/months. Feed and grid previews request a bounded thumbnail from /mobile/visual and use an in-memory cache cleared on refresh, sign-out and backgrounding. Full photos are fetched separately for pinch and double-tap zoom. Admin scan counts include historical revisions. The web and native clients share backend data, with independent presentation code.

The SwiftUI target uses https://kinkvault.online/api. The default workflow creates an internal-only TestFlight archive. It does not deploy the backend or publish a public App Store release.

## Build

1. Pushes to ios/internal-testflight request an internal device build when the Codemagic GitHub webhook is connected. For a manual build, select the main KinkVault repository in Codemagic, branch `ios/internal-testflight`, workflow `ios-internal`. Check the main app record and profile use `online.kinkvault.app` and that OriDeploy can upload to that app. Keep the admin profile separate.
2. Use a build number higher than the previous upload for this version. Codemagic copies the 1024 px icon from the frontend, generates the Xcode project and signs the IPA. The iPhone target requires iOS 16 or later.
3. After processing, check the internal test group. Codemagic verifies the export declaration in the IPA before uploading. The workflow does not submit to external beta or public review.

## Authentication and rollout

The client includes the archive Origin on every write, uses bearer tokens in memory and refuses API redirects. Email and password login uses the existing auth/login response. A missing mobile/me capability endpoint leaves the app in compatibility mode. Relaunch requires login. Verify the sign-in error displayed on the phone if production rejects a request. Google sign-in and a separate app-specific PIN are not included. Lock uses the iPhone's own biometric or passcode authentication.

The website and app use the same production Cloudflare Worker and MongoDB database. The production source is on the cloudflare-performance branch. Commit 99a784a installs cloudflare/mobile.py through cloudflare/mobile_install.py in cloudflare_build.py. The backend directory on this iOS branch is a local reference for tests. Do not deploy it over the live site. Keep the Cloudflare branch's privacy checks and production build hooks when changing the API.

An anonymous GET to /api/mobile/me must return 401. Check the signed-in identity after deployment and confirm that the native tab bar appears.

## Media and privacy

The app uses /api/mobile/library for screened posts and /api/mobile/visual/{id} for approved avatars and covers. Sign in with a test account and verify the fallback banner and initials, photo replacement, pull to refresh, restricted profiles, member actions, sign-out and account switching. Profile images publish on the website when confirmed. Only cleared images are available to the native client.

Private collections are account-scoped. Incognito pauses new watch events and activity visibility. It does not erase past history, operational logs or interactions. JSON export contains account details, post metadata, authored stories and messages, saved lists and interaction history. It excludes binary media and credentials.

Account deletion requires the exact username and the acting member's password. Administrator accounts are protected. There is no undo period. Access is disabled immediately, then a worker removes primary account records and queues storage cleanup. Storage failures are retried. Monitor mobile_files and the maintenance logs. Audit entries, report details, third-party services, CDN caches, backups and ancillary import or billing records require separate retention handling. Verify storage ownership and any shared objects in staging before enabling production erasure.

## Optional Apple notifications

In Apple Developer enable Push Notifications for the app and regenerate the distribution profile. Set ENABLE_APPLE_PUSH=1 in Codemagic only with that profile. Configure APNS_TEAM_ID, APNS_KEY_ID and APNS_PRIVATE_KEY in the backend secret store. Never commit signing keys. Register from Settings on the device. Delivery is bound to an active session. The default build has in-app notifications only.

## Validation

Run `python ios/check.py` at the repository root with PyYAML installed. Run `python tests/mobile_integration.py` from backend with its dependencies, Python 3.11+ and mongomock-motor installed. This standalone integration process uses a mock database and storage and intentionally fails one upload before retrying.

In TestFlight verify the gate and email login, all seven navigation controls, small-screen text, keyboard avoidance, quick lock, app switcher privacy, review and revocation, media playback and paging, collection isolation, message requests, interrupted upload and scheduled release. Verify raw files, external media and cross-origin navigation remain blocked. Use disposable staging records for all destructive tests.

## Messages

Production 106aa4b adds a native chat handoff, the shared typing endpoint and on-demand private attachment screening. Test the native Messages tab and a profile conversation with two accounts on iPhone and web. Typing expires after six seconds. The latest outgoing message shows the read time when shared. Incognito and hidden activity suppress these signals. Verify an empty caption, retry after a failed transfer, a revoked conversation and lock during preview. Native attachments are limited to one file of up to 25 MiB per message. PDF, TXT and ZIP are downloaded without inline preview or malware scanning. Photos and videos open in Quick Look after clearance.

## Photo Library uploads

In the native upload tool on iOS 16 and later the system Photos picker grants access to one selected photo or video at a time. It does not request full library access. The app keeps a protected temporary copy during the upload. JPEG and PNG files retain their original metadata. HEIC and other supported still images are rendered to an upright JPEG with a maximum edge of 8192 pixels. Live Photos import as stills. MOV and MP4 video transfers use files. The title and final publication confirmation are still required.

For device verification, cancel the picker, select an iCloud-only HEIC, and check that upload stays disabled until import finishes and a title is present. Replace the choice with a large video, pause and resume, and test switching to Browse Files. Verify scheduling with a disposable staging post.
