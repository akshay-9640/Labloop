# Verified application case for later recording

This identifies real application evidence. It is not a video, narration script,
or a claim that the public repository/submission is finished.

Selected case: the first completed C22 recovery campaign,
`runs/e03-final-v4/recovery-noise2-fireworks-56000/search`. Source and settings were
frozen before execution in `docs/COMPARISON_PLAN_V4.json`; model Muse Spark Open
through Fireworks, explicitly requested low reasoning. The study was still
running when this case was selected, rather than selecting the highest result
after comparing all seeds.

Verified sequence:

- Twelve search attempts, eleven simulator measurements and one injected lost
  reading at attempt3. Failed reading remains in the notebook.
- Earlier measured temperatures:100°C,120°C,100°C,100°C. At attempt6 the heater
  limit became90°C, and subsequent measured proposals respected90°C.
- Selected currently feasible candidate was locked before five validation readings
  on the separate validation noise stream. All five were feasible and above the
  target 6000 kg m^-3 h^-1. Mean STY 11304.477366426898 and E-factor 8.637785361171968.
- Twelve model requests, estimated $0.07914400. This selected campaign needed no
  provider retry; C22's clean campaigns separately exercise actual503/429 recovery.
- Stopped at the declared12-attempt budget; no measurements/caps were reset and
  no mid-campaign source edits occurred. Simulation only, not physical chemistry.

The public exact dashboard export is
`docs/dashboard-fixtures/muse-final-recovery.json`. Import it in the dashboard
as a **recorded snapshot**. No keys or inference requests are needed to inspect it.
The search journal remains private; the validation results and full study report
are separately preserved rather than fabricated into the search timeline.

For this local development folder:

```sh
python3 -m labloop status --run-dir runs/e03-final-v4/recovery-noise2-fireworks-56000/search
python3 -m labloop dashboard --run-dir runs/e03-final-v4/recovery-noise2-fireworks-56000/search --port 8000
```

`status` regenerates readable exports only; it does not dispatch model calls. The
viewer is read-only. Public release users can run the documented offline campaign
and import the recorded snapshot; private databases are not needed or distributed.

Describe the actual model role, missing reading, revised conditions and bounded
stop. Do not call this a physical discovery, global optimum, statistical proof,
or an advantage over every optimizer. Final comparative claims must use all
declared campaigns, including incomplete/infeasible outcomes and retained costs.
