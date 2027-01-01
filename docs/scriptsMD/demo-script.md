# RollSync demo script

A step-by-step demo for the internal walk-through and for client demos. Every screen is listed here with what it is for, who can see it, and what to do on it.
All the data used below (logins, masters, sample files) is listed in [demo-data.md](demo-data.md). The bugs found in the run are in [demo-bugs.md](demo-bugs.md).

## Who plays whom

| Person | Role | What the role can do |
|---|---|---|
| **Tanmay** | Admin | Everything: users, settings, prices, write-offs, overrides, approvals |
| **Ayam** | Admin | Same as Tanmay. Gets the "other admin" emails (for example the override alert) |
| **Annuneet** | Staff | Daily work: receive, hold, pack, dispatch, labels, phone scanning |
| **Azzam** | Viewer | Look and export only. Can't change anything |

Tip: open one browser window per person (a normal window, an incognito window and a second Chrome profile), so you can switch roles without signing out.

---

## 0. Start the service

**Terminal 1: containers and tables**
```bash
cd ~/Documents/freelance/be-rollsync
docker compose -f dev/docker-compose.yml up -d     # postgres, redis, localstack, mailpit
docker compose -f dev/docker-compose.yml ps        # wait for "healthy"
.venv/bin/python -m app.migrate                    # creates the tables and the default settings
```

**Optional: wipe everything for a fresh demo** (local RollSync database only)
```bash
docker exec rollsync-postgres psql -U rollsync -d rollsync -c "DROP SCHEMA public CASCADE; CREATE SCHEMA public AUTHORIZATION rollsync;"
.venv/bin/python -m app.migrate
curl -X DELETE http://localhost:8026/api/v1/messages   # empty the Mailpit inbox
```

**Terminal 2: API (logs every request)**
```bash
cd ~/Documents/freelance/be-rollsync
.venv/bin/uvicorn app.main:createApp --factory --reload
```

**Terminal 3: worker (sends emails, runs the alert jobs)**
```bash
cd ~/Documents/freelance/be-rollsync
.venv/bin/python -m app.worker
```

**Terminal 4: frontend**
```bash
cd ~/Documents/freelance/fe-rollsync
nvm use && yarn install && yarn dev
```

**Terminal 5: first admin** (asks for the password twice)
```bash
cd ~/Documents/freelance/be-rollsync
.venv/bin/python -m app.cli create-admin --email tanmay@shivampoly.in --name "Tanmay"
```

| Open | URL |
|---|---|
| RollSync | http://localhost:5173 |
| Phone screens (open on a phone or in a narrow window) | http://localhost:5173/scan/lookup |
| Email inbox (Mailpit: every email lands here) | http://localhost:8026 |

**Show alerts now instead of waiting.** The low-stock and integrity checks run hourly and the daily summary runs at its set time. To run them on the spot:
```bash
cd ~/Documents/freelance/be-rollsync
PYTHONPATH=. .venv/bin/python ../RollSync-Inventory-Management/docs/demo/tools/run-alert-jobs.py low integrity digest
```

---

## 1. Sign in and 2FA setup (Tanmay)
- **For:** a safe sign-in. Admins must use 2FA (a 6-digit code from a phone app).
- **Who:** everyone. 2FA is required for admins by default (see Settings → Security).
- **Do:**
  1. Sign in with email and password.
  2. Scan the QR code with Google Authenticator, then type the code.
  3. Save the 10 recovery codes (each one works once if the phone is lost).

## 2. Settings → Offer letterhead (Tanmay)
- **For:** the company details printed on offers and the supplier claim sheet.
- **Who:** admins only.
- **Do:** fill in the name, address, GSTIN, phone, email, bank details and signatory, then save.

## 3. Master data
- **For:** the lists used everywhere: customers, suppliers, films, treatments, low-stock levels.
- **Who:** admins and staff add and edit; the viewer only looks. Nothing is deleted, only deactivated.
- **Do (Tanmay):**
  1. Add the films BOPP, PET and CPP, with their density and weight tolerance.
  2. Add the treatments Corona Inside and Corona Outside.
  3. Add 2 suppliers and 3 customers.
  4. Edit Sai Laminates to add its GSTIN.

## 4. Users
- **For:** adding people and giving them a role.
- **Who:** admins only.
- **Do (Tanmay):**
  1. Add Ayam (Admin), Annuneet (Staff) and Azzam (Viewer).
  2. Use **Reset password**: it shows a temporary password once.
  3. Each person signs in and sets their own password. Ayam also sets up 2FA.
  4. Show the row menu: **Edit details and role**, **Reset password**, **Deactivate**.
