# ECOSMART RWANDA – mobile app (Flutter, Android)

One app for every field role. Navigation is built from the signed-in user's role and every screen uses the real REST API.

| Role | Tabs |
|---|---|
| Household | My bins (gauge, history chart, pickup request) · History · Schedule · Service requests |
| Waste collector | Tasks (accept → on the way → confirm with QR/weight → transfer) · Main bins · History |
| Main bin manager | Main bins (request truck, incoming transfers) · Truck requests · Transfers |
| Driver | Assignments (accept → depart → pickup → delivery) · Route map · Trip history |
| Zone manager / admin / staff | Overview KPIs & performance · Requests (assign/cancel) · Households · Main bins |
| All | Splash, onboarding, login, registration, forgot/reset password, profile, notifications, settings, offline sync, help |

## Structure

```
lib/
  core/        config (API_BASE_URL), theme (brand colours), formatters
  models/      user/roles, bins & readings, collections, transfers, notifications…
  services/    api_client (JWT + refresh, secure storage), repository, offline_queue, push_service (FCM)
  providers/   auth_provider
  widgets/     gauge, status chips, bin cards, async/empty/error views, dialogs
  screens/     common/, household/, collector/, main_bin_manager/, driver/, zone_manager/
```

## Run

```bash
flutter pub get
flutter run --dart-define=API_BASE_URL=http://10.0.2.2:8000   # emulator → Django on the host
flutter test && flutter analyze
flutter build apk --release --dart-define=API_BASE_URL=https://your-server
```

## Offline behaviour

Collector and driver actions (accept, on the way, collect, transfer, pickup, delivery) go through `OfflineQueue`.
On a network failure they are stored with a `client_event_id` and the original time, then replayed in order when
connectivity returns. The server ignores duplicates. Business-rule errors are shown immediately and are never queued.
Failed replays stay visible under *Profile → Offline sync* for retry or discard.

## Push notifications

`PushService` initialises Firebase only when `android/app/google-services.json` is present and the Google Services
Gradle plugin is enabled (see `docs/deployment.md`). Without it the app uses in-app notifications from the API.
No Firebase server credentials are ever bundled in the app.
