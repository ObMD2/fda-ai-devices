# AI Devices Cleared by FDA

tools.obmd.com/fda-ai-devices. A weekly-updated tracker of FDA-authorized AI-enabled medical devices.

- `index.html`: the page (no build step).
- `scripts/update.py`: reads the FDA AI-Enabled Device List and openFDA, writes `data/`.
- `.github/workflows/weekly-update.yml`: runs the update every Tuesday and commits changed data; Netlify redeploys on each commit.
- `data/obgyn.json`: women's health spotlight, edited by hand only after Dr. Grünebaum approves an entry. Format: `{"K253628": "Obstetrics"}`.
- `data/summaries.json`: reviewed plain-language summaries. Format: `{"K253628": {"text": "...", "reviewed": "2026-12-02"}}`.

Optional secret `OPENFDA_API_KEY` (free from open.fda.gov) raises openFDA rate limits.
