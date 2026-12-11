# Routing

Prediction now runs in the separate [routing service](../../routing_service/README.md).
See that document for architecture, configuration, commands and tests.

`client.py` owns HTTP and response validation. `services.py` resolves organization-specific destinations and writes history. `engine.py` retains weighted keyword routing for organizations not configured for ML. `models.py` contains Django database models only.

The existing Fontys mapping is unchanged: ISSD uses `tech-support` / `issd`; TQ administration uses `ict-enrollment-question` / `student-desk-fontysict`; R10 administration uses `r10-campus-question` / `student-desk-r10`; Student+ uses `study-personal-support` / `studentplus`.
