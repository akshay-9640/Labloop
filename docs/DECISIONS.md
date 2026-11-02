# Public design decisions

- SQLite is authoritative experiment memory; exports are read-only views.
- Models propose; independent executors measure and enforce constraints.
- Count every paid attempt, including rejections and uncertain reservations.
- Frozen validation and upstream regression rules stay separate from feedback.
- S10/S11/S12 are disclosed separate phases; never rewrite earlier failures.
- Optional repair tooling is explicit and excluded from the base install.
- Recordings/private operational history stay out of the public source tree.
