# Local demo guide: run everything and walk through it

How to start the whole project on your Mac (backend, worker, frontend, the email inbox) and a
step-by-step script to show everything built so far, emails included. It's written to be followed
while screen recording.

- [1. What works today](#1-what-works-today)
- [2. Before you start](#2-before-you-start)
- [3. Start the project](#3-start-the-project)
- [4. Check before you record](#4-check-before-you-record) (and
  [where to start the recording](#where-to-start-the-recording))
- [5. Demo script](#5-demo-script)
- [6. Stop the project](#6-stop-the-project)
- [7. If something goes wrong](#7-if-something-goes-wrong)

---

## 1. What works today

### In the browser (frontend and backend together)

| Screen | What you can do |
|---|---|
| Sign in (design 01) | Email and password; wrong-password errors; 5 wrong tries lock the email for 15 minutes |
| 2FA code (31) | 6-digit code from the authenticator app, or a recovery code instead |
| 2FA setup (32) | QR code, confirm with a code, recovery codes shown once. Who is sent here until they set it up follows **Settings → Security → Who must use 2FA** (default: admins) |
| Forced password change | Every user created by an admin sets their own password at first sign-in |
| Step-up dialog | Risky actions ask for a fresh 2FA code if the last one is older than 15 minutes. With **Who must use 2FA** set to **Nobody (2FA off)**, no code is asked at sign-in or here |
| Your account | Signed-in devices (sign one out, or all others), new recovery codes, change password |
| Users (16) | Add a user (temporary password shown once), change role (permissions gained and lost shown), reset password, reset 2FA, deactivate. A locked user shows "Locked until …" and an Unlock button |
| Master data (15) | Customers, suppliers, films and treatments: list, search, add, edit |
| Audit log (17) | Who did what and when, newest first: filter by date, user or system, area and text; open a row to see before → after and the IP |
| Settings (18) | Holds & dispatch, Receiving, Offers, Email and Security settings; every value checked; saving asks for a fresh 2FA code; "last changed by" |
| Receive stock (05, 06) | Upload a supplier's delivery file (Excel or CSV) with the invoice details; review every row (problems block Confirm, weight warnings need accepting, values copied from "-" shown in grey); fix or delete rows in place; Confirm makes the inward and its rolls in one go. Unfinished deliveries can be resumed or discarded |
| Inwards | Every received delivery: search by inward or invoice number, filter by supplier, open one to see its rolls. Correct its supplier, invoice or dates; cancel it while none of its rolls has moved; download the original file. Receive stock offers a blank Excel template |
| Inventory (03) | Every roll, with tabs and counts (In stock, Available, On hold, Dispatched, Written off): filter by film, micron, width, supplier, location, treatment and received dates; search by roll number; sort; page; **Export** the filtered list to Excel |
| Roll details (04) | Spec, weights, the delivery it came in (with its original file), rolls of the same spec in stock, and its history. **Edit** within your role's rules; admins **Write off** and **Restore** with a reason |
| Roll lookup (19) | Type or scan a roll number in the top bar (press "/" to jump there): the roll opens, by its own or the mill's number |
| Holds (08) | Rolls kept for a customer: tabs Active, Ending today and Closed with counts; search, filter by customer, creator and target dispatch date; rolls and kg on hold. Open a hold to add rolls, release some or all with a reason, edit the target date and notes; admins change when it ends (or remove the end) |
| New hold (09) | Tick rolls on Inventory (or use a roll's page or the phone lookup) → **Hold for customer**: customer, until when (default from Settings), target dispatch date, notes. A roll already held is named, with its hold and customer |
| Labels (14) | Thermal labels, one per page: roll number, spec, weight, received date, QR and barcode. From an inward ("Print labels for these N rolls"), an Inventory selection or a roll. Size and copies, a live preview, Download PDF and Print. Sizes and title come from Settings |
| Phone roll lookup (20) | User menu → **Phone roll lookup**: the phone camera reads a label's barcode or QR (or type the number) and shows the roll; open it or hold it for a customer |
| My email alerts (33) | Your account → Email alerts: choose which alerts you get (urgent ones are locked on), the daily summary, and "Send me a test email" |
| Packing (10) | Weigh the rolls of a hold or an Inventory selection on the scale: typed weights saved in one go, the difference from the expected weight shown (warning above **Dispatch weight variance warning**), a packing sheet in Excel |
| Dispatch (11, 12) | **New dispatch** from a hold or a selection: customer, invoice number (unique in the financial year), date, transporter, vehicle and LR number. Warnings for weight differences and for the customer's same-spec held rolls left behind. Closes the hold as dispatched; roll pages show the dispatch. Dispatches list with totals, filters, pre-dispatch sheet, dispatch sheet and Excel export. Admins take rolls back or cancel a dispatch, with a reason |
| Prices (13) | General and customer prices per spec, with dates. Admins add, edit and end them (a fresh 2FA code is asked); staff see them; viewers never see prices anywhere |
| Offers (21, 22) | A quote for a customer from available rolls, priced from the price list (the customer's own price first). Draft, preview PDF, **Issue** (frozen PDF and a WhatsApp image), **Send** by email with the PDF attached or mark it shared on WhatsApp, cancel, **Hold from offer** (the offer becomes accepted). Issued offers expire by themselves after **Valid until** |
| Stock sheet | Offers → Stock sheet: available stock by spec, a WhatsApp-ready text to copy, and Excel by spec or by roll. Viewers can see it |
| Offer letterhead | Settings → Offer letterhead: company name, address, GSTIN, phone, email, bank details, signatory and a logo. Offers can't be issued until company name and GSTIN are filled in |
| Loading lists (25) | Phone → **Load**: start a list from a hold ready to go (or for a customer, with rolls planned in the office), scan each roll onto the truck. Every scan answers green, amber or red with the reason ("Held for Apex Packaging", "Already on the truck", "Different spec", …); unsent scans are sent again by themselves and never counted twice. Remove a wrong scan with a reason, **Finish loading**. Desktop → **Loading lists**: tabs and counts, the scans, what's still to load, invoice details, **Finalize** (makes the dispatch; held rolls not scanned stay on hold) and **Abandon**. A list left alone for **Settings → Holds & dispatch → Abandon idle loading lists after** is abandoned by itself |
| Swap sheet (26) | A roll of the same spec as a held roll not loaded yet asks first: pick the held roll it replaces and why. Finalize then marks the dispatch **Needs review** |
| Swap review | On a dispatch that needs review, an admin decides each swap: **Swap confirmed** (the held roll goes back to stock), **Both went** (it joins the dispatch) or **Investigate** (it's marked missing). Until then the dispatch can't be cancelled. Dispatch history filters **Needs review** |
| Mark found | Roll details: an admin marks a missing roll found, with a reason, and it is available again |
| Stock count (27, 28, 29) | Desktop → **Stock count**: start a count of the whole warehouse, some bays or a spec (one open at a time; blind counts hide the expected number from staff). Phone → **Count**: pick the bay, scan; rolls found elsewhere and odd statuses are noted. **Close**: matched, missing, in the wrong place and unexpected rolls, with Excel. An admin picks a fix for each (mark missing, write off, move to the bay found, restore, or no change) and **Approves**; or **Recount** the rows ticked, or **Cancel** |
| Overview (02) | The first page: rolls in stock, available, on hold (and in how many holds), dispatched this month; **Needs attention** (packing lists to decide, low stock, dispatches to review, counts waiting, stock problems), **Holds ending soon**, recent dispatches, available stock by film; **Export summary** to Excel. A bell beside your name shows how many things need attention |
| Reports (13) | **Closing stock** as on any date (today live, a month end from the saved month-end figures, any other day rebuilt from the roll movements), grouped by spec, film or supplier, with filters; **Dispatches** and **Inwards** summaries for a period (by customer/supplier, film or spec). Each has **Download Excel**. Everyone signed in can see Reports |
| Low-stock levels (35) | Master data → **Low-stock levels**: an admin sets a minimum (rolls and/or kg) for a spec, and the margin stock must climb above it before the alert closes. Each level shows **OK** or **Low**. Staff and viewers see them |
| Packing-list check (30) | On an inward, **Check packing list**: upload the supplier's list (Excel or CSV) with its number and what its weights are (net or gross). Every roll is compared by its number (spaces, dots, dashes and case don't matter), or per spec when the list has no roll numbers: **Matched**, **Weight mismatch** (beyond the film's tolerance), **Spec mismatch**, **Missing** and **Extra**. An admin decides each difference (accept, claim, reject: a rejected roll is written off) and **Save decisions**; **Claim sheet (PDF)** on the letterhead lists what is claimed (it needs **Settings → Offer letterhead** filled in). **Upload a new list** replaces the old one. The inward shows its check status, and its supplier can't change once a list is checked |
| App shell | Sidebar filtered by role (admin, staff, viewer), top bar with the roll lookup |

### Emails (to the local Mailpit inbox, sent by the worker)

| Email | When it's sent |
|---|---|
| New sign-in to your RollSync account | A user signs in from a browser or network they haven't used in the last 90 days, and they've signed in before |
| Two-factor sign-in was reset | An admin resets a user's 2FA |
| Test email from RollSync | You press "Send me a test email" on My email alerts (one a minute; sent even in quiet hours) |
| A hold ends soon | A hold comes within **Settings → Email → Hold ending soon alert** of its end (default 6). Once per hold, and again only if its end is moved. To whoever made the hold, or the admins if that person is inactive |
| A hold expired | The worker ended a hold and its rolls went back to stock |
| Dispatch needs review | A loading list was finalized with a swap. To every admin, at once (urgent), with a link to the dispatch |
| Stock count waiting for approval | A count was closed. To every admin, with a link to the count's results |
| Offer from your company | **Send** on an issued offer, to the customer's email (or the address typed). The offer PDF is attached. Sent at once, quiet hours don't apply |
| Packing list for IN-… has … differences | A packing list was uploaded and some lines don't match. To every admin, with a link to the check |
| Low stock: … (the spec) | The hourly check finds a spec below its low-stock level. To every active user, once, until stock climbs back past the margin |
| Stock integrity check: … to look at | The hourly check finds rolls whose records disagree (for example a held roll with no open hold). To every admin, at once (urgent) |
| … used the hold override on D-… | An admin dispatched a roll held for another customer. To the other active admins |
| RollSync daily summary · … (the day) | Once a day, within the hour after the time set in **Settings → Email → Daily summary email**: yesterday's dispatches and inwards, open holds and work waiting. On for admins by default; others can turn it on in My email alerts |

The two hold emails are not urgent, so they wait for the end of **quiet hours** (default 21:00–07:00),
except "ends soon" for a hold that would end before quiet hours finish: that one goes at once, since
by morning it would be too late.

There's no welcome email and no password-reset email: the temporary password is shown once on
screen to the admin.

### Not built yet

Everything in the designs is built. Going live on AWS is the next and last step.

---

## 2. Before you start

### Things you need

- **Docker Desktop**, running.
- **Two browsers:** Chrome (main) and **Safari** (comes with macOS; used in steps 12 and 13).
  The "new sign-in" email is sent only when a *different browser* signs in: the check compares the
  browser (its user agent) and the network. An incognito window or a second Chrome profile reports
  the same browser, and locally every request comes from the same address, so they count as the
  same device and send no email. They're fine for everything else.
  - No Safari? In a second Chrome profile, open DevTools (Cmd+Option+I) → ⋮ → More tools →
    Network conditions → untick "Use browser default" under User agent → pick e.g.
    "Firefox — Mac". Keep DevTools open while you sign in, and that sign-in counts as a new
    browser.
- **An authenticator app** on your phone: Google Authenticator, Authy or Microsoft Authenticator.
  It can hold two RollSync accounts (yours and a demo admin).
- **Node** through nvm (the frontend's `.nvmrc` picks the version) and **yarn**.
- The backend's Python environment in `be-rollsync/.venv` (already set up).

### Your real email is safe to use

Locally, every email goes to **Mailpit**, a mail catcher running in Docker on your Mac. Nothing
reaches a real inbox, so you can create yourself with your real name and email and watch every
message at http://localhost:8026.

### One setting to check in `be-rollsync/.env`

```env
SESSION_COOKIE_SECURE=false
```

Chrome accepts the secure sign-in cookie on `http://localhost` anyway, but **Safari can drop
it**, so `false` is required for the Safari steps. Staging and production refuse `false`, so this only
affects your machine.

The rest of `.env` is already right for local work:

| Setting | Local value | Why |
|---|---|---|
| `PUBLIC_URL` | `http://localhost:5173` | The frontend's address; the API refuses changes from any other origin |
| `DATABASE_URL` | `…@localhost:5433/rollsync` | The local Postgres container |
| `MAILER`, `SMTP_HOST`, `SMTP_PORT` | `smtp`, `localhost`, `1026` | Emails go to Mailpit |
| `SMTP_STARTTLS` | `false` | Mailpit has no TLS |
| `FILE_STORE`, `S3_BUCKET` | `s3`, `rollsync-local` | Uploaded delivery files go to the local S3 (LocalStack) bucket |
| `AWS_ENDPOINT_URL`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | `http://localhost:4567`, `test`, `test` | LocalStack's address and its dummy keys (staging and production refuse an endpoint) |
| `MAX_UPLOAD_MB`, `IMPORT_MAX_ROWS` | `15`, `5000` (defaults) | The biggest file and the most rolls per file; the upload screen shows them |

### Ports used

| What | Address |
|---|---|
| Frontend (open this one) | http://localhost:5173 |
| API (behind the frontend) | http://localhost:8000 |
| API docs page | http://localhost:5173/api/docs |
| Mailpit inbox | http://localhost:8026 |
| Postgres | localhost:5433 (user, password and database: `rollsync`) |

The frontend must stay on port **5173**. Open the API docs through the frontend
(`5173/api/docs`, not `8000/api/docs`) so your sign-in works there and changes aren't refused.

---

## 3. Start the project

Use five terminal tabs in VS Code (Terminal → New Terminal, or the `+` button).

### Optional: start from an empty database

For a clean recording, wipe your local RollSync data first. This deletes only the local RollSync
containers' data (database, inbox, local AWS), not the office containers.

```bash
cd ~/Documents/freelance/be-rollsync
docker compose -f dev/docker-compose.yml down -v
```

### Terminal 1: database, mail inbox and local AWS

```bash
cd ~/Documents/freelance/be-rollsync
docker compose -f dev/docker-compose.yml up -d
docker compose -f dev/docker-compose.yml ps
```

Wait until every container shows `healthy` (run `ps` again after a few seconds), then create the
tables:

```bash
.venv/bin/python -m app.migrate
```

The last line says `migrations applied`. Running it again later is safe: it applies only what's new.

### Terminal 2: the API

```bash
cd ~/Documents/freelance/be-rollsync
.venv/bin/uvicorn app.main:createApp --factory --reload
```

Leave it running. `--reload` restarts it when backend code changes.

### Terminal 3: the worker (sends the emails)

```bash
cd ~/Documents/freelance/be-rollsync
.venv/bin/python -m app.worker
```

Leave it running. It checks for waiting emails every 30 seconds, so an email shows in Mailpit up
to about 30 seconds after the action that caused it. The log line `outbox message sent` confirms
each one.

### Terminal 4: the frontend

```bash
cd ~/Documents/freelance/fe-rollsync
nvm use
yarn install
yarn dev
```

Leave it running. It serves the app on http://localhost:5173 and forwards `/api` to the API.

### Terminal 5: create yourself as the first admin

```bash
cd ~/Documents/freelance/be-rollsync
.venv/bin/python -m app.cli create-admin --email <your email> --name "<Your Name>"
```

It asks for your password twice (at least 10 characters; nothing is shown while you type). It
prints `Admin … added`. This is step 1 of the demo script: see
[where to start the recording](#where-to-start-the-recording) before you run it.

---

## 4. Check before you record

| Open | You should see |
|---|---|
| http://localhost:8000/api/v1/health/ready | `"status":"ok"` |
| http://localhost:5173 | The RollSync sign-in page |
| http://localhost:8026 | An empty Mailpit inbox |

Suggested browser tabs for the recording: the app, Mailpit, the API docs page, and VS Code with
the terminals.

### Where to start the recording

**Best place: just before step 1 of the demo script**, with Terminal 5 open and the
`create-admin` command typed but not yet run.

Do everything before that (sections 3 and 4) **off camera**. By then the containers are healthy,
the API, worker and frontend are running, and the checks above pass. The video then starts from
an empty app: you create yourself as the first admin, and every screen and email after that is
new. It shows the real flow with no waiting for containers and no install output.

Before you press record:

1. Run the [clean start](#optional-start-from-an-empty-database) (`down -v`, then section 3
   again), so the app has no leftover users or data and Mailpit is empty.
2. Open these windows:
   - **VS Code**, with Terminal 3 (the worker) and Terminal 5 visible. The worker's
     `outbox message sent` lines appear live when emails go out.
   - **Chrome** with two tabs: http://localhost:5173 (sign-in page) and http://localhost:8026
     (empty Mailpit).
   - **Safari**, closed or on a blank page, for steps 12 and 13.
3. Type the `create-admin` command in Terminal 5 and **start recording**. Press Enter on camera.

**To also show how to start the project**, start recording one step earlier: just before
Terminal 1's `docker compose … up -d`, after a clean start. Expect about a minute of containers
starting; you can cut it in editing.

**Pause the recording (or cut it in editing) when:**
- you scan the 2FA QR code with your phone (steps 3 and 13);
- you're waiting the ~30 seconds for an email to reach Mailpit (steps 12, 13 and 18);
- you're waiting a minute for the step-up window to run out (step 17).

**What appears on screen:** your name and email, temporary passwords, the 2FA QR code and
recovery codes. All of them belong to this local database only, and a clean start
(`down -v`) makes them useless, so the video is safe to share. If you'd rather not show your
real email, use a made-up one in step 1: Mailpit accepts any address.

---

## 5. Demo script

Names in quotes are suggestions; any will do. Copy each temporary password when it's shown: it is
shown only once.

### Part 1: you as the admin

1. **▶ Start recording here.** **Create yourself as admin** (Terminal 5, above).
2. **Sign in** in Chrome at http://localhost:5173. Type a wrong password first to show the error,
   then the right one.
3. **Set up 2FA.** Admins are sent to 2FA setup until they have it. Scan the QR code with your
   authenticator app, type the 6-digit code, then copy the **recovery codes** and keep one for
   step 14.
4. You land on the **Overview**. As an admin you see every sidebar item; stock items open
   "Coming soon" pages.

### Part 2: people and roles

5. **Users → Add user:** "Demo Staff", `staff.demo@example.com`, role **Staff**. Copy the
   temporary password. If a 2FA code prompt appears, that's the step-up check: enter a code.
6. **Add another user:** "Demo Admin", `admin.demo@example.com`, role **Admin**. Copy that
   password too.
7. Open a **Chrome incognito window** and sign in as **Demo Staff** with the temporary password.
   - You're made to choose a new password.
   - The sidebar is **smaller**: no Users, Audit log or Settings.
   - Typing `http://localhost:5173/users` in the address bar shows "Not allowed".
8. In your **admin window**, open **Demo Staff → Edit → role Viewer**. The dialog lists the
   permissions they gain and lose. Save. Refresh the incognito window: the sidebar shrinks again.

### Part 3: master data

9. **Master data**, one tab at a time:
   - **Customers:** add one with a GSTIN. Try an invalid GSTIN first to see the error.
   - Add a **supplier**, a **film** and a **treatment**.
   - Add a customer with the **same name** again to see the duplicate error.
   - Edit a row and show the search box.

### Part 4: security features, with emails

10. **Lockout and unlock**
    - In the incognito window, sign out, then type a **wrong password 5 times** for Demo Staff.
      The sign-in is locked for 15 minutes.
    - As admin: **Users**: Demo Staff shows **Locked until …**. Open its menu → **Unlock sign-in**.
      Demo Staff can sign in again right away.
11. **Admin resets a password**
    - As admin: **Users → Demo Staff → Reset password**. A new temporary password is shown once.
    - The incognito window is signed out (all of Demo Staff's sessions end). Signing in with the
      new password asks for a new password again.
12. **New sign-in email**
    - Open **Safari** and sign in as **yourself** (password and 2FA code). It must be a
      different browser, not another Chrome window or profile (see
      [things you need](#things-you-need)).
    - Switch to **Mailpit**: within about 30 seconds, **"New sign-in to your RollSync account"**
      arrives at your email, with the time (IST), the IP and the browser.
13. **2FA reset email**
    - In Safari, sign out, then sign in as **Demo Admin**: set a new password, then set up 2FA.
      Add it as a second account in your authenticator app.
    - In Chrome as yourself: **Users → Demo Admin → Reset 2FA**.
    - Safari is signed out. Mailpit shows **"Two-factor sign-in was reset on your RollSync
      account"** for `admin.demo@example.com`.
    - Signing in again as Demo Admin goes straight back to 2FA setup.
    - You can't reset your own 2FA: another admin must do it (or the `reset-2fa` command, see
      [section 7](#7-if-something-goes-wrong)).
14. **Sign in with a recovery code:** sign out in Chrome, sign in as yourself, and on the code
    screen choose to use a **recovery code** instead. Each recovery code works once.
15. **Your account** (menu at the top right):
    - **Signed-in devices:** the current one is marked. Sign out the Safari session, or "sign out
      all others".
    - **New recovery codes:** the old ones stop working.
    - **Change password.**

### Part 5: audit log, settings and email alerts

16. **Audit log** (sidebar): every action above is listed, newest first, with who did it (or
    "System"). Open a row to see the before → after changes and the IP. Try the filters:
    **Last 7 days**, user **Demo Staff**, area **Users**, and the search box (`Demo`).
17. **Settings** (sidebar):
    - **Email → Sender address:** change it to `RollSync <alerts@rollsync.local>` and **Save
      changes**. If it asks for a 2FA code, that's the step-up check. The footer now shows
      "Last changed by" you.
    - Type a bad value (for example **Holds & dispatch → Default hold length** = `0`): the reason shows under
      the field and nothing is saved. **Discard** puts the old values back.
    - To show the step-up prompt quickly, set **Security → Fresh 2FA code lasts** to `1` minute, wait a
      minute, then change a user's role. Set it back to `15` afterwards.
    - Back in the **Audit log**, the settings change is there with old and new values.
18. **My email alerts** (Your account → Email alerts):
    - Urgent alerts (2FA change or new sign-in, and for admins dispatch review and integrity)
      show a lock: they are always emailed.
    - Turn **Hold expired** off and **Save**. Reload: it stays off.
    - **Send me a test email:** Mailpit shows **"Test email from RollSync"** within about 30
      seconds, from the new sender set in step 17. Pressing it again within the minute says to
      wait.
    - In the incognito window as Demo Staff (a viewer since step 8), the same page lists fewer
      alerts: no admin-only ones.

### Part 6: receiving stock from a delivery file

Sample files are in `be-rollsync/docs/local/samples/` (the third, `delivery-to-cancel.csv`, is
for Part 7):

- **`delivery-mill-a.csv`** is clean: 5 rolls, "-" meaning "same as above", and a Total line.
- **`delivery-mill-b-with-mistakes.xlsx`** has a title line and four planted mistakes:
  - an unknown film (LDPE);
  - a weight of "abc";
  - roll T 9002 twice;
  - a scale weight about 7% over the mill weight.

19. **Master data:** make sure these exist (Part 3 added one of each; add the rest):
    - suppliers **Mill A** and **Mill B**;
    - films **BOPP** and **PET**;
    - treatment **Corona Inside**.
20. **Receive stock** (sidebar), signed in as yourself:
    - The card shows the server's limits: ".xlsx, .csv files, up to 15 MB and 5,000 rows".
    - Supplier **Mill A**, invoice `MA-1001`, an invoice date, **Received on** today. A date in the
      future is refused. Weights **Net**.
    - Drag `delivery-mill-a.csv` onto the drop zone. A `.pdf` or a file over 15 MB is refused before
      anything is sent.
    - **Upload and review.** The progress bar shows, then the review page opens.
21. **Review:**
    - 5 rows, no problems, total **2,232.40 kg**. The Total line from the file isn't a roll, so it
      isn't there.
    - Values copied down from "-" are grey.
    - **Confirm 5 rolls** opens **IN-000001** with its rolls.
22. **Fixing a file with mistakes:** upload `delivery-mill-b-with-mistakes.xlsx` for **Mill B**,
    invoice `MB-2291`.
    - Problems sit on the exact cells: "Not in the film list", "Enter a number", and both T 9002
      rows ("Same roll number as row 8" / "… row 5").
    - **Needs attention** lists only those rows. **Confirm** stays off until they're fixed.
    - Click a value to edit its row. Enter saves and Escape cancels.
      1. Type `bopp` for the film: it is saved as **BOPP**.
      2. Change `abc` to `375.5`.
      3. Rename the second T 9002 to `T 9005`. Both markers clear.
    - **Confirm** now asks you to accept the weight warning. **Accept and confirm** makes
      **IN-000002**, with the scale weights recorded as weighed on receipt, by you.
23. **The same file twice:** upload `delivery-mill-a.csv` again.
    - The review warns "This file was already received in IN-000001" and "Invoice MA-1001 … was
      already received", with links.
    - Every row shows "Already received in IN-000001".
    - **Discard** throws the draft and its file away.
24. **Unfinished deliveries:** upload a file and leave the review without confirming. It is listed
    under **Your unfinished deliveries** on Receive stock, where you can resume or discard it.
    Unconfirmed ones are cleared automatically after a day (`IMPORT_DRAFT_RETENTION_HOURS`).
25. **Inwards** (sidebar):
    - Search `MB-2291`, filter by supplier, and open an inward to page through its rolls.
    - In the incognito window, Demo Staff (a viewer) sees **Inwards** but not **Receive stock**.
26. Optional: **Settings → Receiving**.
    - **Roll numbers = RollSync numbers:** the next delivery's rolls become **RS 000001…**, and each
      keeps the mill's number.
    - **Weigh on arrival:** every roll needs a scale weight before Confirm.

    Set both back afterwards. In the **Audit log**, each delivery is listed under the area
    **Inward**.

### Part 7: inventory, roll details and corrections

Do Part 6 first so there is stock (IN-000001 and IN-000002).

27. **Inventory** (sidebar):
    - The tabs show counts: **In stock** and **Available** match the rolls you received.
    - Filter **Film = BOPP**. Every other filter only offers values that still match, and the
      counts follow. Add **Width**, then **Clear filters**.
    - Type part of a roll number in the search: `t90` finds T 9001… whatever the case or spacing.
    - Sort by **Net wt**, then by **Roll no.**. Filters, sort and page stay in the address bar, so
      a copied link opens the same view.
    - **Export** downloads `rollsync-master-<today>.xlsx` with exactly the filtered rows, in the
      same order, with every column.
28. **Roll lookup:** press `/` anywhere, type `t 9001` and press Enter. The result shows; Enter
    again opens the roll.
    - With RollSync numbers (Part 26), the mill's number finds the roll too.
    - A number that doesn't exist says "No roll has this number".
    - A USB scanner works the same way: it types the number and presses Enter. A second scan while
      a result is open looks up the new number.
29. **Roll details** (click a roll number):
    - Spec and weights, **Received in** with the inward link and **View original file**, **Same
      spec in stock**, and **History** (received, by you).
    - **Edit:** change the location to `B-04` and the micron to `20.25`. It is saved as **20.3**,
      read the same way as a delivery file. History shows "Edited roll …: Micron, Location" with
      old → new.
    - Edit again in a second tab without reloading the first, then save the first: "This roll was
      changed by someone else", with **Reload**.
    - Rename the roll to the number of another roll you received: refused, naming the inward
      that has it.
30. **Write off and restore** (admin):
    - **⋯ → Write off**, reason **Damaged**. The roll moves to the **Written off** tab and its
      history shows the reason. Reason **Other** needs a note.
    - **Restore** asks why, and the roll is back in **Available**.
    - A written-off roll can only be edited by an admin, with a reason.
    - **Settings → Stock → Write-off reasons** changes the list.
31. **Correcting an inward:** open **IN-000002** from Inwards.
    - **Edit details:** fix the invoice number. A future date or an inactive supplier is refused.
      Switching to a supplier whose rolls already use these numbers is refused too.
    - **Download original file** gives back the uploaded file.
32. **Cancelling an inward:** receive `delivery-to-cancel.csv` (3 rolls, numbers not used yet)
    for **Mill A**, invoice `MA-1002`.
    - On the new inward, **Cancel inward** asks for a reason, then removes its rolls. The page
      shows who cancelled it, when and why. Receiving the same file again now works: its
      numbers are free again.
    - On IN-000002, after writing off one of its rolls (step 30), **Cancel inward** is off: "1 roll
      has moved since it arrived, so this inward can't be cancelled".
33. **Download template** on Receive stock gives a blank Excel file with every column the upload
    reads. Fill a row, upload it, and it reads cleanly.
34. **Roles:** a staff user can edit rolls in stock but can't write off, restore or cancel. On a
    roll on hold the spec is locked, and a written-off roll can't be edited. Demo Staff (a viewer)
    sees Inventory and roll details, but no Edit button.

### Part 8: holds and labels

Do Part 6 first so there is stock. Keep the worker (Terminal 3) running: it ends holds and sends
their emails.

35. **Customers:** in Master data add **Prime Flexipack** (Pune) and **Apex Packaging**, and
    deactivate a third one.
36. **Hold rolls for a customer** (as a staff user):
    - **Inventory → Available**, tick 3 rolls. The bar shows "3 selected · … kg" and stays in view
      while you scroll.
    - **Hold for customer**, choose Prime Flexipack. "Until" starts 2 days ahead (Settings → Holds &
      dispatch → Default hold length); later than that is refused for staff. Add a target dispatch
      date and a note.
    - The toast offers **Open H-000001**. The rolls show "On hold · Prime Flexipack · till …" in
      Inventory, they're in the **On hold** tab, and **Customer = Prime Flexipack** finds them.
    - A roll's page shows the hold card, and its history shows "Held for Prime Flexipack".
    - The deactivated customer can't be chosen.
37. **A roll can only be in one hold:** tick one of those rolls and an available one, and hold them
    for Apex Packaging. The held roll is named ("On hold for Prime Flexipack (H-000001)");
    **Remove these and hold the rest** holds the other one.
38. **Holds** (sidebar, with its count):
    - Tabs Active, Ending today and Closed; the footer shows the rolls and kg on hold.
    - Search by hold number or customer; filter by customer, creator and target date.
    - Open **H-000001**: **Add rolls**, release one with a reason (it's listed under Released rolls),
      **Edit** the target date and notes.
39. **Only admins change when a hold ends:**
    - As admin, **Change expiry** to 10 days ahead, then **No expiry**: the hold shows "No expiry"
      and who set it.
    - As staff, Change expiry isn't offered, and the API refuses it.
    - Open the same hold in two tabs, change it in one, then save in the other: "This hold was
      changed by someone else", with **Reload**.
40. **Release all** from the row menu, with a reason: the hold moves to **Closed** (Released) and
    its rolls are available again.
41. **A hold ends by itself:**
    - The quickest way locally is to make a hold, then in the database run
      `UPDATE holds SET expires_at = now() + interval '1 minute' WHERE hold_no = 'H-000003';`.
    - Within about two minutes the worker closes it (Expired), its rolls are available, and their
      history says "The hold expired", by System.
    - Mailpit (http://localhost:8026) gets "Hold expired" for whoever made it, and a hold ending
      within 6 hours gets one "ending soon" email. Both wait for the end of quiet hours (unless the
      hold ends before then: "ending soon" then goes at once): set **Settings → Email → Quiet
      hours** outside the time you're recording.
42. **Labels:**
    - On an inward, **Print labels for these N rolls**. The preview shows the real label; change the
      size and copies, then **Download PDF** (one page per label, `rollsync-labels-<today>.pdf`)
      or **Print**.
    - One PDF holds at most 400 labels: 15 rolls × 30 copies says so and turns printing off.
    - From Inventory, tick rolls → **Print labels**; from a roll's page, **Print label**.
    - **Settings → Stock → Label sizes** (for example add `80x40`) and **Label title** (your
      company name): the Labels screen offers the new size and prints the new title.
43. **Phone roll lookup:** user menu → **Phone roll lookup**.
    - On the Mac, Chrome's device toolbar (390 × 844) shows the phone layout. Point the camera at a
      printed label, or type the number: the roll shows in a sheet, with **Open roll** and **Hold for
      customer**.
    - A real phone needs the camera, which browsers only allow over HTTPS (or on localhost), so
      try it on the staging site rather than over the local network.
44. **Roles:** a viewer sees Holds and hold details but no buttons, and no Labels. A roll on hold
    can't be written off, and its spec is locked in Edit roll. An inward with a held roll can't be
    cancelled.

### Part 9: prices, offers, packing and dispatch

Do Parts 6 and 8 first (stock, customers). Keep the worker running: it sends offer emails and expires
offers.

45. **Letterhead** (admin): **Settings → Offer letterhead**, fill in company name, address, GSTIN,
    phone, email, bank details and signatory; upload a PNG logo (up to 512 KB). Until company name
    and GSTIN are filled in, offers can be drafted but not issued.
46. **Prices** (sidebar):
    - As admin, **Add price**: a general one for BOPP 20 mic (for example ₹182.50/kg), and one for
      Prime Flexipack only for BOPP Corona 20 mic 1000 mm. Saving asks for a fresh 2FA code.
    - A second price for the same spec and overlapping dates is refused, under the field.
    - **Edit** and **Remove** work the same way. Staff see prices but no buttons; a viewer has no
      Prices page and sees no rates anywhere.
47. **An offer** (staff): **Offers → New offer**, choose Prime Flexipack.
    - The available rolls show with their rate and where it came from ("Customer price · …" before
      "Price list · …"). Rolls on hold aren't offered.
    - Tick rolls, change a rate if you like (the list rate is kept on the offer), set Valid until,
      terms and notes. The totals show GST and the grand total.
    - **Preview** opens the PDF with a DRAFT watermark. Save the draft.
48. **Issue** the offer: the PDF is frozen (no watermark) and **Download PDF** and **Download image**
    (one long PNG for WhatsApp) appear. An issued offer can't be edited. If a roll was held by someone
    in the meantime, Issue names it.
49. **Send:**
    - **Email**: to the customer's email or one you type. Mailpit (http://localhost:8026) shows
      "Offer OF-… from <your company>" with the PDF attached.
    - **WhatsApp**: share the image yourself, then **Mark as shared on WhatsApp**.
50. **Hold from offer**: on the offer, **Hold from offer** with some of its rolls. The hold shows "From
    offer OF-…" and the offer becomes **Accepted**. Rolls not on the offer, another customer, or a
    cancelled or expired offer are refused.
51. **Expiry**: an issued or sent offer past Valid until is marked **Expired** by the worker within
    the hour. **Cancel** an offer with a reason.
52. **Stock sheet**: Offers → **Stock sheet**: available stock by spec, **Copy as text** (for
    WhatsApp), and Excel by spec or by roll. A viewer can open it but not the offers.
53. **Packing**: on the hold from step 50, **Pack**. Type the scale weights, **Save weights**: the difference
    from the expected weight shows, in amber above **Settings → Holds & dispatch → Dispatch weight
    variance warning**. **Download packing sheet** gives the Excel. Two people saving the same rolls get "changed
    by someone else" with their typed weights kept.
54. **Dispatch**: on the hold, **Dispatch** (or tick rolls on Inventory → **Dispatch**).
    - Fill in the invoice number, date, transporter, vehicle and LR number. A held roll of the same
      spec for this customer left out is pointed out.
    - **Download pre-dispatch sheet** works before you dispatch. **Confirm dispatch** closes the hold as dispatched, the
      rolls show **Dispatched** in Inventory, and their pages show the dispatch card and history.
    - The same invoice number again in this financial year is refused under the field.
    - A roll held for another customer: staff are refused; an admin can go ahead with a reason.
55. **Dispatches** (sidebar): totals, filters by customer, transporter and dates, the dispatch sheet
    and **Export to Excel**. Open one for **Download sheet**. As admin: **Take rolls back** (some go
    back to stock) and **Cancel dispatch** (all of them), each with a reason. Staff see neither button.
    After a cancel, rolls taken back earlier still say **Taken back** with their date and reason; the
    rest say **Cancelled**. Invoice and vehicle numbers are saved in capitals however they're typed.
    The hold the rolls came from lists them under **Rolls that left the hold**, with the dispatch, the
    buyer and the weight.
56. **Audit log**: filter by area Dispatch, Price and Offer to see each action. Edits and status
    changes show before → after (status, rolls still out, how an offer was sent); an entry that
    needed a reason shows it. Prices are named by spec and rate.

---

### Part 10: loading lists, swaps and stock count

Do Parts 6 and 8 first: stock in at least two bays (for example A-01 and B-02), several rolls of
the same spec, and a hold for Prime Flexipack. Keep the worker running: it sends the review emails
and abandons idle lists. Open the phone screens from the user menu (**Phone roll lookup**, then
the **Load** and **Count** tabs at the bottom), or on a phone at http://<your Mac's IP>:5173.

57. **Start a loading list** (staff, phone): on **Load**, **Start from a hold** lists holds with
    rolls. Pick Prime's hold. It then moves to **Loading now**: a hold can't have a second list.
58. **Scan** (type the roll numbers if you have no labels):
    - A roll on the hold: **green**. The same roll again: **amber**, "Already loaded · not added
      again".
    - A roll held for Apex, a different spec, an unknown number, a dispatched or written-off roll:
      **red**, each with its reason and the roll's spec. Nothing goes on the truck.
    - **Take off** a scanned roll with a reason (under Scanned; **See all** shows older scans): the
      roll comes off the truck.
59. **A swap**: scan an available roll of the same spec as a held roll you haven't scanned. The
    **swap sheet** shows the held roll it replaces and asks why ("Other" needs a note). **Load as
    swap** puts it on the truck in **amber**.
60. **Finish loading** on the phone: no more scans. On the desktop, **Loading lists** shows it
    under **Active**; open it to see the scans, what's still to load, and fill in the invoice
    number, date, transporter, vehicle and LR number. **Finalize**:
    - The dispatch is made from the rolls on the truck; the list links to it ("Finalized as D-…").
      Held rolls not scanned stay on the hold.
    - Because of the swap, the dispatch shows **Needs review** and every admin gets "Dispatch … for
      Prime Flexipack needs review" in Mailpit. **Cancel dispatch** isn't offered until it's
      reviewed.
61. **Review the swap** (admin): on the dispatch, choose **Confirm swap** (the held roll goes back
    to available), **Both went** (it's added to the dispatch) or **Investigate** (it's marked
    missing), then **Save decision**. Staff see no buttons. For a missing roll, its page offers
    **Mark found** (admin, with a reason). Dispatch history's **Needs review** filter finds the
    ones left.
62. **A planned list**: on the desktop, **New loading list** for **A customer**, **Add rolls** by
    number (rolls on hold or on another list are refused, named), scan them on the phone, then
    **Abandon list** with a reason. A list nobody touches for **Settings → Holds & dispatch →
    Abandon idle loading lists after** is abandoned by the worker.
63. **Start a stock count** (admin): **Stock count → Start count**: a bay (say A-01) or a spec, or
    the whole warehouse. The expected number of rolls shows. **Blind count** (already ticked) hides
    it from staff. While a count is open, **Start count** is off.
64. **Count** (staff, phone): **Count**, choose the bay, scan the rolls on the shelf. Scan one roll
    from another bay (noted "System says B-02. Still counted here."), one twice (repeat), and a
    made-up number (unknown). Skip one roll on purpose. **Your recent scans** lists yours.
65. **Close count** (admin): the results show **Matched**, **Missing** (the skipped roll), **Wrong
    location**, **Left during count** and **Unexpected**, with filters and **Download Excel**.
    Every admin gets "Stock count … is waiting for approval".
66. **Approve fixes**: each row suggests a fix (mark missing, move to the bay it was found in, …);
    change one if you like. A roll put on hold since the count closed must take **No change**.
    Approving moves the found rolls to their bays, marks the missing one missing (releasing it from
    its hold) and audits each change. Or tick rows → **Recount selected** for a new count of just
    those rolls, or **Cancel count**.
67. **Audit log**: areas **Loading list** and **Stock count** show each list and count by number; a
    roll's history shows "Marked missing" and "Found".

### Part 11: overview, reports, low stock, packing-list check and the 2FA switch

Do Part 6 first with `docs/local/samples/delivery-mill-a.csv` (supplier Mill A; add the treatment
**Corona Inside** in Master data if it's missing). Keep the worker running.

68. **Overview** (any role): the cards, **Needs attention**, **Holds ending soon**, recent dispatches
    and stock by film. **Export summary** downloads an Excel file. The bell beside your name shows
    the number of things needing attention.
69. **Low-stock levels** (admin): Master data → **Low-stock levels** → **Add level**: film BOPP, 20
    mic, minimum rolls more than you have. The level shows **Low**. The worker checks every hour
    (the first check is an hour after it starts): it then sends "Low stock: BOPP · 20 mic" to
    everyone and Needs attention lists it. To see it at once, record this step after the worker has
    been running for an hour. Lower the minimum well below your stock: at the next check the alert
    closes.
70. **Packing-list check** (staff uploads, admin decides): open the inward made from Part 6's file →
    **Check packing list** → upload `docs/local/samples/packing-list-mill-a.csv`, list number
    `PL-1001`, **Weights on the list are** Net → **Upload and check**. You see 2 matched (one
    written "s44754" still matches "S 44754"), S 44752 **weight mismatch** (520 listed, 508.15
    received), S 44753 **spec mismatch** (25 mic listed, 20 received), S 44756 **missing** and S
    44755 **extra**. The admins get "Packing list for IN-… has 4 differences" and Overview lists it.
71. **Decide** (admin): claim the weight and the missing roll, accept the extra roll, and **reject**
    the spec mismatch, then **Save decisions**. The rejected roll is now written off (its page says
    so). **Claim sheet (PDF)** shows the claimed lines on your letterhead; until **Settings → Offer
    letterhead** is filled in (as for offers) it says what is missing instead. The inward shows
    **Packing list checked**, and changing its supplier in **Edit delivery details** is now refused
    with a message. **Upload a new list** would replace this one and clear the decisions.
72. **Reports**: **Closing stock** as on today, grouped by spec, film and supplier; pick an earlier
    date to see stock as it was then. **Dispatches** and **Inwards** for this month, each grouping.
    **Download Excel** on each. A date in the future or a period longer than a year is refused.
73. **Daily summary**: Settings → Email → **Daily summary email** set to the last half hour that has
    passed (the list goes in half hours). Within 5 minutes the worker sends it to the admins (once a
    day). Staff get it only if they turn it on in My email alerts.
74. **An admin override**: as an admin, dispatch a roll held for another customer with a reason
    (Part 9). The other admins get "… used the hold override on D-…".
75. **The 2FA switch** (admin): Settings → Security → **Who must use 2FA**:
    - **Nobody (2FA off)**: sign out and back in: no code is asked, Settings saves without a code,
      and Your account says 2FA is turned off.
    - **Everyone**: a staff user signing in is sent to set up 2FA.
    - Put it back to **Admins (others may)**.

---

## 6. Stop the project

1. Press **Ctrl+C** in Terminals 2 (API), 3 (worker) and 4 (frontend).
2. Stop the containers:

   ```bash
   cd ~/Documents/freelance/be-rollsync
   docker compose -f dev/docker-compose.yml down       # data kept for next time
   docker compose -f dev/docker-compose.yml down -v    # or: also wipe all local data
   ```

Next time, start again from [section 3](#3-start-the-project). After a plain `down`, your users
and data are still there, so skip creating the admin.

---

## 7. If something goes wrong

| Problem | Fix |
|---|---|
| `migrate` or the API can't connect to the database | The containers aren't healthy yet: run `docker compose -f dev/docker-compose.yml ps` and wait |
| `yarn dev` says port 5173 is in use | Another dev server is running; stop it. The app must run on 5173 |
| Sign-in succeeds but you land back on the sign-in page | Set `SESSION_COOKIE_SECURE=false` in `be-rollsync/.env`, and restart the API (Safari needs this) |
| A change in the API docs page is refused (403, origin) | Open the docs through http://localhost:5173/api/docs, not port 8000 |
| A 2FA code is refused | Check the phone's clock is automatic. Each code works once; wait for the next one |
| No email in Mailpit | Check the worker (Terminal 3) is running and wait 30 seconds. "New sign-in" only comes from a **different** browser (Safari, not another Chrome window or profile), and only for a user who has signed in before |
| "Account locked" | Wait 15 minutes, or as admin: Users → that user → Unlock sign-in |
| Lost your own 2FA (and recovery codes) | `.venv/bin/python -m app.cli reset-2fa --email <your email>`, then sign in and set it up again |
| Forgot your admin password | Create another admin with `create-admin` (a different email), sign in as them, and reset your password from Users (an admin can't reset their own there; they use Change password) |
| Want to start over | `docker compose -f dev/docker-compose.yml down -v`, then section 3 again |
