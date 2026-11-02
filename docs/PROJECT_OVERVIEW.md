# LabLoop: experiments with an auditable memory

LabLoop is a hackathon prototype for process-development teams investigating
chemical operating conditions. A Meta model proposes a native-unit experiment;
validated code runs an external mechanistic simulator; a persistent notebook
records the result and the next proposal receives that evidence. Failed readings,
changed bounds, rejected model replies and budget stops remain visible.

## What a user can do

1. Set a target, operating limits, experiment budget and optional model budget in
   the CLI. The default remains local/offline.
2. Start or resume a campaign. Muse proposes settings and brief hypotheses; the
   engine validates controls before simulation and records actual measurements.
3. Open the dashboard to inspect measurements, missing readings, current versus
   historical feasibility, model/provider trace, token/cost estimates and why the
   campaign stopped. The dashboard is read-only; it does not silently spend credits.
4. Export a report or portable context packet. The notebook survives a model/tool
   switch; a context packet is an explicit snapshot rather than cross-account memory.

The final demo should show this complete workflow in one consistent build. CLI
execution plus the dashboard is the application; browser execution controls are
not claimed. A three-minute narrated recording comes after application/evidence
checks. A hosted replay, if provided, must be labeled as recorded evidence.

## New hackathon work and reused science

LabLoop's bounded engine, durable journal, model adapters, cost/resume guards,
context handoffs, recovery scenarios, dashboard and evaluation integration were
developed for this project. Claude and Codex assisted implementation; their
handoffs and review responsibilities remain recorded in the repository.

The SnAr kinetic equations and constants predate the hackathon and are attributed
to the MIT-licensed Summit source and cited paper. This project ports and integrates
them; it does not claim to invent the chemistry. Preserve original creation times
and identify new contributions rather than backdating. Historical records begin
at the October 26 kickoff; check any organizer-specific contribution-date rule
against that actual chronology when submitting.

## Scope and evidence

This is a simulator-backed R&D workflow, not a physical laboratory or a customer
deployment. Solver agreement is checked at 38 points, not throughout the domain;
upstream mid-run reactant clamping differs and its isolated effect is unmeasured.
Compass search compares single noisy readings. No optimum, physical discovery or
LLM superiority is established. Review integration and the new comparison protocol
make these limits explicit rather than treating a selected maximum as proof.

The prospective value is fewer lost decisions and a traceable investigation when
evidence is missing or operating conditions change. Customer demand, physical cost
savings and production readiness require separate validation.
