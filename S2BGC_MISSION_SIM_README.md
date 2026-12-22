# S2-BGC mission simulator

A simulator and checker for S2-BGC (BGC SOLO) float missions. It has two parts:

* `s2bgc_mission_sim.html` is a single page with no dependencies. Open it in any current browser, offline or hosted. To use it, load a log or mission file, see the dive cycles and the sampling scheme, edit values and save the result.
* `s2bgc_mission_sim.py` is a command-line version with the same parser, checks and model (Python 3, standard library only).

It is separate from the ALTO simulator. It does not import, link or share any ALTO file.

## Sources

The tool is built from these documents. Anything taken from elsewhere is listed under [Assumptions](#assumptions).

* *BGC Science Software Manual*: dive phases, the emulator rule, RUDopt options, in-air O2, the drift store limit, and the sensor schedule.
* *Customer_S2-BGC-updates.docx*: standard CPU and science EEPROM values (the "std" column).
* `BGC_SOLO.xlsx`:
  * "Mission Parameters": the meaning of each parameter and the Iridium command groups.
  * "EEPROM Science Parameters": the range of each science value.
  * "Sensor Schedule": schedule ranges and the `4S S1`/`S2`/`S3` commands.
* The S2-BGC checkout manual, and real float console logs, used for the input formats.

## What it reads

Load any mix of the following in one text file. A full console log works. Where a value appears more than once, the last one wins, so a log that changes settings ends in its final state.

| Source | Example |
|---|---|
| `EEP> 1` full listing | `Ztar2          1000` |
| `EEP> a` ASCII mission dump | `Ztar2= 1000\| Zpro2= 1500\|` |
| Iridium command lines | `Z2 99 500 1000 665` |
| `PRM> s` sensor schedule | `S1 0:    0  500    2    0` |
| `PRM> d` science EEPROM (wrapped lines are fine) | `\| aEmuStat    =     0 \|` |
| Science command | `4S 2E sDOairN 30` |

Each Iridium command must have exactly as many values as its group has in the parameter sheet. For example, `Z2` needs Cyc2, Ztar2, Zpro2 and Tlast2. A command with the wrong count is ignored and raises a `CMD_ARGS` warning. Lines starting with `;` are comments. A single setting can also be written `Zpro2 1500`, `Zpro2 = 1500` or `Zpro2: 1500`, with spaces or tabs.

Two values are stored unsigned in the listing and are read back as signed: `Ice_Tc` 65371 becomes -165, and `DiveNo` 65535 becomes -1.

## The dive model

The float runs sub-cycle 0 for Cyc0 dives, then sub-cycle 1 for Cyc1 dives, then sub-cycle 2 for Cyc2 dives, then back to 0. It stops after Ndives dives in all. The simulation starts in sub-cycle 0.

Each dive of sub-cycle N goes through these steps:

1. Sink to ZtarN at the descent speed. FallN cuts this off, and the float then parks wherever it got to.
2. Nseek seeks of STLmin minutes each.
3. Drift: NsamN samples, SAMmnN minutes apart.
4. Sink to ZproN. PwaitN cuts this off. If ZproN is shallower than ZtarN, the profile starts from park depth.
5. Rise at the ascent speed. RiseN cuts this off. The manual says a rise timeout starts the surface phase wherever the float is.
6. At the surface:
   * In-air O2: sDOairN × sDOairTm_s, capped at 20 minutes.
   * GPS: the GPS time you set, capped at GPSsec.
   * Iridium: the Iridium time you set, capped at IRIsec.

The model does not cover:

* buoyancy and seek physics, or pumps
* energy use (the beta page has a rough energy budget; see below)
* ice avoidance
* failed GPS or Iridium contacts
* the pre-mission wait (PchSec, dBarGo, MaxHrs)

Sample counts in the sampling scheme are estimates:

* **BGC sensors:** one sample every dz inside each region of the schedule, from zmin down to whichever is shallower, zmax or the profile start.
* **CTD:** BLOK bins above PB1, AV1×BLOK bins down to PB2, and AV2×BLOK bins below that.
* **Drift samples:** NsamN × EnDrift %, counted from the end of the drift, then decimated by DecDrift.

## Energy budget (beta, not S2-BGC values)

> **Beta, not measured on an S2-BGC.** The energy budget is only in the beta page [`s2bgc_mission_sim_beta.html`](s2bgc_mission_sim_beta.html) and in the CLI with `--energy-budget`. The released page `s2bgc_mission_sim.html` has no energy budget. Only the battery size is real. Most sensor, GPS, Iridium and sleep figures are lab measurements from a different float (UW SOCCOM APEX, Riser et al. 2018). The rest, including the pump, are placeholders. Don't use the lifetimes for planning.

The beta page and the CLI estimate how long the batteries last with the loaded mission and sensor schedule.

**Battery.** 6 Tadiran packs of 8 lithium D cells = 48 cells. Each cell is taken as 19 Ah at 3.6 V (the Tadiran lithium thionyl chloride D-cell rating), so the total is 11.8 MJ. 80 % of that is counted as usable, which gives 9.46 MJ. The 80 % is a placeholder.

**Source for the APEX figures.** Riser, S. C., Swift, D., & Drucker, R. (2018). Profiling floats in SOCCOM: Technical capabilities for studying the Southern Ocean. *JGR Oceans*, 123, 4055–4073, doi [10.1002/2017JC013419](https://doi.org/10.1002/2017JC013419). Table 2 gives energy per 2000 m profile on a UW-built SOCCOM APEX float, measured in the lab under pressure:

| Part | kJ per profile | Share |
|---|---|---|
| Buoyancy pump | 6.42 | 32.4 % |
| ISUS NO3 | 3.62 | 18.3 % |
| SBE41CP CTD | 3.04 | 15.3 % |
| Iridium and GPS | 2.50 | 12.6 % |
| APF9i controller | 1.99 | 10.0 % |
| Durafet pH | 1.28 | 6.5 % |
| Self-discharge | 0.70 | 3.5 % |
| FLBB | 0.16 | 1.3 % (as printed; 0.16 kJ is 0.8 %) |
| Aanderaa optode | 0.10 | 0.5 % |
| **Total** | **19.82** | 5,200 kJ battery → about 262 profiles |

The simulator's model counts energy per sample or per second, so those figures are converted:

| Input | Value | How it was converted |
|---|---|---|
| CTD while profiling | 0.14 W | 3.04 kJ over a ~6 h rise (the paper gives 5–7 h from 2000 m) |
| DOXY sample | 1.4 J | 0.10 kJ / ~70 samples per profile |
| pH sample | 18 J | 1.28 kJ / ~70 samples |
| ECO sample | 2.3 J | FLBB 0.16 kJ / ~70 samples |
| NO3 sample | 52 J | ISUS 3.62 kJ / 70 samples (the paper says 70). The ISUS stays on for the whole rise; the S2-BGC uses a SUNA. |
| GPS and Iridium while on | 2.4 W each | 2.50 kJ for both over ~17 min (a few minutes of GPS, 10–15 min of Iridium) |
| Sleep | 2.3 mW | APF9i controller 1.99 kJ spread over a 10-day cycle |

Still placeholders, with no source: the usable fraction (80 %), the pump (7 W, the checkout pass limit of 14 V × 0.5 A; the APEX pump is a different design), the science board (0.1 W), a CTD drift sample (2 J) and an OCR sample (0.2 J; SOCCOM APEX floats carry no OCR).

**Caveats.** The per-sample values assume about 70 samples per profile, as on the APEX. A mission that samples pH or NO3 much more often gets a much larger energy cost than it may really have, because on the APEX those sensors are mostly powered for the whole rise rather than per sample. Self-discharge (3.5 % on the APEX) is not modelled separately; the usable fraction covers it. The APEX figures come from a few lab floats, and the paper says float-to-float variation is unknown.

**Energy per dive of sub-cycle N** is the sum of:

* pump: (TlastN + PmpBtm + MnSfP + Nseek × mxSeek) s × pump power
* CTD: power × rise time, plus each drift sample
* science board: power × rise time
* each sensor: samples (profile + drift, plus in-air for DOXY) × energy per sample
* GPS and Iridium: power × time on
* sleep: power × dive length

Dives are counted in sub-cycle order (Cyc0, Cyc1, Cyc2, repeat) until the usable energy runs out. The result says how many dives and years the battery lasts and, if Ndives comes first, how much battery is left at the end of the mission. It also shows which parts use the most.

On the beta page, APEX-derived inputs are blue and placeholders orange. An orange warning stays up until you replace them all. Not modelled: the separate pH bias battery, battery voltage drop with temperature, pump power rising with depth, and failed or repeated Iridium calls.

On the beta page, edit the inputs under "Energy inputs"; they aren't saved in the mission file. In the CLI, add `--energy-budget` to print the budget, and `--energy KEY=VALUE` (which turns it on too) to change an input, for example `--energy no3_j=12 --energy pump_w=10`. The keys are `cells`, `cell_ah`, `cell_v`, `usable`, `pump_w`, `ctd_w`, `sci_w`, `ctd_drift_j`, `doxy_j`, `ph_j`, `eco_j`, `ocr_j`, `no3_j`, `gps_w`, `iri_w` and `sleep_w`.

## Rules

**Alarms** are settings that could lose the float or its data. They show as a red banner on the page, and the CLI exits with code 1. **Warnings** are likely mistakes. **Notes** are for information. Rules for a sub-cycle only apply to sub-cycles that actually run within Ndives.

### Alarms

| ID | Rule | Source |
|---|---|---|
| `EMU_ON` | aEmuStat ≠ 0 | Manual: the emulator "must be set to zero for a real deployment" |
| `DEPTH_RATED` | Ztar or Zpro of a running sub-cycle is deeper than the rated depth | Rated depth 2000 dbar, confirmed by the float group |
| `RISE_SHORT` | RiseN is too short to rise from the profile start at the ascent speed | Manual: a rise timeout starts the surface phase, so the float would try GPS and Iridium under water |
| `IRI_ZERO` | IRIsec ≤ 0 | No time to send data |
| `RUDOPT_BAD` | RUDopt is not 0–5, 16, 17 or 18 (0x10–0x12) | Manual RUDopt list |
| `NO_DIVES` | Ndives ≤ 0, or Cyc0, Cyc1 and Cyc2 are all 0 | |
| `DIVE_NONE` | A running sub-cycle has Ztar ≤ 0 and Zpro ≤ 0 | |
| `PUMP_NONE` | MxHiP ≤ 0, or PmpBtm and Pmpslo are both 0 | The float can't pump to rise |
| `SURF_PUMP_NONE` | MnSfP and MxSfP are both 0 | No surface pumping, so the antenna stays awash |
| `WD_OFF` | WD_EN = 0 | A hung CPU is never reset |
| `WD_ZERO` | WDhour ≤ 0 while the watchdog is on | |
| `NO_MISSION` | No mission parameters found in the file | |

### Warnings

| ID | Rule |
|---|---|
| `DEBUG_ON` | aDebPrint ≠ 0. The checkout procedure sets it to 0. |
| `SCI_RANGE` | A science value is outside the range in the EEPROM Science Parameters sheet. sEmu* = -1 is accepted. |
| `RISE_TIGHT` | RiseN leaves less than 25 % spare. |
| `FALL_SHORT` | FallN runs out before Ztar is reached, so the float parks shallower. |
| `PWAIT_SHORT` | PwaitN runs out before Zpro is reached, so the profile starts shallower. |
| `ZPRO_LT_ZTAR` | Zpro < Ztar, so the profile starts from park depth. |
| `ZTAR_ZERO` | Ztar ≤ 0. |
| `GPS_ZERO` | GPSsec ≤ 0, so profiles have no position. |
| `PMPBTM_ZERO` | PmpBtm is 0, so the ascent relies on Pmpslo. |
| `PMP_GT_MAX` | PmpBtm is more than MxHiP. |
| `SURF_PUMP_ORDER` | MnSfP is more than MxSfP. |
| `START_DECK` | dBarGo ≤ 0, so the mission can start on deck. |
| `MAXHRS_ZERO` | MaxHrs ≤ 0. |
| `ICE_RANGE` | Ice checks are on but Ice_Ps is deeper than Ice_Pd. |
| `DRIFT_NEG` | SAMmn or Nsam is negative. |
| `NEG_VALUE` | A setting that only makes sense as 0 or more is negative, for example a depth, a timeout or a pump time. |
| `IRI_SHORT` | IRIsec is under 120 s. It is in seconds, so 10 was probably meant as minutes. |
| `GPS_SHORT` | GPSsec is under 60 s. |
| `PMPBTM_LOW` | PmpBtm is under 30 s (the standard is 135). |
| `SURF_PUMP_LOW` | MnSfP is under 60 s (the standard is 220). |
| `MAXHRS_SHORT` | MaxHrs is under 24 h, so the mission could start by itself before deployment. |
| `START_DEEP` | dBarGo is deeper than the rated depth, so the start trigger can never fire. |
| `NDIVES_LOW` | Ndives is under 10. |
| `ICE_SIGN` | Ice checks are on and Ice_Tc is positive. It is degC × 100 and normally negative (-165). |
| `CYCLE_LONG` | One dive takes more than 30 days, usually because SAMmn was entered in seconds. |
| `SCHED_DENSE` | A sensor takes more than 1000 samples per profile. |
| `SCHED_RANGE` | A schedule value is outside the sheet's limits: EnSen 0–1, EnDrift/DecDrift 0–100, DataT/PackT 0–15, zmin/zmax/dz -1 to 2100. |
| `SCHED_ORDER` | A schedule region is in use but takes no samples (zmin ≥ zmax, or dz ≤ 0). |
| `SCHED_OVERLAP` | Two regions of one sensor overlap. |
| `SCHED_NONE` | No BGC sensor is enabled. |
| `CMD_ARGS` | A command line has the wrong number of values. It is ignored. |
| `MISSING` | Mission parameters are missing; they are treated as 0. |
| `PARSE` | A science command names an unknown parameter. |
| `PARSE_BADNUM` | A known parameter has a value that isn't a whole number, such as `0x10`, `1500.5` or `1,000`. It is ignored. |
| `UNKNOWN_NAME` | A name looks like a typo of a real parameter: wrong capitals (`zpro2`) or a missing or wrong sub-cycle digit (`Zpro`, `Ztar3`). It is ignored. Other unknown names are skipped quietly, because console logs are full of them. |
| `CMD_CASE` | An Iridium command in the wrong case, such as `z2 …`. Command names are case-sensitive. It is ignored. |

### Notes

| ID | Meaning |
|---|---|
| `SUBCYC_UNUSED` | A sub-cycle never runs within Ndives. |
| `DOAIR_CAP` | In-air O2 sampling is longer than the firmware's 20-minute cap. |
| `DRIFT_STORE` | More than about 24 drift samples for a BGC sensor. The manual says (512-16)/4/5 = 24 drift scans fit in the store. |
| `SCHED_SHORT` | A sensor's regions stop above the profile start. |
| `DRIFT_NONE` | Nsam is 0, so there is no drift and no time at park. |
| `DIVENO` | DiveNo ≠ -1, the customer standard before deployment. |
| `PHASE` | Phase ≠ 0. Its meaning isn't documented. |
| `NO_SCI` | No science EEPROM dump in the file. |
| `NO_SCHED` | No sensor schedule dump in the file. |

## Assumptions

The rated depth is **2000 dbar**, confirmed by the float group (the schedule still allows ZMAX up to 2100 dbar for sensor regions). Both tools can change it: `--rated` in the CLI, or the "Rated depth" box on the page.

These are not in the documents:

* **Descent and ascent speed: 10 cm/s each.** These can be changed. 10 cm/s matches the customer standard timeouts, for example Pwait0 20 min for 100 dbar and Rise2 320 min for 1500 dbar.
* **GPS fix 2 min, Iridium 10 min.**
* **Units are taken from the sheet's wording.** FallN, RiseN and PwaitN are minutes. SAMmnN is minutes. GPSsec, IRIsec, MxSfP and MnSfP are seconds.
* **Not checked, because their meaning or units aren't documented:** ABcymn, MinRis, Ventop (real configs use 25, but the sheet lists only 0/1/2) and Phase.

## Page

Here is how to use the page:

* **Load a mission:** drag a file onto the page, or paste the text.
* **Sub-cycle settings:** a grid of Cyc, Ztar, Zpro, Tlast, Fall, Pwait, Rise, SAMmn and Nsam for sub-cycles 0, 1 and 2. Sub-cycles that don't run are dimmed.
* **Sensor schedule:** editable EnSen, EnDrift and DecDrift, plus five regions per sensor.
* **Science EEPROM:** each value with its range and the customer standard value.
* **All mission parameters:** every value with its meaning, grouped by command. You can search them, and filter to show only changed values or values that differ from standard.
* **Time series:** drag to zoom, double-click to reset. A red dot marks a dive whose rise timed out under water. Only the current mission is drawn; the summary figures show "was …" for values you changed.
* **Sampling scheme:** one diagram per sub-cycle that runs.
* **Save:** writes a listing the page can load again, with a header of changes. It also lists the commands to send:
  * Iridium group commands with every value of the group, in order
  * `4S 2E` for science values
  * `4S S1` and `4S S3` for schedule values

Check the commands against the manual before sending them. Parameters marked `*` have no Iridium command and must be set at the console.

The page exposes `window.S2BGC` (`parse`, `check`, `simulate`, …). The pressure test uses it.

## Command line

The Python tools are in `python/`.

```
python python\s2bgc_mission_sim.py path\to\console.log
python python\s2bgc_mission_sim.py --example --params
python python\s2bgc_mission_sim.py mission.txt --set Zpro2=2000 --set Rise2=600 --days 90
python python\s2bgc_mission_sim.py mission.txt --json
python python\s2bgc_mission_sim.py --write-example example_mission.txt
```

Options: `--rated`, `--down`, `--up`, `--gps` and `--tx` change the assumptions. The exit code is 1 when there is an alarm.

## Pressure test

```
python python\s2bgc_pressure_test.py              # Python + page (open the printed /__run URL)
python python\s2bgc_pressure_test.py --python-only
python python\s2bgc_pressure_test.py --logs "path\to\Floats\*\checkout\*.log"
```

The test runs 119 made-up missions through both checkers: 75 settings that could lose the float, and 44 mistakes someone new to the mission is likely to make. Those include units mixed up (hours for minutes, minutes for seconds, feet for dbar), extra zeros, negative depths, swapped or out-of-order command values, commands or names in the wrong case, hex, decimals or commas, the ice threshold without its minus sign, and lab settings left on. With `--logs` it also runs the latest log of each float folder; the report then names those log files, so don't commit a report made with `--logs`.

A case passes when each checker:

* raises the expected findings at the expected level
* raises none of the forbidden ones
* raises no unexpected alarm

The released page, the beta page and Python must also agree exactly, the beta page and Python must give the same energy budget, the parameter and energy tables must be identical in every copy, and the released page must have no energy budget.

The report is `failed_mission_Test.pdf` at the top level. The script writes `python/failed_mission_Test.html` and prints it to PDF with headless Microsoft Edge; use `--no-pdf` to skip that step. Neither the HTML nor `python/s2bgc_pressure_test_results.json` is committed.

## Keeping the two copies in step

`CPU_TABLE`, `SCI_TABLE` and `EXAMPLE` are written out in full in `s2bgc_mission_sim.py`, `s2bgc_mission_sim.html` and `s2bgc_mission_sim_beta.html`; `ENERGY_TABLE` is in `s2bgc_mission_sim.py` and the beta page only. The checks are written once in Python and once in JavaScript in each page, so a change to one copy goes into all three. Rerun the pressure test afterwards; it fails if they drift apart.
