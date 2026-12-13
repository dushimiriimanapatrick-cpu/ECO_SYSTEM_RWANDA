# User Manual – ECOSMART RWANDA

Web dashboard: `https://<your server>/` · Mobile app: **ECOSMART RWANDA** (Android).
Sign in with the username and password from your administrator. Change the initial password when asked.

**Opening the app:** the ECO SMART RWANDA logo appears, then the welcome screen with **Get started** (short tour)
and **Sign in**.

**"Cannot reach the ECOSMART server" on a phone?** The app must know the computer's address on the Wi-Fi:
1. On the computer start the server for the network: `python manage.py runserver 0.0.0.0:8000`
   and allow Python through the Windows firewall.
2. Find the computer's Wi-Fi IP with `ipconfig` (e.g. `192.168.1.20`).
3. In the app tap the **server icon** on the sign-in screen, enter `http://192.168.1.20:8000`, tap
   **Test connection**, then **Save**. (`10.0.2.2` works only on the Android emulator.)
4. Phone and computer must be on the same Wi-Fi. Some school/office networks block device-to-device traffic;
   use a phone hotspot in that case.

**What happens automatically (no admin or manager action needed):**

| Event | Automatic action |
|---|---|
| Household bin full | Collection request created and assigned with no admin action: to the **collector responsible for the bin** (*Household bins → Edit → Responsible waste collector*, or *Households → Assign collector*), otherwise to the zone collector with the fewest open tasks. The collector is notified (address, priority); household told who is coming. A collector can be responsible for many bins and zones |
| Collector declines | Task goes to another collector of the zone; supervisors are only alerted if nobody is left |
| No collector for the bin or the zone | Admins and zone managers are notified "needs a collector". The request waits and is assigned the moment a collector is given the bin or added to the zone (*Zone assignment*) |
| Task not accepted within 30 min | Reminder to the collector; after 60 min it is given to another collector |
| Collected but not transferred after 3 h | Reminder to the collector |
| Transferred, no sensor confirmation after 6 h | Request closed automatically (normally the next empty reading closes it at once) |
| Deadline passed | Marked delayed, priority raised to URGENT, collector and supervisors notified |
| Main bin full | Truck requested and the best available truck + driver (same zone first, enough capacity) assigned; driver notified. If no truck is free, it is dispatched as soon as one is (after a delivery or a new driver assignment) |
| Sensor silent | Device and bin marked OFFLINE, supervisors notified |
| Month end / grace period | Bills, payment reminders and overdue alerts |

These checks run inside the server every minute (`runserver` starts them; you will see *"ECOSMART automation: running
automatic checks every 60 s"*). Times and on/off switches are in *System settings → collections*. People still confirm
what happens on the ground: the collector accepts, collects and transfers; the driver picks up and delivers.

**Testing without hardware – Sensor simulator:** web dashboard → *Overview → Sensor simulator*. Choose a bin and send
a reading (fill level, weight, temperature, battery, solar panel), use a preset (e.g. *Full 97%* creates a collection
request), generate history for the charts, fill a whole zone at random, or make a device go offline.
The **Scenario control center** tab tests sensor reliability: choose *Simulate All Zones* or *Select Zones*, set for each
virtual sensor the actual bin condition and, separately, what the sensor reports (or use presets 1–4), then click
*Simulate All Zones* / *Simulate Selected Zones*. The results show full-bin alerts, missed detections, false positives and
normal sensors; every run is kept in *Simulation history* with filters. Keep *Send sensor data to the live platform* on to make
the sensors report like real devices (IoT monitoring, bins, map, analytics and collection requests change), or off for a sandbox
test. For a longer test choose *Report every*, *For* (duration) and *Rise / cycle*, then *Start Simulation*: it runs on the
server, so you can open *IoT monitoring* and watch the sensors come online and the bins fill up. *Stop Simulation* ends it.

**Administrators – billing:** set each zone's *Monthly fee* in *Zones* (empty = default from *System settings →
billing.default_monthly_fee*). Bills are issued automatically every month (`run_periodic_tasks --loop`);
see *Billing → Monthly bills* to follow payments, record cash/bank payments or waive a bill.

---

## Household

**Signing up in the app:** *Create account* asks for your name, phone and password and **your home**: household name,
collection zone (or "I don't know"), house / street / landmark and *Use my location* (GPS, while standing at home).
Until an administrator approves it, *Home* shows **Waiting for approval** (you can still edit your details). When it is
approved you get a notification, your household and both bins appear, and full bins are collected automatically.
If it is rejected, the reason is shown with *Correct and resend*.
The app opens on the logo and goes straight to *Sign in* (*How ECO SMART works* shows the short tour).
New bins get a **virtual sensor** (`VS-BIN-…`) automatically, so they can be tested in the *Sensor simulator* until a
physical sensor is installed; registering the physical device in *IoT devices* replaces it.

**App tabs:** *Home · Payments · History · Requests · Profile*

* **Home** greets you with this month's pickups and collected weight, your payment status, both bins side by side,
  quick actions (*Request pickup, Pay fee, Report issue, Schedule*), live tracking of collections in progress
  (Requested → Assigned → On the way → Collected), the next collection dates and a waste-sorting tip.
* Your perishable (green leaf) and non-perishable (blue recycle) bins show fill level gauge, weight,
  status and last update. Tap a bin for its history chart and latest readings.
* **Payments**: each month you pay your zone's waste-collection fee (the amount depends on your zone).
  Pay with **MTN MoMo** or **Airtel Money** any time during the month and get a receipt.
  * If the month ends unpaid you receive a **reminder** notification.
  * If it is still unpaid **5 days into the next month**, your account shows a red **payment alert** (banner and
    pop-up) until you pay. All your bills and receipts are listed under *Payments*.