- **Rule to mention:** 5 wrong passwords lock the account for 15 minutes; an admin can unlock it sooner.

## 5. Receive stock (Annuneet)
- **For:** bringing a supplier's delivery into stock from their Excel or CSV file.
- **Who:** admins and staff.
- **Do:**
  1. Upload `rajhans-delivery-RPL-1184.csv`. Pick the supplier and type the invoice number and date.
  2. Check the rows. A weight warning (RP-24520, 3.6%) needs a tick to accept.
  3. Save: inward **IN-000001**, 12 rolls.
  4. Upload `deccan-delivery-DFPL-0732.xlsx`. It has 2 deliberate mistakes:
     - DF-77413 has no weight;
     - DF-77416 is 1950 kg (too heavy).
  5. Fix both by clicking the cells, then save: **IN-000002**, 8 rolls.
  6. Show that a draft can be **Discarded**.
- **Note:** don't use the "photo of invoice" (OCR) option in a demo. It needs internet and sends the image to an outside AI service.

## 6. Inwards
- **For:** the list of every delivery received, plus its original file.
- **Who:** everyone (the viewer read-only).
- **Do:**
  1. Open IN-000002.
  2. Click **Download original file**.
  3. Show **Edit delivery details** and the badge **Packing list checked** (after step 16).

## 7. Labels
- **For:** barcode labels to stick on each roll.
- **Who:** admins and staff.
- **Do:** from IN-000001 click **Print labels for these 12 rolls**, then **Download PDF**.

## 8. Inventory and the roll page
- **For:** every roll, its status, its location and its full history.
- **Who:** everyone. Changes are for admins and staff. Write-off and restore are for admins only.
- **Do:**
  1. As Azzam: filter BOPP 20 mic (7 rolls), then **Export** to Excel.
  2. As Annuneet: edit RP-24529's location from B-01 to B-02.
  3. As Tanmay: write off RP-24527 (Damaged, "Edge crushed while unloading"), then restore it. The roll's history shows both.
  4. Show the tabs: Available, On hold, Dispatched, Written off, Missing.

## 9. Prices
- **For:** the rate per kg of each spec. A customer price beats the general price.
- **Who:** admins add and remove; staff see the prices; the viewer can't open this page.
- **Do (Tanmay):**
  1. Add general prices for BOPP 18/20/25, PET 12 and CPP 25.
  2. Add a customer price: Prime Flexipack, BOPP Corona Inside 20 mic 1000 mm at ₹179.
  3. Remove a price. This asks for a reason.

## 10. Offers and Stock sheet
- **For:** a priced offer of chosen rolls, sent as a PDF and an image. An offer never reserves stock.
- **Who:** admins and staff. The viewer sees the **Stock sheet** only.
- **Do (Annuneet):**
  1. New offer for Sai Laminates (DF-77414, DF-77415, RP-24528), then **Issue**: **OF-2627-000001**.
  2. **Download PDF** and **image**, then **Email** it to the customer with the PDF attached (it shows in Mailpit).
  3. Offer **OF-2627-000002** for Apex: **Mark as shared on WhatsApp**. WhatsApp is shared by hand, by sending the image; there is no automatic WhatsApp message.
  4. On OF-2627-000001 click **Hold from offer** to create H-000004; the offer turns Accepted.
  5. Stock sheet tab: free stock by spec, with **Copy as text** for WhatsApp and **Download Excel**.

## 11. Holds
- **For:** keeping rolls for a customer until dispatch. A hold ends on its own after 2 days (set in Settings).
- **Who:** admins and staff. The viewer only looks.
- **Do:**
  1. H-000001: Prime, RP-24518/19/20, note "PO PFPL/4471".
  2. H-000002: Apex, DF-77410/11. Annuneet adds DF-77412, then releases it with a reason.
  3. Tanmay uses **Change expiry** to set H-000002 to end today. Annuneet gets the **"Hold ends soon"** email.

## 12. Packing
- **For:** weighing each roll on the scale before dispatch.
- **Who:** admins and staff.
- **Do:** open H-000001, type the 3 scale weights, then **Download packing sheet**.

## 13. Dispatch and Dispatch history
- **For:** recording what left on which truck, with the invoice, transporter, vehicle and LR numbers.
- **Who:** admins and staff. Cancel and take-back are admin only.
- **Do:**
  1. Staff tries to send DF-77410 (held for Apex) to Prime: refused.
  2. Tanmay uses the **override**: D-000001. Ayam gets the email **"Tanmay used the hold override"**.
  3. From H-000001, **Dispatch**: D-000002 (SP/25-26/0412, VRL Logistics, MH04 KT 2291). Then **Download dispatch sheet**.
  4. Tanmay **takes back** RP-24518 with a reason ("Core cracked in transit"). The roll is available again.
  5. Dispatch history: filters, then **Export**.

