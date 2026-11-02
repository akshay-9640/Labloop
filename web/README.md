# Static evidence dashboard

From the repository root, run `python3 -m http.server 8000 --bind 127.0.0.1 --directory web`
and open the printed localhost address. The example buttons load labeled local
simulations/synthetic fixtures; Import JSON can show a recorded exported campaign.
The actual final chemistry snapshot is docs/dashboard-fixtures/muse-final-recovery.json.
No example button executes a model request. For a real local campaign, use
`python3 -m labloop dashboard --run-dir runs/local-demo --port 8000`.

The browser is read-only and renders imported strings as text. It never receives
provider keys or serves a run database. There is no frontend build/dependency step.
Run `node --test web/tests/model.test.js` (22 tests). Optional Chrome checks:
`node scripts/check_dashboard_browser.mjs runs/my-browser-checks`.