* When a bin is **almost full** you get a notification. When it is **full**, a collection is requested automatically
  and you are told which collector is coming.
* **Request a pickup**: open a bin that is at least half full and tap *Request a pickup*.
* **History** lists every collection with date, weight and collector.
* **Schedule** shows the regular collection days of your zone.
* **Requests**: report a missed collection, damaged bin, sensor problem or other issue, and follow the reply.
* New accounts created in the app see their bins only after the administrator links the account to the household.

## Waste collector

**App tabs:** *Tasks · Map · Main bins · History · Profile*

1. New tasks arrive by notification and appear under **Tasks**: today's numbers (open, done, kg collected), the
   **Next task** to do (started tasks first, then priority and deadline), filters (*New · In progress · To transfer*)
   and your 7-day performance. **Map** shows all your pickups (coloured by priority) and the main bins.
2. Open a task and tap **Accept** (or *Decline* with a reason).
3. Tap **I'm on the way** when leaving.
4. At the household tap **Confirm collection**. Scan the bin QR code (recommended), keep *Use sensor weight* on or
   enter the weighed amount, then confirm. If you cannot collect, tap *Could not collect* and explain why.
5. Tap **Transfer to main bin**. Choose a main bin of the same category (full bins are disabled), optionally
   scan its QR code and adjust the weight, then confirm.
6. **No network?** Every step is saved on the phone with the real time and sent automatically when you are back
   online. The cloud icon in the top bar shows pending items. *Profile → Offline sync* lets you retry or discard failed ones.
7. *Profile → Share my location* (optional) lets supervisors see you on the map while you are on duty.

## Main bin manager

**App tabs:** *Main bins · Trucks · Transfers · Profile* (also on the web).

* Monitor fill level and weight used for each main bin, plus incoming transfers.
* You are alerted when a main bin is almost full or full. Open it and tap **Request a truck** (add notes if needed).
* Follow the truck request status: requested → assigned → on route → picked up → completed.

## Driver

**App tabs:** *Assignments · Route · Trips · Profile*

1. Assignments show the collection point, main bin, waste category and weight.
2. **Accept** → **Start trip** → at the site **Confirm pickup** (enter the weighbridge weight or leave it empty to use the sensor)
   → at the facility **Confirm delivery** and choose a facility that accepts that waste category.
3. **Route** shows all active pickup locations on the map in order. **Trips** shows completed trips and total kg.

## Zone manager

**Web:** *Dashboard* (your zones), *Collection requests*, *Households*, *Schedules*, *Map*, *Reports*.

**Map of Rwanda (web, *Overview → Map*):** opens on the whole country with province and district borders. Every
household with a GPS location is a house marker coloured by its worst bin (green normal, orange almost full, red
full / collection due, grey offline); markers group into numbered clusters when zoomed out. Click a house for the
representative, phone, address (village / cell / sector / district), both bins with fill level and status, the open
collection request and the responsible collector. Use *Find household* to jump to a home, *Whole Rwanda* /
*Households* to change the view, the filters (zone, category, bin / collection / truck status), and the layers
button to switch between *Streets*, *Satellite (real imagery)* and *Terrain* and to show or hide households, bins,
main bins, requests, trucks, zones and boundaries. Households without coordinates are counted above the map.
**App:** *Overview · Requests · Households · Main bins*.

* Assign or reassign a collector: *Collection requests → ⋯ → Assign*. Only collectors of the zone are offered.
* Change priority, cancel (reason required), or close a collected request.
* Publish or edit collection schedules (households are notified).
* Reports cover your zones only. Use CSV/PDF export for meetings.

## Platform staff

* **Operations monitoring dashboard:** delayed collections, offline devices, open truck requests, charts.
* **IoT monitoring:** live tiles (green normal, orange almost full, red full, grey offline), filters,
  abnormal/rejected readings. Click a tile for the sensor history.
* Assign trucks and drivers to truck requests (*Truck requests → ⋯ → Assign truck*). Capacity is checked automatically.
* Report operational problems through *Service requests*.

## Administrator / Super Admin

| Task | Where |
|---|---|
| Create a waste collector: choose their **working zone (location)**; they only receive bins and requests of their zones (more zones via *Zone assignment*). Collectors without a zone are listed on the dashboard | *Users → New*, *Zone assignment* |
| Make a collector responsible for a household's bins: only collectors of the household's zone can be chosen | *Households → Assign collector*, *Household bins → Edit* |
| Approve households that signed up in the app (creates household + account link + both bins; optional responsible collector) or reject with a reason | Dashboard alert → *Registry → Household registrations* |
| Create users (Super Admin creates admins), suspend or activate | *Users* |
| Geography (province → village) | *Geography* |
| Zones (with GeoJSON boundary) and staff assignment | *Zones*, *Zone assignment* |
| Register a household (creates both bins) and link its user account | *Households → New*, *Household accounts* |
| Bins: add, replace (the device moves with it), maintenance, decommission | *Household bins*, *Main bins* |
| Collection points and their main-bin manager | *Collection points* |
| Register IoT devices, rotate HTTP keys, send commands (TARE, CALIBRATE…) | *IoT devices* |
| Vehicles, drivers, driver ↔ vehicle, facilities | *Fleet* section |
| Thresholds, offline interval, deadlines, notifications | *System settings* (thresholds: Admin; everything else: Super Admin) |
| Audit trail | *Audit logs* |
| Analytics, reports, exports | *Analytics*, *Reports* |

**Status colours** (everywhere): green normal/empty/completed · orange filling/almost full/pending ·
red full/failed/offline · blue in progress · grey unknown/never seen.