## 14. Loading lists and the phone **Load** screen
- **For:** scanning rolls onto the truck, so the wrong roll can't go.
- **Who:** admins and staff (phone). Confirming a swap is for admins only.
- **Do:**
  1. Create a loading list from H-000003.
  2. On the phone (Annuneet), open **Load** and tap **Type number** (or use the camera). Scan these to show each colour:

     | Scan | Colour | Meaning |
     |---|---|---|
     | RP-24522 | 🟢 green | on the list |
     | RP-24522 again | 🟠 amber | already scanned |
     | DF-77411 | 🔴 red | held for another customer |
     | DF-77412 | 🔴 red | not on the list |
     | ZZZ-999 | 🔴 red | not in RollSync |

  3. **Swap** RP-24524 for RP-24523 ("Held roll not reachable"), then **Finish loading**.
  4. On the desktop, **Finalize**: D-000003 shows **Needs review**, and the admins get the "needs review" email.
  5. Tanmay confirms the swap, with a note.
  6. Show that a list can be **Abandoned** with a reason.

## 15. Stock count and the phone **Count** screen
- **For:** checking the shelf against the system. A blind count hides how many rolls are expected.
- **Who:** admins and staff start and count. Only admins approve.
- **Do:**
  1. Tanmay starts a **blind** count of bay **B-01**: SC-000001.
  2. On the phone, Annuneet picks Bay B-01, taps **Type number** and scans:
     - RP-24525, RP-24526 and RP-24528 (🟢);
     - RP-24529 (🟢, "system says B-02");
     - RP-24526 again (🟠);
     - QQQ-1 (🔴, unknown).
  3. Skip RP-24527 on purpose.
  4. Tanmay clicks **Close count**. The admins get **"waiting for approval"**. The result shows Missing 1, Wrong location 1, Unexpected 1.
  5. **Download Excel**, then **Approve fixes**: RP-24527 is marked missing and RP-24529 moves to B-01.
  6. On RP-24527, Tanmay clicks **Mark found** ("Found behind the CPP pallets").

## 16. Packing-list check (on an inward)
- **For:** comparing the supplier's packing list with what actually arrived, and claiming shortages.
- **Who:** staff upload the list; admins decide on each difference.
- **Do:**
  1. Annuneet opens IN-000001 → **Check packing list**. She uploads `rajhans-packing-list-PL-2512-118.csv` with list no. PL/2512/118 and weights **Net**.
  2. The result shows Matched 9, Missing 1, Weight mismatch 1, Spec mismatch 1, Extra 1. The admins get the email **"Packing list has 4 differences"**.
  3. Tanmay decides each one:
     - RP-24530 (missing): **Claim**;
     - RP-24519 (11.8 kg short): **Claim**;
     - RP-24525 (20 vs 18 mic): **Accept**;
     - RP-24529 (extra): **Reject**, which writes the roll off.
  4. Click **Save decisions**, then **Claim sheet (PDF)** (413 kg). The claim sheet needs the letterhead.
  5. IN-000002: upload the Deccan list (per spec, no roll numbers). Everything matches.

## 17. Low-stock levels and alerts
- **For:** an email when the free stock of a spec drops below a set level.
- **Who:** admins add levels; others see them.
- **Do (Tanmay):**
  1. Master data → Low-stock levels: add PET 12 (min 5 rolls), CPP 25 (min 1500 kg) and BOPP CI 20/1000 (min 2 rolls).
  2. The list shows **Low** or **OK** at once.
  3. Run the check (see section 0): everyone gets **"Low stock: PET · 12 mic"** and **"Low stock: CPP · 25 mic"**.
  4. An alert closes on its own once free stock is 10% above the level.

## 18. Overview
- **For:** the home page: stock totals, what needs attention, holds ending soon, recent dispatches.
- **Who:** everyone (the same numbers for every role).
- **Do:**
  1. Show the open low-stock alerts in **Needs attention**.
  2. Show the holds ending soon.
  3. Click **Export summary** to Excel.

## 19. Reports
- **For:** closing stock (now or on any past date), dispatch summary and inward summary.
- **Who:** everyone, including the viewer.
- **Do (Azzam):**
  1. Closing stock grouped by Spec, Film and Supplier.
  2. Set **As on** to yesterday: the stock is rebuilt from history.
  3. The Dispatches tab, grouped by customer, and the Inwards tab, grouped by supplier.
  4. **Download Excel** on each.

