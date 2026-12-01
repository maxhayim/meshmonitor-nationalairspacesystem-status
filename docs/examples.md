# Example Output

Replies below marked **live** were produced by v1.0.0 against the live FAA and AviationWeather.gov services on 2026-12-01 (03:05 UTC, displayed with `NAS_TIMEZONE=America/New_York`). They show the formats; the events themselves are long over. Ground-stop examples are **format examples only**, because no ground stop was active during testing.

---

## Auto Responder (live)

```
!nas
🛫 NAS | 🛑 GS 0 | ⏳ GDP 2 SEA SFO | 🕒 DLY 2 LGA SAN | 🚧 CLSD 5 | 22:05 EST

!nas airport KSFO
🛫 SFO | ⏳ GDP avg 54m (low ceilings) max 3h48m til Dec 1 02:59 EST | 🛬 28L/28R (.308) 🛫 01L/01R AAR 36 | 22:05 EST

!nas airport KMIA
✅ MIA | no FAA delays reported | 22:05 EST

!nas delays
⏳ DELAYS 4 | ⏳ GDP SEA avg 1h01m (wind) | ⏳ GDP SFO avg 54m (low ceilings) | 🕒 LGA DEP 31m-45m ↑ | 🕒 SAN DEP 31m-45m ↑ | 22:05 EST

!nas groundstops
✅ No FAA ground stops | 22:05 EST

!nas closures
🚧 CLOSURES 5 | HNL(2) LAS LAX SAN | !nas airport <ID> for details | 22:05 EST

!nas weather KMIA
🟢 VFR | KMIA 010253Z 12005KT 10SM FEW025 SCT200 BKN250 26/24 A3005

!nas advisories
📋 OPS PLAN | AFTER 0400 SEA GS/GDP? | AFTER 1400 SAN GS/GDP? | AFTER 1500 LAX GS/GDP? | AFTER 1600 TEB GS/GDP/AFP? | AFTER 1600 SFO GS/GDP? | AFTER 1800 LAS GS/GDP? | AFTER 2300 PHX GS? | +4 more

!nas sources
🛫 NAS v1.0.0 | live | events ok | xml ok | wx on | watch all | alerts groundstop,gdp
```

The time at the end of a reply is the FAA's own update time. When the FAA is unreachable it becomes `CACHED <age>`.

## Timer Trigger alerts

Live (first run, `NAS_ALERT_TYPES=all`):

```
⏳ GROUND DELAY | SEA | wind | avg 1h01m max 2h11m | until Dec 1 01:59 EST
⏳ GROUND DELAY | SFO | low ceilings | avg 54m max 3h48m | until Dec 1 02:59 EST
🕒 DEP DELAY | LGA | WX:Wind | 31m-45m ↑
🕒 DEP DELAY | SAN | VOL:Compacted Demand | 31m-45m ↑
➕ 5 more NAS alerts | !nas status
```

The second run five minutes later printed `{"response": ""}`: nothing new.

Format examples (not real events):

```
🛑 GROUND STOP | EWR | thunderstorms | until 16:30 EST | EXT MEDIUM
🛑 EXTENDED GROUND STOP | EWR | thunderstorms | until 17:15 EST | EXT MEDIUM
✅ GROUND STOP ENDED | EWR
🕒 ARR DELAY | EWR | WX:Thunderstorms | 1h01m-1h45m ↑
🚧 CLOSURE | HNL | AD AP CLSD TO F-35 VTOL | until Dec 29 2027 13:00 EST
🌀 AIRSPACE FLOW | FCAA08 | thunderstorms | avg 40m | until 2359
❄️ DEICING | ORD | since 13:05 EST
```

`↑` / `↓` / `→` show the FAA's delay trend (increasing / decreasing / steady). `EXT` is the FAA's stated probability of a ground stop extension.

## Flight categories

| Emoji | Category |
|---|---|
| 🟢 | VFR |
| 🔵 | MVFR |
| 🔴 | IFR |
| 🟣 | LIFR |

## Demo mode

```
🧪 DEMO 🛑 GROUND STOP | SFO | low ceilings | until 18:30 PST
🧪 DEMO ⏳ GROUND DELAY | EWR | wind | avg 54m max 2h10m | until 23:59 EST
🧪 DEMO 🕒 DEP DELAY | ORD | WX:Thunderstorms | 31m-45m ↑
🧪 DEMO 🚧 CLOSURE | DEN | RWY 16R/34L CLSD | until Dec 2 14:00 MST
🧪 DEMO 🟢 VFR | KMIA 011453Z 12008KT 10SM FEW030 27/22 A3002
🧪 DEMO 📋 OPS PLAN | AFTER 1800 ATL GS/GDP? | AFTER 2000 GULF RTE CLOSURES?
🧪 DEMO ✅ GROUND STOP ENDED | SFO
```

## MQTT event

```json
{
  "source": "national-airspace-system-status",
  "version": "v1.0.0",
  "ts": "2026-12-01T20:10:00Z",
  "type": "groundstop_new",
  "mode": "live",
  "message": "🛑 GROUND STOP | EWR | thunderstorms | until 16:30 EST",
  "data": {"kind": "groundstop", "airport": "EWR", "reason": "thunderstorms", "end": "2026-12-01T21:30:00Z", "url": "https://www.fly.faa.gov/adv/...", "key": "groundstop:EWR"}
}
```

(Schema example only; `data` is abbreviated.) Event types: `<kind>_new`, `<kind>_update`, `<kind>_cleared`, and `demo`, where `<kind>` is one of `groundstop`, `gdp`, `delay`, `closure`, `afp`, `deicing`, `other`.
