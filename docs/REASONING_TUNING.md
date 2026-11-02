# Reasoning settings observed during C20

The current frozen C20 Fireworks adapter intentionally omits `reasoning_effort`,
retaining the provider default recorded in its evaluated source. Its 4096-token
output cap and 180-second socket timeout remain fixed throughout the study.
No setting was changed after inspecting its measurements.

While monitoring latency, Meta's model card was checked on October 31, 2026,
Eastern. It documents low/medium/high/xhigh reasoning effort, xhigh as the model
default, and low/medium for shorter responses. This describes the model; it does
not independently verify which default Fireworks applied to each hosted request.
Source: https://huggingface.co/meta-models/Muse-Spark-Open-816B-A42B

The public Fireworks model page confirms the hosted model slug and tool-calling
support, but the inspected page does not establish its reasoning-effort forwarding
semantics. Source: https://fireworks.ai/models/fireworks/muse-spark-open

If a later development round needs lower latency, explicitly test a documented
lower effort with a bounded call and retain its actual outcome. Freeze a new build,
settings and unexamined seeds for any new comparison. Do not silently change C20,
pool differing reasoning settings as one policy, or claim this unexecuted option
already improved the application.
