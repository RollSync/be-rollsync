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
| 2FA setup (32) | QR code, confirm with a code, recovery codes shown once. Admins are sent here until they set it up |
| Forced password change | Every user created by an admin sets their own password at first sign-in |
| Step-up dialog | Risky actions ask for a fresh 2FA code if the last one is older than 15 minutes |
| Your account | Signed-in devices (sign one out, or all others), new recovery codes, change password |
| Users (16) | Add a user (temporary password shown once), change role (permissions gained and lost shown), reset password, reset 2FA, deactivate. A locked user shows "Locked until …" and an Unlock button |
| Master data (15) | Customers, suppliers, films and treatments: list, search, add, edit |
| Audit log (17) | Who did what and when, newest first: filter by date, user or system, area and text; open a row to see before → after and the IP |
| Settings (18) | Holds & dispatch, Receiving, Offers, Email and Security settings; every value checked; saving asks for a fresh 2FA code; "last changed by" |
| Receive stock (05, 06) | Upload a supplier's delivery file (Excel or CSV) with the invoice details; review every row (problems block Confirm, weight warnings need accepting, values copied from "-" shown in grey); fix or delete rows in place; Confirm makes the inward and its rolls in one go. Unfinished deliveries can be resumed or discarded |
| Inwards | Every received delivery: search by inward or invoice number, filter by supplier, open one to see its rolls |
| My email alerts (33) | Your account → Email alerts: choose which alerts you get (urgent ones are locked on), the daily summary, and "Send me a test email" |
| App shell | Sidebar filtered by role (admin, staff, viewer), top bar, roll search box (search itself not built yet) |

### Emails (to the local Mailpit inbox, sent by the worker)

| Email | When it's sent |
|---|---|
| New sign-in to your RollSync account | A user signs in from a browser or network they haven't used in the last 90 days, and they've signed in before |
| Two-factor sign-in was reset | An admin resets a user's 2FA |
| Test email from RollSync | You press "Send me a test email" on My email alerts (one a minute; sent even in quiet hours) |

There's no welcome email and no password-reset email: the temporary password is shown once on
screen to the admin.

### Not built yet

The Overview numbers and the other stock screens (inventory, holds, packing, dispatch, offers,
reports, labels, counts) show "Coming soon". In receiving, the roll list, cancelling an inward,
downloading the original file and the Excel template come in the next step. Alerts other than the security and test
emails (hold ending soon, low stock, the daily summary) can be chosen on My email alerts but are
not sent yet: the stock features that raise them come next.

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

Two sample files are in `be-rollsync/docs/local/samples/`:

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