## 20. My email alerts (bell icon)
- **For:** each person picks which alerts they get by email.
- **Who:** everyone. Urgent alerts are always sent.
- **Do:**
  1. As Annuneet, turn alerts on or off.
  2. Click **Send me a test email**.
  3. Show the daily summary time and the quiet hours.

## 21. Settings
- **For:** rules for everyone: hold length, receiving, write-off reasons, offers, letterhead, email, security.
- **Who:** admins only. Saving asks for a fresh 2FA code.
- **Do (Tanmay):**
  1. Set the daily summary time to the next half hour and the sender to "Shivam Polyfilms <no-reply@shivampoly.in>". Run digest: the admins get **"RollSync daily summary"**.
  2. Security → **Who must use 2FA** → **Nobody**. Ayam can now sign in with only a password.
  3. Set it back to **Admins**.

## 22. Your account
- **For:** your own 2FA, recovery codes, password and signed-in devices.
- **Who:** everyone.
- **Do:** show **New recovery codes**, **Change password** and **Sign out other devices**.

## 23. Audit log
- **For:** every change: who made it and when. Entries can't be edited or deleted.
- **Who:** admins only.
- **Do:** filter by user (Annuneet) and by area (Stock count, Settings).

## 24. Roll lookup (top bar and phone)
- **For:** finding any roll fast by typing or scanning its number.
- **Who:** everyone.
- **Do:**
  1. In the top bar, type DF-77415 and press Enter: a roll card opens.
  2. On the phone **Lookup**, type RP-24521: you see its status, location and **Hold for customer**.

## 25. What the viewer can't do (Azzam)
- Open Users, Settings, Receive stock or Prices: "You don't have access to this page".
- On the screens he can open, no add, edit or delete buttons. A hold's menu shows only **View rolls**.

---

## Emails seen in this run (Mailpit)

| When | Email | To |
|---|---|---|
| Offer sent | Offer OF-2627-000001 from Shivam Polyfilms (PDF attached) | the customer |
| Hold override | Tanmay used the hold override on D-000001 | the other admins |
| Hold ending soon | Hold H-000002 for Apex ends soon | the hold's creator |
| Swap during loading | Dispatch D-000003 needs review | admins |
| Count closed | Stock count SC-000001 is waiting for approval | admins |
| Packing list uploaded | Packing list for IN-000001 has 4 differences | admins |
| Low stock (hourly check) | Low stock: PET · 12 mic / CPP · 25 mic | everyone with the alert on |
| Daily summary | RollSync daily summary · Thu 31 Dec | admins (others can opt in) |
| Test | Test email from RollSync | the person who clicked |

Other emails the system sends: new-device sign-in or 2FA reset (urgent), hold expired, stock integrity problem (urgent).

## Uploads and downloads

| Screen | Upload | Download |
|---|---|---|
| Receive stock | Delivery Excel/CSV | — |
| Inwards | — | Original file |
| Packing-list check | Packing list Excel/CSV | Claim sheet PDF |
| Labels | — | Labels PDF |
| Inventory | — | Excel export |
| Offers | — | Offer PDF, offer image, Stock sheet Excel (by spec, by roll) |
| Packing | — | Packing sheet Excel |
| Dispatch / history | — | Dispatch sheet Excel, history Excel |
| Stock count | — | Count Excel |
| Reports | — | Closing stock, dispatches, inwards Excel |
| Overview | — | Summary Excel |

---

## Needs extra hardware or services

| Function | Needs |
|---|---|
| Labels | **Thermal label printer** (the labels PDF is sized for 3 label sizes; prints from the browser) |
| Phone Load, Count, Lookup | A **phone** with a browser and camera, or a **Bluetooth/USB barcode scanner**. Opened in the phone's browser; no app to install |
| Packing scale weights | A **weighing scale** (weights are typed in; no scale connection) |
| Two-step sign-in | An **authenticator app** on each user's phone (Google/Microsoft Authenticator) |
| All emails | An **email sending service** in production (SMTP or AWS SES); Mailpit is local only |
| WhatsApp | **Manual**: share the offer image or stock sheet text from your own WhatsApp. No WhatsApp API |
| Invoice photo reading (OCR) | **Internet + an OpenRouter API key**; the image goes to an outside AI service |
| File storage | **AWS S3** in production (LocalStack locally), or an on-site folder |
| Background alerts | The **worker** must run all the time (emails, hourly checks, daily summary, month-end snapshot) |
