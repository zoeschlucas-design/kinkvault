# KinkVault for iPhone

The SwiftUI target uses https://kinkvault.online/api. The default workflow creates an internal-only TestFlight archive. It does not deploy the backend or publish a public App Store release.

## Build

1. Select the main KinkVault repository in Codemagic, branch `ios/internal-testflight`, workflow `ios-internal`. Check the main app record and profile use `online.kinkvault.app` and that OriDeploy can upload to that app. Keep the admin profile separate.
2. Use a build number higher than the previous upload for this version. Codemagic copies the 1024 px icon from the frontend, generates the Xcode project and signs the IPA. The iPhone target requires iOS 16 or later.
3. After processing, complete export compliance in App Store Connect and assign the build to the internal test group. The workflow does not submit to external beta or public review.

## Authentication and rollout

The client includes the archive Origin on every write, uses bearer tokens in memory and refuses API redirects. Email and password login uses the existing auth/login response. A missing mobile/me capability endpoint leaves the app in compatibility mode. Relaunch requires login. Verify the sign-in error displayed on the phone if production rejects a request. Google sign-in and a separate app-specific PIN are not included. Lock uses the iPhone's own biometric or passcode authentication.

Compatibility mode uses existing feed, archive, search, messaging, profile editing and notification endpoints. It deliberately shows placeholders for unreviewed media, even if the web API returns file paths. The production site can differ from this repository. The live Cloudflare deployment is managed separately. Before enabling new routes, reconcile its deployed API and database schema with these changes in staging. Do not replace a production deployment package blindly.

The additional API in backend/mobile.py is registered by backend/server.py. Deploy these files together with push.py, apns.py and the updated requirements. Allow the API startup indexes and maintenance task to run. Test first on a copy with disposable accounts, mail and storage. Session identifiers are stored in device_sessions. Existing signed tokens get revocable records until their original expiry. Roll all replicas together for consistent revocation.

## Media and privacy

The mobile library defaults to web-only placeholders. Inspect the actual item in the web moderation tools first. In the iPhone profile under Moderation, look up the media or story by ID and approve only the reviewed revision. Approval binds to the title, storage keys and story text. A key change or revocation removes it on refresh. Do not overwrite the same key with different content. Previously downloaded bytes cannot be recalled. The older saved-thumbnail API does not grant full-media approval. All moderation routes require server-side admin authorization. Text comments, names and messages are user generated and require moderation. Review the full service against Apple's rules before considering public distribution.

Private collections are account-scoped. Incognito pauses new watch events and activity visibility. It does not erase past history, operational logs or interactions. JSON export contains account details, post metadata, authored stories and messages, saved lists and interaction history. It excludes binary media and credentials.

Account deletion requires the exact username and the acting member's password. Administrator accounts are protected. There is no undo period. Access is disabled immediately, then a worker removes primary account records and queues storage cleanup. Storage failures are retried. Monitor mobile_files and the maintenance logs. Audit entries, report details, third-party services, CDN caches, backups and ancillary import or billing records require separate retention handling. Verify storage ownership and any shared objects in staging before enabling production erasure.

## Optional Apple notifications

In Apple Developer enable Push Notifications for the app and regenerate the distribution profile. Set ENABLE_APPLE_PUSH=1 in Codemagic only with that profile. Configure APNS_TEAM_ID, APNS_KEY_ID and APNS_PRIVATE_KEY in the backend secret store. Never commit signing keys. Register from Profile on the device. Delivery is bound to an active session. The default build has in-app notifications only.

## Validation

Run `python ios/check.py` at the repository root with PyYAML installed. Run `python tests/mobile_integration.py` from backend with its dependencies, Python 3.11+ and mongomock-motor installed. This standalone integration process uses a mock database and storage and intentionally fails one upload before retrying.

In TestFlight verify the gate and email login, all seven navigation controls, small-screen text, keyboard avoidance, quick lock, app switcher privacy, review and revocation, media playback and paging, collection isolation, message requests, interrupted upload and scheduled release. Check compatibility mode separately. Use disposable staging records for all destructive tests.
