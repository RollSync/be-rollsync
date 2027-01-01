# RollSync demo data

Everything that was in the system when the demo started, and everything created during the run on **31 Dec 2026**. All of it lives in the local Postgres database (`rollsync-postgres`) and in Mailpit.
This is **local demo data only**. None of these passwords or 2FA secrets may be used on the real server.

## 1. At start (fresh database)
- The database was wiped (`DROP SCHEMA public CASCADE`), then `app.migrate` was run:
  - 41 empty tables, with all counters starting at 1;
  - 34 default settings;
  - 12 email alert types.
- Mailpit was empty, and the local S3 bucket `rollsync-local` held no files.
- The only thing added by hand: **Tanmay**, the first admin, created with `app.cli create-admin`.

### Default settings that matter in the demo
| Setting | Value |
|---|---|
| Roll numbers | Mill numbers (the supplier's roll no.) |
| Who must use 2FA | Admins |
| Default hold length | 2 days |
| Hold-ending-soon email | 6 hours before |
| Dispatch weight warning | 1.5% |
| Receiving weight warning | 1.5% (weight check 3%) |
| Offer validity / GST | 7 days / 18% |
| Write-off reasons | Damaged, Lost, Sample, Returned to supplier, Other |
| Label sizes | 100×50, 100×75, 75×50 mm |
| Quiet hours | 9:00 pm – 7:00 am |
| Low-stock recovery margin | 10% |

## 2. Logins

| Name | Email | Password | Role | 2FA |
|---|---|---|---|---|
| Tanmay | tanmay@shivampoly.in | `Tanmay@Roll2026` | Admin | On |
| Ayam | ayam@shivampoly.in | `Ayam@Roll2026` | Admin | On |
| Annuneet | annuneet@shivampoly.in | `Annuneet@Roll2026` | Staff | Off |
| Azzam | azzam@shivampoly.in | `Azzam@Roll2026` | Viewer | Off |

**2FA secrets.** To sign in as an admin on another phone, add each secret to Google Authenticator by hand ("Enter a setup key", time-based).

| Admin | Secret | Recovery codes (each works once) |
|---|---|---|
| Tanmay | `FO5X2OT3YV7D55IEGHO4NYRZVAOO7RTZ` | whfqj-rjuhs, yemhp-aqzka, ys4d7-5tx2g, a3f7p-x79rh, nh9pu-vrsqy, fkr3k-qnd8z, y27j8-nh9ud, ghf3v-kte3y, ajy6n-uvwxc, vxdyx-5edj3 |
| Ayam | `6ISP3IVYAVVDU3RAEFTQJ4DI2LL3QWXI` | 7prvf-q2tk7, a78zw-3ejg3, msj2d-vra7r, gt8sc-6y8tk, pxhw6-qj5um, qupz7-x9wkj, 4k24y-dnzhj, 44jfg-n7p4q, aktk6-xf8ta, k2wdt-mhwvx |

If 2FA is lost, run `.venv/bin/python -m app.cli reset-2fa --email <email>`.

## 3. Company letterhead (Settings → Offer letterhead)
- Shivam Polyfilms Pvt Ltd, Gala No. 14, Rahnal Industrial Estate, Bhiwandi, Thane 421302
- GSTIN 27AAQCS4821K1Z3 · +91 98220 41567 · sales@shivampoly.in
- HDFC Bank, Bhiwandi branch · A/c 50200061234567 · IFSC HDFC0001234 · signatory Tanmay

## 4. Master data

**Films**

| Film | Density (g/cm³) | Packing tolerance |
|---|---|---|
| BOPP | 0.905 | 0.5% |
| PET | 1.390 | 0.75% |
| CPP | 0.910 | default (0.5%) |

**Treatments:** Corona Inside, Corona Outside.

**Suppliers**

| Supplier | GSTIN |
|---|---|
| Rajhans Polyfilms Ltd | 26AABCR7712L1Z8 |
| Deccan Films Pvt Ltd | 27AACCD3391M1Z2 |

**Customers**

| Customer | City | GSTIN | Contact | Phone | Email |
|---|---|---|---|---|---|
| Prime Flexipack Pvt Ltd | Ahmedabad | 24AAFCP5520Q1Z6 | Rakesh Patel | 9824012345 | purchase@primeflexipack.in |
| Apex Packaging Industries | Surat | 24AAKFA1180R1Z9 | Hemant Desai | 9879054321 | accounts@apexpack.in |
| Sai Laminates | Pune | 27ABEFS6612H1Z4 (added during the demo) | Sachin Kulkarni | 9890011223 | sai.laminates@gmail.com |

**Prices** (₹ per kg, valid from 31 Dec 2026)

| Spec | Customer | Rate |
|---|---|---|
| BOPP 20 mic | all | 182.50 |
| BOPP 18 mic | all | 184.00 |
| BOPP 25 mic | all | 179.50 |
| PET 12 mic | all | 171.00 |
| CPP 25 mic | all | 158.00 |
| BOPP Corona Inside 20 mic 1000 mm | Prime Flexipack | 179.00 ("Annual rate agreed with Rakesh Patel, Dec 2026") |

There is also one removed price: the same Prime rate saved by mistake as a general price (bug 2), removed with a reason.

**Low-stock levels**

| Level | Minimum | Status at the end |
|---|---|---|
| PET 12 mic | 5 rolls | Low (2 free) |
| CPP 25 mic | 1,500 kg | Low (984.8 kg free) |
| BOPP Corona Inside 20 mic 1000 mm | 2 rolls | OK |

## 5. Sample files (in `docs/demo/samples/`)

| File | Use | Deliberate problems |
|---|---|---|
| `rajhans-delivery-RPL-1184.csv` | Receive IN-000001: 12 BOPP rolls RP-24518 to RP-24529 | Ditto marks "-", a Batch No column, mixed locations A-01/A-02/B-01 |
| `deccan-delivery-DFPL-0732.xlsx` | Receive IN-000002: PET DF-77410 to 13, CPP DF-77414 to 17 | Title rows on top; DF-77413 has no weight; DF-77416 is 1950 kg |
| `rajhans-packing-list-PL-2512-118.csv` | Packing-list check, per roll | RP-24519 listed 520 kg (received 508.2); RP-24525 listed 20 mic (actual 18); RP-24530 missing; RP-24529 not listed; numbers written "RP 24518", "rp-24519" |
| `deccan-packing-list-DF-PL-0732.xlsx` | Packing-list check, per spec | None: PET 4 rolls 1,207.45 kg and CPP 4 rolls 1,962.15 kg match |

## 6. Created during the run

**Inwards**
- **IN-000001:** Rajhans, invoice RPL/25-26/1184 dated 29 Dec. 12 rolls, 6,143.30 kg. Packing list PL/2512/118: 4 differences decided; claim of 413 kg.
- **IN-000002:** Deccan, invoice DFPL/25-26/0732 dated 30 Dec. 8 rolls, 3,169.60 kg. Packing list DF-PL-0732: all matched.

**Holds**

| Hold | Customer | Rolls | Status at the end |
|---|---|---|---|
| H-000001 | Prime Flexipack | RP-24518/19/20 (PO PFPL/4471) | Closed: dispatched as D-000002 |
| H-000002 | Apex Packaging | DF-77411 (DF-77410 sent by override; DF-77412 released) | Active, ends today 2:24 pm |
| H-000003 | Prime Flexipack | RP-24522/23 (PO PFPL/4479) | Closed: dispatched as D-000003, with a swap |
| H-000004 | Sai Laminates | DF-77414, DF-77415, RP-24528 | Active, from offer OF-2627-000001; ends 2 Jan 2027 |

**Offers**
- **OF-2627-000001:** Sai Laminates. Emailed with the PDF, then accepted (became H-000004).
- **OF-2627-000002:** Apex. Marked as shared on WhatsApp.

**Dispatches**

| Dispatch | Invoice | Transporter / vehicle / LR | Rolls |
|---|---|---|---|
| D-000001 | SP/25-26/0413 | VRL Logistics · MH04 KT 2291 · VRL-558840 | DF-77410 (hold override) |
| D-000002 | SP/25-26/0412 | VRL Logistics · MH04 KT 2291 · VRL-558812 | RP-24519, RP-24520 (RP-24518 taken back) |
| D-000003 | SP/25-26/0414 | Shree Maruti Courier · MH04 HY 7710 · SMC-20931 | RP-24522, RP-24524 (swapped in for RP-24523; confirmed) |

**Loading lists**
- **L-000001:** abandoned ("Truck came late; loading starts again on a new list").
- **L-000002:** finalized into D-000003.

**Stock count**
- **SC-000001:** bay B-01, blind. Approved: RP-24527 marked missing (later marked found) and RP-24529 moved to B-01.

**Settings changed during the demo**
- Daily summary time set to 11:30.
- Sender set to "Shivam Polyfilms <no-reply@shivampoly.in>".
- 2FA switched to Nobody, then back to Admins.

## 7. Stock at the end (20 rolls)

| Roll | Spec | Mill kg | Location | Status |
|---|---|---|---|---|
| RP-24518 | BOPP CI 20 / 1000 | 512.40 (scale 517.20) | A-01 | Available (taken back) |
| RP-24519 | BOPP CI 20 / 1000 | 508.15 (scale 512.40) | A-01 | Dispatched |
| RP-24520 | BOPP CI 20 / 1000 | 515.60 (scale 519.60) | A-01 | Dispatched |
| RP-24521 | BOPP CI 20 / 1000 | 509.90 | A-02 | Available |
| RP-24522 | BOPP CI 20 / 1200 | 611.00 | A-02 | Dispatched |
| RP-24523 | BOPP CI 20 / 1200 | 606.25 | A-02 | Available |
| RP-24524 | BOPP CI 20 / 1200 | 612.80 | A-02 | Dispatched |
| RP-24525 | BOPP CO 18 / 1000 | 488.30 | B-01 | Available |
| RP-24526 | BOPP CO 18 / 1000 | 492.75 | B-01 | Available |
| RP-24527 | BOPP CO 18 / 1000 | 485.10 | B-01 | Available (written off and restored; missing, then found) |
| RP-24528 | BOPP CI 25 / 800 | 402.60 | B-01 | On hold (H-000004) |
| RP-24529 | BOPP CI 25 / 800 | 398.45 | B-01 | Written off (rejected on the packing list) |
| DF-77410 | PET 12 / 800 | 302.75 | C-01 | Dispatched |
| DF-77411 | PET 12 / 800 | 298.10 | C-01 | On hold (H-000002) |
| DF-77412 | PET 12 / 800 | 305.40 | C-01 | Available |
| DF-77413 | PET 12 / 800 | 301.20 | C-01 | Available |
| DF-77414 | CPP 25 / 1200 | 486.00 | C-02 | On hold (H-000004) |
| DF-77415 | CPP 25 / 1200 | 491.35 | C-02 | On hold (H-000004) |
| DF-77416 | CPP 25 / 1200 | 495.00 | C-02 | Available |
| DF-77417 | CPP 25 / 1200 | 489.80 | C-02 | Available |

**Totals:**
- In stock: 14 rolls, 6,364.15 kg.
- Available: 10 rolls, 4,686.10 kg.
- On hold: 4 rolls.
- Dispatched: 5 rolls, 2,571.25 kg.
- Written off: 1 roll.

CI means Corona Inside; CO means Corona Outside. Width is in mm.

## 8. Emails sent (20, all in Mailpit at http://localhost:8026)

| # | Email | To |
|---|---|---|
| 1 | Offer OF-2627-000001 (PDF attached) | sai.laminates@gmail.com |
| 2 | Tanmay used the hold override on D-000001 | Ayam |
| 3 | Hold H-000002 ends soon | Annuneet |
| 4–5 | Dispatch D-000003 needs review | Tanmay, Ayam |
| 6–7 | Stock count SC-000001 waiting for approval | Tanmay, Ayam |
| 8–9 | Packing list for IN-000001 has 4 differences | Tanmay, Ayam |
| 10–17 | Low stock: CPP 25 mic and PET 12 mic | all 4 users |
| 18–19 | RollSync daily summary · Thu 31 Dec | Tanmay, Ayam |
| 20 | Test email from RollSync | Annuneet |
