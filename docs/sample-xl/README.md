# Sample upload files

The two uploads that load data into RollSync, each as `.xlsx` and `.csv`. All three samples describe the same delivery: 10 rolls, 4,825.90 kg, from Rajhans Polyfilms Ltd.
Roll numbers RP-24601 to RP-24610 are not used by the demo data, so they can be uploaded into the demo database.

| File | Upload on | Loads into |
|---|---|---|
| `delivery-file-sample.xlsx` / `.csv` | **Receive stock** | `inward_drafts`, `inward_draft_rows`; on confirm `inwards`, `rolls`, `roll_movements` |
| `packing-list-per-roll-sample.xlsx` / `.csv` | **Inward → Check packing list** (list has roll numbers) | `packing_lists`, `packing_list_lines`, `inward_recon_lines` |
| `packing-list-per-spec-sample.xlsx` / `.csv` | **Inward → Check packing list** (totals per spec, no roll numbers) | same as above |

## Delivery file columns
- **Required:** Roll No, Film, Micron, Width (mm), Weight (kg)
- **Optional:** Treatment, Length (m), Core (kg), Scale Weight (kg), Batch No, Location, Remarks
- **Typed on screen, not in the file:** supplier, invoice no., invoice date, received on, and whether weights are net or gross.
- **Before uploading,** the supplier, films and treatments must already exist in Master data (names are matched ignoring case and extra spaces).
- **Header names can vary** ("Wt", "Net weight", "Qty", "Rack" and so on). A "-" or "do" copies the value from the row above.

## Packing list columns
- **Per roll:** Roll No, Film, Treatment, Micron, Width (mm), Weight (kg)
- **Per spec:** Film, Treatment, Micron, Width (mm), Rolls, Weight (kg)
- **Typed on screen:** the supplier's list number (optional) and whether weights are net or gross.
