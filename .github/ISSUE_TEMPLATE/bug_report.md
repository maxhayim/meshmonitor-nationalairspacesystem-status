---
name: Bug Report
about: Report a problem with National Airspace System Status
title: "[BUG]"
labels: bug
assignees: ''
---

## What happened
Describe the problem and the exact reply or output.

## Expected
What did you expect? If the FAA NAS Status page (nasstatus.faa.gov) showed something different at the same time, include what it showed.

## How to reproduce
- Command sent (e.g. `!nas airport KSFO`) or run mode (standalone / Auto Responder / Timer Trigger / `--serve`)
- Relevant `NAS_*` settings (**remove secrets**)

## Environment
- National Airspace System Status version (`!nas sources`):
- Python version:
- MeshMonitor version:
- Mesh network (Meshtastic / MeshCore / other):

## Logs
Run with `NAS_DEBUG=true` and paste the stderr output (redact secrets).
