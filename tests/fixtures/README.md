# Test fixtures

| File | Origin |
|---|---|
| `airport_events.json` | **Recorded** from `https://nasstatus.faa.gov/api/airport-events` on 2026-12-01 ~02:57 UTC. The long GDP delay-curve arrays (`dasDelay`) were shortened to three entries; nothing else was changed. |
| `airport_status_information.xml` | **Recorded** from `https://nasstatus.faa.gov/api/airport-status-information` at the same time. |
| `operations_plan.json` | **Recorded** from `https://nasstatus.faa.gov/api/operations-plan` at the same time. |
| `metar_kmia.json` | **Recorded** from `https://aviationweather.gov/api/data/metar?ids=KMIA&format=json` at the same time. |
| `synthetic_ground_stop_events.json` | **Synthetic.** No ground stop was active when the fixtures were recorded. Field names follow those used by the FAA NAS Status web app (`groundStop.impactingCondition`, `startTime`, `endTime`, `probabilityOfExtension`, `advisoryUrl`). |
| `synthetic_ground_stop.xml` | **Synthetic.** The XML element names for ground stops and airspace flow programs (`Ground_Stop_List/Program/End_Time`, `Airspace_Flow_List/Airspace_Flow/CTL_Element`) were not observed live; the parser handles them generically, and an unknown program type, so a different spelling still produces an event. |

Recorded fixtures are public FAA / NOAA data. The NOTAM text in them includes airport FBO phone numbers exactly as published.
