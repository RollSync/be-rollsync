# Bugs found in the demo run (31 Dec 2026)

To fix after Step 10 planning. Screenshots are in `bug-shots/`.
In the run there were no server errors, no 5xx responses and no browser console errors.

| # | Priority | Where | Bug | Fix idea |
|---|---|---|---|---|
| 1 | Low | 2FA setup | Recovery codes break in the middle of a code at 1440 px wide ("yemhp-" / "aqzka"). Screenshot `tanmay-03-recovery-codes.png` | Use a no-wrap style on each code |
| 2 | **High** | Every search picker (customer, supplier, roll, hold) | Picking a choice within about 0.5 s of typing is lost. In Add price → Customer, type "Prime" and click at once: the field stays empty and the price saves as **All customers**. Waiting about 2 s works | The late search answer resets the choice. Check `Combobox` / `usePickerSearch` (changed in Step 9). Keep the choice when results arrive, and block saving an empty required picker |
| 3 | Low | Hold page | Says "· extended" after an admin **shortened** the expiry (2 days to 3 hours). Screenshot `tanmay-32-hold-2.png` | Say "expiry changed", or "shortened" / "extended" by direction |
| 4 | Medium | Packing-list check | After **Save decisions**, Accept and Claim lines still show the buttons, without "Tanmay, today + note" (Reject shows it). The footer still says "Choose what to do with each difference". The data is saved correctly. Screenshot `tanmay-84-decided.png` | Show every decided line read-only, like Reject; hide the footer once all are decided |
| 5 | Low | Your account → Signed-in devices | Shows the raw browser text "Mozilla/5.0 (Macintosh; Intel Mac OS X…) Chrome/159…". Screenshot `tanmay-96-account.png` | Show "Chrome on Mac" |
| 6 | Medium | Phone Lookup | The camera starts as soon as the page opens. On a shared laptop or PC this turns the webcam on without asking. The keyboard button is labelled "Type the number", while Load and Count use "Type number" | Start the camera on a tap (or remember the last choice); use the same "Type number" label everywhere |

## Questions for the client
- Offers and dispatch use the **sale weight** (the scale weight, else net + core), while Inventory lists the **net** weight. Confirm that they bill on gross.

## Demo ideas (not bugs)
- There's no button or command to run the hourly low-stock or integrity check, or the daily summary, now. For demos use `docs/demo/tools/run-alert-jobs.py`. Consider adding an admin-only "Check now" button.
