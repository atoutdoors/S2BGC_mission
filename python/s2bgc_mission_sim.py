#!/usr/bin/env python3
"""S2-BGC (BGC SOLO) mission simulator and checker - command-line version.

Standalone: imports nothing from the ALTO tools. Reads an S2-BGC console log
or mission listing, checks it for settings that could lose or kill the float,
simulates the dive cycles and prints every parameter with its meaning.

Input (any mix, in one text file):
  * EEP> 1 full listing        lines like  "Ztar2          1000"
  * EEP> a ASCII mission dump  cells like  " Ztar2= 1000|"
  * Iridium command lines      like        "Z2 99 500 1000 665"  (value count checked)
  * PRM> s sensor schedule     lines like  "S1 0:    0  500    2    0"
  * PRM> d science EEPROM      cells like  "| aEmuStat    =     0 |"
  * Science commands           like        "4S 2E sDOairN 30"
Lines starting with ';' are comments.

Usage:
  python s2bgc_mission_sim.py FILE [--days 60] [--set Zpro2=2000 ...] [--json] [--params]
  python s2bgc_mission_sim.py --example [--write-example FILE]

Sources: BGC Science Software Manual, Customer_S2-BGC-updates.docx and the
"Mission Parameters", "EEPROM Science Parameters" and "Sensor Schedule" sheets
of BGC_SOLO.xlsx. Assumptions are named in ASSUMPTIONS and in the README.
"""
import argparse
import json
import math
import re
import sys

# ---------------------------------------------------------------------------
# Parameter tables.  The same text block is pasted into s2bgc_mission_sim.html;
# the pressure test checks that the two copies are identical.
# name|command group|unit|customer standard|meaning
# ---------------------------------------------------------------------------
CPU_TABLE = """
PchSec|*|||Check pressure every PchSec before the mission starts
MaxHrs|*|h|4320|Start the mission regardless after MaxHrs hours
dBarGo|*|dbar||Depth that triggers the mission start
FstSrf|*|||1 = use the fast-surface function
Z1Pump|*|dbar||Depth of the first pump on descent (pumps TlastN s)
pHBatN|*|||Drift scan number at which the pH battery turns on (0 = always on)
RUDopt|*||5|Iridium RUDICS/SBD option (see the RUDopt list)
ForCTD|*|||1 = BGC CPU talks to the CTD directly
DiveNo|*||-1|Dive counter (customer standard -1 before deployment)
AbrtCd|*||0|Abort code
Phase|*|||Mission phase (not described in the parameter sheet)
Nseek|#||1|Number of seeks for the park depth
STLmin|#|||Settle time for each seek
dTadZ|#||2800|Pump time to rise 100 m
dTsdZ|#|||Pump time to sink 100 m
TlstCF|#|%|5|Percent of the old Tlast value to keep
BinMod|B|||CTD binning: 0, 1 = SBE bins, 2 = SOLO bins, 3 = both
PROup|C|||1 = profile on the way up
BLOK|C|dbar||CTD bin size shallower than PB1
PB1|C|dbar||Shallow break point
PB2|C|dbar|510|Break point 2
AV1|C|||Bins are AV1 x BLOK between PB1 and PB2
AV2|C||2|Bins are AV2 x BLOK deeper than PB2
CTDofZ|C|dbar||Depth at which the CTD pump stops
SAMmn0|D0|min|15|Minutes between drift samples, sub-cycle 0
Nsam0|D0||4|Number of drift samples, sub-cycle 0
SAMmn1|D1|min|30|Minutes between drift samples, sub-cycle 1
Nsam1|D1||4|Number of drift samples, sub-cycle 1
SAMmn2|D2|min|60|Minutes between drift samples, sub-cycle 2
Nsam2|D2||4|Number of drift samples, sub-cycle 2
Ice_Tc|E|degC x100||Ice-detect temperature threshold x 100
Ice_Ps|E|dbar||Shallowest depth to check for ice
Ice_Pd|E|dbar||Deepest depth to start checking temperature
Ice_Mn|E|||Bit flag of months to check for ice (0 = never)
Ice_Sc|E|s|20|Seconds between temperature checks
IceIn|E|||Consecutive ice-detect dives that start winter mode
IceOut|E|||Dives before the float surfaces after winter
FuseMd|f|||Fuse mode: 1 = timed drip, 0 = slugs
dTfldZ|f|ms|1900|Milliseconds at the leak rate to sink 100 m
mxSeek|f||60|Maximum pump time for one seek cycle
SkSLsc|F||600|Time between pressure scans while sinking
AsSLsc|F||900|Time between pressure scans while rising
Pgain|GP||25|SBE pressure gain
Poff|GP||10|SBE pressure offset
Sgain|GS||1000|SBE salinity gain
Soff|GS||1|SBE salinity offset
Tgain|GT||1000|SBE temperature gain
Toff|GT||5|SBE temperature offset
MxHiP|H|s||Maximum time to pump
PmpBtm|H|s|135|Pump seconds to start rising from the bottom
Pmpslo|H|s|16|Extra pump seconds when the ascent is too slow
MinRis|H||14|Minimum allowed ascent rate
OILvac|H||100|Maximum oil vacuum counts
MnSfP|H|s|220|Minimum seconds to run the pump at the surface
VlvDly|H|s||Seconds after the motor starts before the valve closes
ABcymn|I||60|Abort time between satellite contacts
DrfDat|J||1|0 = don't send raw drift data
SndBak|J|||Message types to send back (bit flags)
SrfDft|L|||Surface drift: 0 none, 1 latitude, 2 longitude, 3 both
SrfLon|L|1/20 deg||Target longitude
SrfLat|L|1/20 deg||Target latitude
SrfMxN|L|||Maximum drift-try intervals
SrfInt|L|min|20|Minutes between GPS fixes
Ndives|N||999|Maximum number of dives
GPSsec|S|s||Maximum time to try for a GPS fix
IRIsec|S|s|600|Maximum time to try SBD/RUDICS
MxSfP|S|s|300|Maximum time to pump at the surface
Fall0|T0|min|150|Maximum minutes to fall to park depth, sub-cycle 0
Rise0|T0|min|140|Maximum minutes to rise from profile depth, sub-cycle 0
Pwait0|T0|min|20|Maximum minutes to fall from park to profile depth, sub-cycle 0
Fall1|T1|min|300|Maximum minutes to fall to park depth, sub-cycle 1
Rise1|T1|min|280|Maximum minutes to rise from profile depth, sub-cycle 1
Pwait1|T1|min|40|Maximum minutes to fall from park to profile depth, sub-cycle 1
Fall2|T2|min|300|Maximum minutes to fall to park depth, sub-cycle 2
Rise2|T2|min|320|Maximum minutes to rise from profile depth, sub-cycle 2
Pwait2|T2|min|100|Maximum minutes to fall from park to profile depth, sub-cycle 2
UNBINd|U||1|1 = send raw (unbinned) CTD data
UBZmax|U|dbar|5|Depth to start sending raw scans
UBn|U||50|Maximum number of raw scans to send
Ventop|V|||0 = nothing, 1 = report LLD output, 2 = run vent
Ventsc|V|s||Maximum seconds to run the air vent
WD_EN|W||1|1 = watchdog enabled
WDhour|W|h|24|Hours without watchdog service before it resets the CPU
XP0|X|||Drift pump time after falling 100 m
XP1|X|||Bottom pump time before closing the valve
XP2|X|||Bottom pump time after closing the valve
XPdly|X|||Wait before ascending after the pump valve closes
XP0dZ|X|dbar|150|Depth falling past drift before pumping
Cyc0|Z0||999|Sub-cycle 0 dives before moving to sub-cycle 1
Ztar0|Z0|dbar|500|Target park depth, sub-cycle 0
Zpro0|Z0|dbar|600|Profile depth, sub-cycle 0
Tlast0|Z0|s|732|Pump time to be neutral at park, sub-cycle 0
Cyc1|Z1||999|Sub-cycle 1 dives before moving to sub-cycle 2
Ztar1|Z1|dbar|1000|Target park depth, sub-cycle 1
Zpro1|Z1|dbar|1200|Profile depth, sub-cycle 1
Tlast1|Z1|s|475|Pump time to be neutral at park, sub-cycle 1
Cyc2|Z2||999|Sub-cycle 2 dives before moving back to sub-cycle 0
Ztar2|Z2|dbar|1000|Target park depth, sub-cycle 2
Zpro2|Z2|dbar|1500|Profile depth, sub-cycle 2
Tlast2|Z2|s|475|Pump time to be neutral at park, sub-cycle 2
Vac0|*|||Vacuum calibration (no description in the parameter sheet)
Vac10|*|||Vacuum calibration (no description in the parameter sheet)
CBat5|*|||CPU battery calibration (no description in the parameter sheet)
CBat6|*|||CPU battery calibration (no description in the parameter sheet)
PBat12|*|||Pump battery calibration (no description in the parameter sheet)
PBat15|*|||Pump battery calibration (no description in the parameter sheet)
pHBtLo|*|||pH battery calibration (no description in the parameter sheet)
pHBtHi|*|||pH battery calibration (no description in the parameter sheet)
Mcur0|*|||Motor current calibration (no description in the parameter sheet)
Mcur1|*|||Motor current calibration (no description in the parameter sheet)
IRIepL|*||17531|Iridium epoch, low word
IRIepH|*||6914|Iridium epoch, high word
CBmin|*||600|CPU battery minimum
PBmin|*||1250|Pump battery minimum
VACmn|*||600|Vacuum minimum
MCmax|*||5000|Motor current maximum
MaxNLI|*||600|No description in the parameter sheet
pHBtmn|*||600|pH battery minimum
RDXph0|*|||RUDICS phone number, part 1
RDXph1|*|||RUDICS phone number, part 2
RDXph2|*|||RUDICS phone number, part 3
SOLOsn|*|||Float serial number
CPUsn|*|||CPU board serial number
AUXsn|*|||Auxiliary board serial number
CTDsn|*|||CTD serial number
"""

# name|default|min|max|meaning   (EEPROM Science Parameters sheet; default is the
# customer standard where Customer_S2-BGC-updates gives one)
SCI_TABLE = """
aSerNo||0|9999|Serial number
aProfNum|-1|-1|9999|Dive number
aEmuStat|0|-32768|32767|Emulator control flags (must be 0 for a real deployment)
aDebPrint|0|-32768|32767|Debug print bit flags
sMajVer||0|9999|Science code major version
sMinVer||0|9999|Science code minor version
sSerNo||0|9999|Science board serial number
sHeapFree|1000|0|10000|Minimum free space to keep for the heap
sV14gain||0|4000|V14 inverse gain (counts per 10 V)
sV14off||-4000|4000|V14 offset (counts)
sIgain||0|4000|Current inverse gain (counts per A)
sIoff||-4000|4000|Current offset (counts)
sDOairTm_s|15|5|60|DOX in-air sampling interval (seconds)
sDOairN|30|-1|100|DOX in-air number of samples (-1 = no auto stop)
sSendPr|255|-32768|32767|Bit flag of BGC sensor P-series to send
phDec|1|1|2000|Decimation for the pH non-Vref channel
sEmuZmax||1|3000|Emulated maximum profile depth (dbar)
sEmuZdrft||1|3000|Emulated drift depth (dbar)
sEmuW||0|400|Emulated ascent speed (cm/s)
sEmuWdn||0|400|Emulated descent speed (cm/s)
sJumpChk|1|0|1|Enable the erroneous pressure jump check
"""


def _table(text):
    rows = []
    for ln in text.strip().splitlines():
        rows.append(ln.split("|"))
    return rows


CPU = {r[0]: {"name": r[0], "cmd": r[1], "unit": r[2],
              "std": (int(r[3]) if r[3] != "" else None), "mean": r[4]}
       for r in _table(CPU_TABLE)}
CPU_ORDER = [r[0] for r in _table(CPU_TABLE)]
SCI = {r[0]: {"name": r[0], "std": (int(r[1]) if r[1] != "" else None),
              "min": int(r[2]), "max": int(r[3]), "mean": r[4]}
       for r in _table(SCI_TABLE)}
SCI_ORDER = [r[0] for r in _table(SCI_TABLE)]

# Iridium command groups in sheet order (value count must match).
GROUPS = {}
for _n in CPU_ORDER:
    _c = CPU[_n]["cmd"]
    if _c != "*":
        GROUPS.setdefault(_c, []).append(_n)

SENSORS = ["CTD", "DOXY", "pH", "ECO", "OCR", "NO3"]
SENS_FIELDS = ["EnSen", "EnDrift", "DecDrift", "DataT", "PackT"]
RUDOPT = {0: "primary, then 1 SBD", 1: "primary only", 2: "backup only",
          3: "primary, then backup", 4: "backup, then primary",
          5: "backup, then 1 SBD", 16: "SBD only (0x10)",
          17: "primary, then all SBD (0x11)", 18: "backup, then all SBD (0x12)"}
SIGNED16 = {"Ice_Tc", "DiveNo"}
# Settings that make no sense below 0 (SAMmn/Nsam have their own check).
NONNEG = ["PchSec", "MaxHrs", "dBarGo", "Z1Pump", "pHBatN"] + [
    n for n in CPU_ORDER if CPU[n]["cmd"] not in ("*", "GP", "GS", "GT", "D0", "D1", "D2")
    and n not in ("Ice_Tc", "SrfLon", "SrfLat")]   # stored unsigned in the listing (65371 = -165)

ASSUMPTIONS = {
    "rated": 2000,       # dbar. Confirmed by the float group (Dec 2026)
    "down": 10.0,        # cm/s descent speed (not in the documents; editable)
    "up": 10.0,          # cm/s ascent speed (not in the documents; editable)
    "gps": 2.0,          # minutes for a GPS fix
    "tx": 10.0,          # minutes for Iridium
    "drift_store": 24,   # manual: (512-16)/4 = 124 datum / 5 = 24 drift scans max
    "doair_cap_s": 1200, # manual: in-air sampling hard-coded 20 minute limit
    "margin": 1.25,      # warn when a timeout leaves less than 25 % spare
    "long_days": 30,     # tool threshold: warn when one dive takes longer
    "dense": 1000,       # tool threshold: warn above this many samples per profile per sensor
}

# BETA energy budget inputs: key|label|default|unit|source.  Only the battery
# size (6 Tadiran packs x 8 D cells) is real.  Sources starting "APEX:" are lab
# measurements on a different float (UW SOCCOM APEX, Riser et al. 2018, JGR Oceans
# 123, doi 10.1002/2017JC013419) converted to this model; "Placeholder" ones are
# made up.  Same block in s2bgc_mission_sim_beta.html.
ENERGY_TABLE = """
cells|Battery cells|48|cells|You: 6 Tadiran packs x 8 lithium D cells
cell_ah|Capacity per cell|19|Ah|Tadiran lithium D-cell datasheet (TL-5930 class); check your cell model
cell_v|Cell voltage|3.6|V|Tadiran lithium thionyl chloride, nominal
usable|Usable fraction|80|%|Placeholder: allowance for cold, passivation and pump surges
pump_w|Pump power|7|W|Placeholder: checkout pass limit 14 V x 0.5 A, not a measured draw (APEX pump, a different design: 6.42 kJ per profile)
ctd_w|CTD while profiling|0.14|W|APEX: Riser et al. 2018 Table 2, SBE41CP 3.04 kJ per 2000 m profile over a ~6 h ascent
sci_w|Science board while profiling|0.1|W|Placeholder, not measured
ctd_drift_j|CTD drift sample|2|J|Placeholder, not measured
doxy_j|DOXY sample|1.4|J|APEX: Riser et al. 2018 Table 2, Aanderaa optode 0.10 kJ per profile / ~70 samples
ph_j|pH sample|18|J|APEX: Riser et al. 2018 Table 2, Durafet pH 1.28 kJ per profile / ~70 samples
eco_j|ECO sample|2.3|J|APEX: Riser et al. 2018 Table 2, FLBB 0.16 kJ per profile / ~70 samples
ocr_j|OCR sample|0.2|J|Placeholder, not measured
no3_j|NO3 (SUNA) sample|52|J|APEX: Riser et al. 2018 Table 2, ISUS (not SUNA) 3.62 kJ per profile / 70 samples; on for the whole rise
gps_w|GPS while on|2.4|W|APEX: Riser et al. 2018 Table 2, Iridium and GPS together 2.50 kJ over ~17 min on the surface
iri_w|Iridium while on|2.4|W|APEX: Riser et al. 2018 Table 2, Iridium and GPS together 2.50 kJ over ~17 min on the surface
sleep_w|Sleep (CPU and boards)|0.0023|W|APEX: Riser et al. 2018 Table 2, APF9i controller 1.99 kJ per 10-day cycle
"""
ENERGY_ORDER = [r[0] for r in _table(ENERGY_TABLE)]
ENERGY = {r[0]: {"label": r[1], "default": float(r[2]), "unit": r[3], "src": r[4]} for r in _table(ENERGY_TABLE)}
SENS_J = {1: "doxy_j", 2: "ph_j", 3: "eco_j", 4: "ocr_j", 5: "no3_j"}
EN_PARTS = ["Pump", "CTD", "Science board", "DOXY", "pH", "ECO", "OCR", "NO3", "GPS", "Iridium", "Sleep"]


EXAMPLE = """; S2-BGC example mission: Customer_S2-BGC-updates standard values,
; with Cyc0 1 and Cyc1 1 so all three sub-cycles show (as in a typical
; deployment), and the sensor schedule from a 2025 lab configuration.
; Values the customer document doesn't give are the parameter-sheet template.
SOLOsn 0
CPUsn 0
AUXsn 0
CTDsn 0
Poff 10
Pgain 25
Toff 5
Tgain 1000
Soff 1
Sgain 1000
IRIepL 17531
IRIepH 6914
PROup 1
BLOK 1
PB1 10
PB2 510
AV1 2
AV2 2
CBmin 600
PBmin 1250
VACmn 600
MCmax 5000
MaxNLI 600
OILvac 100
pHBtmn 600
DiveNo -1
AbrtCd 0
Phase 0
PchSec 600
MaxHrs 4320
dBarGo 50
ABcymn 60
Cyc0 1
Cyc1 1
Cyc2 999
Ztar0 500
Ztar1 1000
Ztar2 1000
Zpro0 600
Zpro1 1200
Zpro2 1500
Tlast0 732
Tlast1 475
Tlast2 475
Rise0 140
Rise1 280
Rise2 320
Fall0 150
Fall1 300
Fall2 300
SAMmn0 15
SAMmn1 30
SAMmn2 60
Nsam0 4
Nsam1 4
Nsam2 4
Pwait0 20
Pwait1 40
Pwait2 100
MxHiP 600
PmpBtm 135
Pmpslo 16
MinRis 14
VlvDly 0
MnSfP 220
MxSfP 300
GPSsec 600
IRIsec 600
dTadZ 2800
dTsdZ 1900
FuseMd 0
dTfldZ 1900
mxSeek 60
Nseek 1
STLmin 10
TlstCF 5
Ventsc 10
Ventop 25
SkSLsc 600
AsSLsc 900
Ndives 999
CTDofZ 1
SrfDft 0
SrfLon 0
SrfLat 0
SrfMxN 0
SrfInt 20
BinMod 0
UNBINd 1
UBZmax 5
UBn 50
DrfDat 1
SndBak 511
WD_EN 1
WDhour 24
Ice_Pd 40
Ice_Ps 20
Ice_Mn 0
Ice_Tc -165
Ice_Sc 20
IceIn 5
IceOut 3
XP0 0
XP1 0
XP2 0
XPdly 0
XP0dZ 150
FstSrf 0
Z1Pump 100
pHBatN 0
RUDopt 5
ForCTD 0
schedule parameters for sensors (nb=60):
S0:    1  100    1    0    6
S1:    1  100    1    0    6
S2:    1  100    1    0   10
S3:    1  100    1    0    6
S4:    1    0    1    0   10
S5:    1    0    1    0    6
schedule parameters for depth regions (nb=240):
S0 0:    0 2000    2    1
S0 1:   -1   -1   -1    0
S0 2:   -1   -1   -1    0
S0 3:   -1   -1   -1    0
S0 4:   -1   -1   -1    0
S1 0:    0  500    2    0
S1 1:  500 1000    4    0
S1 2: 1000 2000   20    0
S1 3:   -1   -1   -1    0
S1 4:   -1   -1   -1    0
S2 0:    0  500    2    0
S2 1:  500 1000    4    0
S2 2: 1000 2000   20    0
S2 3:   -1   -1   -1    0
S2 4:   -1   -1   -1    0
S3 0:    0  200    2    0
S3 1:  200  500    4    0
S3 2:  500 1000   10    0
S3 3: 1000 2000   20    0
S3 4:   -1   -1   -1    0
S4 0:    0  250    2    0
S4 1:   -1   -1   -1    0
S4 2:   -1   -1   -1    0
S4 3:   -1   -1   -1    0
S4 4:   -1   -1   -1    0
S5 0:    0  100    5    0
S5 1:  100  200   10    0
S5 2:  200  400   15    0
S5 3:  400  600   25    0
S5 4:  600 2000   50    0
schedule parameters for sensor variables (nb=24):
S0:  5000  1000
S1:  5000  1000
S2: 25000    50
S3:   500     1
S4:     0     1
S5:  1000 10000
| aSerNo      =     0 | aProfNum    =    -1 | aEmuStat    =     0 | aDebPrint   =     0 |
| sHeapFree   =  1000 | sDOairTm_s  =    15 | sDOairN     =    30 | sSendPr     =   255 |
| phDec       =     1 | sEmuZmax    =    -1 | sEmuZdrft   =    -1 | sEmuW       =    -1 |
| sEmuWdn     =    -1 | sJumpChk    =     1 |
"""

# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------
RE_CELL = re.compile(r"([A-Za-z][A-Za-z0-9_]*)\s*=\s*(-?\d+)")
RE_LINE = re.compile(r"^\s*([A-Za-z][A-Za-z0-9_]*)(?:\s*[=:]\s*|\s+)(-?\d+)\s*$")
RE_BADVAL = re.compile(r"^\s*([A-Za-z][A-Za-z0-9_]*)(?:\s*[=:]\s*|\s+)(\S+)\s*$")
RE_CMDI = re.compile(r"^\s*(B|C|D[0-2]|E|GP|GS|GT|H|I|J|L|N|S|T[0-2]|U|V|W|X|Z[0-2])((?:\s+-?\d+)+)\s*$", re.I)
RE_SENS = re.compile(r"^\s*S([0-5]):\s+(-?\d+)\s+(-?\d+)\s+(-?\d+)\s+(-?\d+)\s+(-?\d+)\s*$")
RE_REG = re.compile(r"^\s*S([0-5])\s+([0-4]):\s+(-?\d+)\s+(-?\d+)\s+(-?\d+)\s+(-?\d+)\s*$")
RE_VAR = re.compile(r"^\s*S([0-5]):\s+(-?\d+)\s+(-?\d+)\s*$")
RE_CMD = re.compile(r"^\s*(#|B|C|D[0-2]|E|f|F|GP|GS|GT|H|I|J|L|N|S|T[0-2]|U|V|W|X|Z[0-2])((?:\s+-?\d+)+)\s*$")
RE_SCICMD = re.compile(r"^\s*(?:4S\s+)?2E\s+([A-Za-z]\w*)\s+(-?\d+)\s*$")


def empty_sched():
    return {"sens": {}, "reg": {}, "var": {}}


def signed16(name, v):
    if name in SIGNED16 and v > 32767:
        return v - 65536
    return v


def parse(text):
    """Return a mission dict: cpu, sci, sched, issues (parse problems)."""
    m = {"cpu": {}, "sci": {}, "sched": empty_sched(), "issues": [], "bt": {}}
    text = text.replace("\r", "")
    lines = text.split("\n")
    # Science dump cells can wrap across lines: join pipe-bounded text first.
    joined = " ".join(lines)
    for mm in re.finditer(r"\|\s*([A-Za-z]\w*)\s*=\s*(-?\d+)", joined):
        n, v = mm.group(1), int(mm.group(2))
        if n in SCI:
            m["sci"][n] = v
    for ln in lines:
        s = ln.strip()
        if not s or s.startswith(";"):
            continue
        mm = RE_SCICMD.match(s)
        if mm:
            if mm.group(1) in SCI:
                m["sci"][mm.group(1)] = int(mm.group(2))
            else:
                m["issues"].append(("PARSE", "Unknown science parameter in '%s': ignored" % s))
            continue
        mm = RE_REG.match(s)
        if mm:
            sn, k = int(mm.group(1)), int(mm.group(2))
            m["sched"]["reg"].setdefault(sn, [[-1, -1, -1, 0] for _ in range(5)])
            m["sched"]["reg"][sn][k] = [int(mm.group(i)) for i in range(3, 7)]
            continue
        mm = RE_SENS.match(s)
        if mm:
            m["sched"]["sens"][int(mm.group(1))] = [int(mm.group(i)) for i in range(2, 7)]
            continue
        mm = RE_VAR.match(s)
        if mm:
            m["sched"]["var"][int(mm.group(1))] = [int(mm.group(2)), int(mm.group(3))]
            continue
        mm = RE_CMD.match(s)
        if mm:
            g = mm.group(1)
            vals = [int(x) for x in mm.group(2).split()]
            names = GROUPS[g]
            if len(vals) != len(names):
                m["issues"].append(("CMD_ARGS", "Command '%s' needs %d value%s (%s), got %d: ignored"
                                    % (s, len(names), "" if len(names) == 1 else "s",
                                       " ".join(names), len(vals))))
            else:
                for n, v in zip(names, vals):
                    m["cpu"][n] = v
            continue
        mm = RE_CMDI.match(s)
        if mm:
            m["issues"].append(("CMD_CASE", "Command '%s' isn't recognised: command names are case-sensitive (did you mean %s?). Ignored."
                                % (s, mm.group(1).upper())))
            continue
        if "|" in s and "=" in s:
            for mm in RE_CELL.finditer(s):
                n, v = mm.group(1), int(mm.group(2))
                if n in CPU:
                    m["cpu"][n] = signed16(n, v)
                elif n.startswith("BT"):
                    m["bt"][n] = v
            continue
        mm = RE_LINE.match(s)
        if mm:
            n, v = mm.group(1), int(mm.group(2))
            if n in CPU:
                m["cpu"][n] = signed16(n, v)
            elif n in SCI:
                m["sci"][n] = v
            elif n.startswith("BT"):
                m["bt"][n] = v
            elif hint(n):
                # only names that look like a typo of a real parameter: console
                # logs hold many other "name value" lines (sensor settings etc.)
                m["issues"].append(("UNKNOWN_NAME", "'%s': %s isn't an S2-BGC parameter%s. Ignored."
                                    % (s, n, hint(n))))
            continue
        mm = RE_BADVAL.match(s)
        if mm and (mm.group(1) in CPU or mm.group(1) in SCI):
            m["issues"].append(("PARSE_BADNUM", "'%s': %s needs a whole number (no decimals, commas or hex). Ignored."
                                % (s, mm.group(1))))
    return m


def hint(n):
    for k in CPU_ORDER + SCI_ORDER:
        if k.lower() == n.lower():
            return " (names are case-sensitive: did you mean %s?)" % k
    for k in CPU_ORDER + SCI_ORDER:
        if k.rstrip("012").lower() == n.rstrip("0123456789").lower() and k != k.rstrip("012"):
            return " (did you mean %s0, %s1 or %s2, one per sub-cycle?)" % ((k.rstrip("012"),) * 3)
    return ""


def apply_sets(m, sets):
    for s in sets or []:
        if "=" not in s:
            raise SystemExit("--set needs NAME=VALUE, got %r" % s)
        n, v = s.split("=", 1)
        n = n.strip()
        v = int(v)
        if n in CPU:
            m["cpu"][n] = v
        elif n in SCI:
            m["sci"][n] = v
        else:
            raise SystemExit("Unknown parameter %r" % n)
    return m


# ---------------------------------------------------------------------------
# Model helpers
# ---------------------------------------------------------------------------
def g(m, n, d=0):
    v = m["cpu"].get(n)
    return d if v is None else v


def chain(m):
    """Sub-cycles that run, in order, within Ndives (sim starts at sub-cycle 0)."""
    nd = g(m, "Ndives")
    cyc = [g(m, "Cyc0"), g(m, "Cyc1"), g(m, "Cyc2")]
    if nd <= 0 or all(c <= 0 for c in cyc):
        return []
    seq, done, n = [], 0, 0
    for _ in range(9):
        if done >= nd:
            break
        c = cyc[n]
        if c > 0:
            k = min(c, nd - done)
            seq.append((n, k))
            done += k
        n = (n + 1) % 3
    return seq


def running(m):
    return sorted({n for n, _ in chain(m)})


def dive_plan(m, n, opt):
    """Kinematics of one dive of sub-cycle n. Times in minutes, depths in dbar."""
    down = opt["down"] * 0.6   # cm/s -> m/min (1 dbar ~ 1 m)
    up = opt["up"] * 0.6
    ztar, zpro = g(m, "Ztar%d" % n), g(m, "Zpro%d" % n)
    fall, pwait, rise = g(m, "Fall%d" % n), g(m, "Pwait%d" % n), g(m, "Rise%d" % n)
    sam, nsam = g(m, "SAMmn%d" % n), g(m, "Nsam%d" % n)
    p = {"n": n}
    tz = max(ztar, 0) / down
    p["t_fall"] = min(tz, max(fall, 0))
    p["park_short"] = tz > max(fall, 0) + 1e-9
    p["park"] = p["t_fall"] * down if p["park_short"] else float(max(ztar, 0))
    p["t_seek"] = max(g(m, "Nseek"), 0) * max(g(m, "STLmin"), 0)
    p["t_drift"] = max(sam, 0) * max(nsam, 0)
    if zpro > p["park"]:
        need = (zpro - p["park"]) / down
        p["t_pwait"] = min(need, max(pwait, 0))
        p["pro_short"] = need > max(pwait, 0) + 1e-9
        p["pro"] = p["park"] + p["t_pwait"] * down if p["pro_short"] else float(zpro)
    else:
        p["t_pwait"] = 0.0
        p["pro"] = p["park"]
        p["pro_short"] = False
    need_up = p["pro"] / up
    p["t_rise_need"] = need_up
    p["t_rise"] = min(need_up, max(rise, 0))
    p["end"] = p["pro"] - p["t_rise"] * up
    if p["end"] < 0.01:
        p["end"] = 0.0
    n_air = m["sci"].get("sDOairN", 0)
    t_air_s = m["sci"].get("sDOairTm_s", 0)
    if n_air is None or t_air_s is None:
        air = 0.0
    elif n_air < 0:
        air = opt["doair_cap_s"]
    else:
        air = min(max(n_air, 0) * max(t_air_s, 0), opt["doair_cap_s"])
    p["t_air"] = air / 60.0 if m["sci"] else 0.0
    p["t_gps"] = min(opt["gps"], max(g(m, "GPSsec"), 0) / 60.0)
    p["t_tx"] = min(opt["tx"], max(g(m, "IRIsec"), 0) / 60.0)
    p["t_surf"] = p["t_air"] + p["t_gps"] + p["t_tx"]
    p["total"] = p["t_fall"] + p["t_seek"] + p["t_drift"] + p["t_pwait"] + p["t_rise"] + p["t_surf"]
    return p


def region_count(zmin, zmax, dz, zs):
    if zmin < 0 or zmax <= zmin or dz <= 0:
        return 0
    top = min(zmax, zs)
    if top <= zmin:
        return 0
    return int(math.ceil((top - zmin) / float(dz)))


def sampling(m, n, opt):
    """Estimated samples per sensor for one dive of sub-cycle n."""
    p = dive_plan(m, n, opt)
    zs = p["pro"]
    out = []
    nsam = max(g(m, "Nsam%d" % n), 0)
    # CTD binned profile
    if g(m, "PROup", 1):
        blok = max(g(m, "BLOK", 1), 1)
        pb1, pb2 = g(m, "PB1"), g(m, "PB2")
        av1, av2 = max(g(m, "AV1", 1), 1), max(g(m, "AV2", 1), 1)
        c = 0
        c += region_count(0, pb1, blok, zs)
        c += region_count(pb1, pb2, av1 * blok, zs)
        c += region_count(pb2, 100000, av2 * blok, zs)
        ctd = c
    else:
        ctd = 0
    out.append({"s": 0, "name": "CTD", "on": True, "profile": ctd, "drift": nsam,
                "regions": []})
    for s in range(1, 6):
        sp = m["sched"]["sens"].get(s)
        regs = m["sched"]["reg"].get(s, [])
        on = bool(sp and sp[0] == 1)
        prof, rlist = 0, []
        for k, r in enumerate(regs):
            c = region_count(r[0], r[1], r[2], zs)
            if r[0] >= 0 and r[2] > 0 and r[1] > r[0]:
                rlist.append({"k": k, "zmin": r[0], "zmax": r[1], "dz": r[2], "count": c if on else 0})
            prof += c
        drift = 0
        if on and sp:
            win = int(math.floor(nsam * max(min(sp[1], 100), 0) / 100.0))
            dec = max(sp[2], 1)
            drift = int(math.ceil(win / float(dec))) if win > 0 else 0
        out.append({"s": s, "name": SENSORS[s], "on": on, "profile": prof if on else 0,
                    "drift": drift, "regions": rlist,
                    "air": (max(m["sci"].get("sDOairN", 0) or 0, 0) if s == 1 and on else 0)})
    return out


# ---------------------------------------------------------------------------
# Checks.  Each finding: (id, level, message); level alarm | warn | note.
# ---------------------------------------------------------------------------
def check(m, opt=None):
    o = dict(ASSUMPTIONS)
    o.update(opt or {})
    f = []

    def add(i, lv, msg):
        f.append({"id": i, "level": lv, "msg": msg})

    for i, msg in m.get("issues", []):
        add(i, "warn", msg)

    cpu, sci = m["cpu"], m["sci"]
    if not cpu:
        add("NO_MISSION", "alarm", "No S2-BGC mission parameters were found in the file.")
        return f
    miss = [n for n in CPU_ORDER if CPU[n]["cmd"] != "*" and n not in cpu]
    if miss:
        add("MISSING", "warn", "Mission parameters missing from the file (taken as 0): " + ", ".join(miss))

    runs = running(m)
    nd, cyc = g(m, "Ndives"), [g(m, "Cyc%d" % i) for i in range(3)]
    if nd <= 0:
        add("NO_DIVES", "alarm", "Ndives is %d: the float will not dive." % nd)
    elif not runs:
        add("NO_DIVES", "alarm", "Cyc0, Cyc1 and Cyc2 are all 0: no sub-cycle has any dives.")
    for n in range(3):
        if n not in runs and nd > 0 and any(c > 0 for c in cyc):
            add("SUBCYC_UNUSED", "note", "Sub-cycle %d never runs within Ndives %d (Cyc0..2 = %s), so its settings aren't checked."
                % (n, nd, "/".join(str(c) for c in cyc)))

    # emulator / debug
    if "aEmuStat" in sci and sci["aEmuStat"] != 0:
        add("EMU_ON", "alarm", "aEmuStat is %d. The science manual says the emulator must be set to zero for a real deployment."
            % sci["aEmuStat"])
    if "aDebPrint" in sci and sci["aDebPrint"] != 0:
        add("DEBUG_ON", "warn", "aDebPrint is %d; the checkout procedure sets it to 0 before deployment." % sci["aDebPrint"])
    if not sci:
        add("NO_SCI", "note", "No science-board EEPROM (PRM> d) in the file, so aEmuStat, aDebPrint and in-air O2 aren't checked.")
    if not m["sched"]["sens"] and not m["sched"]["reg"]:
        add("NO_SCHED", "note", "No sensor schedule (PRM> s) in the file, so BGC sampling isn't checked or drawn.")
    for n in SCI_ORDER:
        if n in sci and not (SCI[n]["min"] <= sci[n] <= SCI[n]["max"]):
            if n.startswith("sEmu") and sci[n] == -1:
                continue   # -1 = unused emulator value in every real config
            add("SCI_RANGE", "warn", "%s = %d is outside its documented range %d to %d."
                % (n, sci[n], SCI[n]["min"], SCI[n]["max"]))
    if "sDOairN" in sci and "sDOairTm_s" in sci and sci["sDOairN"] != 0:
        tot = sci["sDOairN"] * sci["sDOairTm_s"]
        if sci["sDOairN"] < 0 or tot > o["doair_cap_s"]:
            add("DOAIR_CAP", "note", "In-air O2 sampling (sDOairN %d x sDOairTm_s %d s) is cut off by the firmware's 20-minute limit."
                % (sci["sDOairN"], sci["sDOairTm_s"]))

    # comms
    ru = g(m, "RUDopt", None) if "RUDopt" in cpu else None
    if ru is not None and ru not in RUDOPT:
        add("RUDOPT_BAD", "alarm", "RUDopt %d isn't one of the documented options (0-5, 0x10, 0x11, 0x12): the float may never send its data." % ru)
    if g(m, "IRIsec") <= 0:
        add("IRI_ZERO", "alarm", "IRIsec is %d: the float gets no time to send data over Iridium." % g(m, "IRIsec"))
    elif g(m, "IRIsec") < 120:
        add("IRI_SHORT", "warn", "IRIsec is %d s (it is in seconds; the standard is 600): likely too short to send a profile." % g(m, "IRIsec"))
    if g(m, "GPSsec") <= 0:
        add("GPS_ZERO", "warn", "GPSsec is %d: no time for a GPS fix, so profiles have no position." % g(m, "GPSsec"))
    elif g(m, "GPSsec") < 60:
        add("GPS_SHORT", "warn", "GPSsec is %d s (it is in seconds; the standard is 600): likely too short for a GPS fix." % g(m, "GPSsec"))
    if 0 < g(m, "PmpBtm") < 30:
        add("PMPBTM_LOW", "warn", "PmpBtm is %d s (it is in seconds; the standard is 135): the float may be slow to leave the bottom." % g(m, "PmpBtm"))
    if "MnSfP" in cpu and 0 < g(m, "MnSfP") < 60:
        add("SURF_PUMP_LOW", "warn", "MnSfP is %d s (it is in seconds; the standard is 220): the antenna may not rise clear of the water." % g(m, "MnSfP"))
    neg = [n for n in NONNEG if n in cpu and cpu[n] < 0]
    if neg:
        add("NEG_VALUE", "warn", "Negative values where only 0 or more makes sense: " + ", ".join("%s %d" % (n, cpu[n]) for n in neg))
    if 0 < nd < 10:
        add("NDIVES_LOW", "warn", "Ndives is %d: the float stops diving after %d dive%s." % (nd, nd, "" if nd == 1 else "s"))

    # pumping
    if g(m, "MxHiP") <= 0:
        add("PUMP_NONE", "alarm", "MxHiP (maximum time to pump) is %d: the float can't pump oil out to rise." % g(m, "MxHiP"))
    elif g(m, "PmpBtm") <= 0 and g(m, "Pmpslo") <= 0:
        add("PUMP_NONE", "alarm", "PmpBtm and Pmpslo are both 0: the float never pumps to leave the bottom of the profile.")
    else:
        if g(m, "PmpBtm") <= 0:
            add("PMPBTM_ZERO", "warn", "PmpBtm is 0: the float starts its ascent only on Pmpslo pumps when it is too slow.")
        if g(m, "PmpBtm") > g(m, "MxHiP"):
            add("PMP_GT_MAX", "warn", "PmpBtm %d s is more than MxHiP %d s, the most the float may pump." % (g(m, "PmpBtm"), g(m, "MxHiP")))
    if g(m, "MnSfP") <= 0 and g(m, "MxSfP") <= 0:
        add("SURF_PUMP_NONE", "alarm", "MnSfP and MxSfP are both 0: the float doesn't pump at the surface, so the antenna may stay under water.")
    elif g(m, "MnSfP") > g(m, "MxSfP"):
        add("SURF_PUMP_ORDER", "warn", "MnSfP %d s (minimum surface pump) is more than MxSfP %d s (maximum)." % (g(m, "MnSfP"), g(m, "MxSfP")))

    # watchdog
    if "WD_EN" in cpu and g(m, "WD_EN") == 0:
        add("WD_OFF", "alarm", "WD_EN is 0: the watchdog is off, so a hung CPU is never reset.")
    elif "WDhour" in cpu and g(m, "WDhour") <= 0:
        add("WD_ZERO", "alarm", "WDhour is %d: the watchdog would reset the CPU straight away." % g(m, "WDhour"))

    # start
    if "dBarGo" in cpu and g(m, "dBarGo") <= 0:
        add("START_DECK", "warn", "dBarGo is %d: the mission can start on deck before deployment." % g(m, "dBarGo"))
    if "MaxHrs" in cpu and g(m, "MaxHrs") <= 0:
        add("MAXHRS_ZERO", "warn", "MaxHrs is %d: the mission starts by itself at once." % g(m, "MaxHrs"))
    elif "MaxHrs" in cpu and g(m, "MaxHrs") < 24:
        add("MAXHRS_SHORT", "warn", "MaxHrs is %d h (the standard is 4320): the mission starts by itself after %d h, maybe before deployment." % (g(m, "MaxHrs"), g(m, "MaxHrs")))
    if "dBarGo" in cpu and g(m, "dBarGo") > o["rated"]:
        add("START_DEEP", "warn", "dBarGo is %d dbar, deeper than the float may go: the mission would only start when MaxHrs runs out." % g(m, "dBarGo"))
    if g(m, "Ice_Mn") and g(m, "Ice_Tc") > 0:
        add("ICE_SIGN", "warn", "Ice checks are on and Ice_Tc is %d (+%.2f degC). It is degC x 100 and normally negative (-165): the float may think there is ice in open water and not surface."
            % (g(m, "Ice_Tc"), g(m, "Ice_Tc") / 100.0))
    if "DiveNo" in cpu and g(m, "DiveNo") != -1:
        add("DIVENO", "note", "DiveNo is %d; the customer standard before deployment is -1 (it may read back as 0)." % g(m, "DiveNo"))
    if "Phase" in cpu and g(m, "Phase") != 0:
        add("PHASE", "note", "Phase is %d. Its meaning isn't documented; the simulation starts with sub-cycle 0." % g(m, "Phase"))
    if g(m, "Ice_Mn") and g(m, "Ice_Ps") > g(m, "Ice_Pd"):
        add("ICE_RANGE", "warn", "Ice checks are on (Ice_Mn %d) but Ice_Ps %d is deeper than Ice_Pd %d."
            % (g(m, "Ice_Mn"), g(m, "Ice_Ps"), g(m, "Ice_Pd")))

    # sub-cycles
    for n in runs:
        ztar, zpro = g(m, "Ztar%d" % n), g(m, "Zpro%d" % n)
        if max(ztar, zpro) > o["rated"]:
            add("DEPTH_RATED", "alarm", "Sub-cycle %d goes to %d dbar (Ztar %d, Zpro %d), deeper than the %d dbar rating."
                % (n, max(ztar, zpro), ztar, zpro, o["rated"]))
        if ztar <= 0 and zpro <= 0:
            add("DIVE_NONE", "alarm", "Sub-cycle %d has Ztar %d and Zpro %d: there is no dive." % (n, ztar, zpro))
            continue
        if ztar <= 0:
            add("ZTAR_ZERO", "warn", "Ztar%d is %d: no park depth in sub-cycle %d." % (n, ztar, n))
        if zpro < ztar:
            add("ZPRO_LT_ZTAR", "warn", "Zpro%d %d is shallower than Ztar%d %d: the profile starts from park depth instead."
                % (n, zpro, n, ztar))
        p = dive_plan(m, n, o)
        if p["park_short"] and ztar > 0:
            add("FALL_SHORT", "warn", "Fall%d %d min isn't enough to sink to Ztar%d %d dbar at %.3g cm/s: the float parks near %d dbar."
                % (n, g(m, "Fall%d" % n), n, ztar, o["down"], p["park"]))
        if p["pro_short"]:
            add("PWAIT_SHORT", "warn", "Pwait%d %d min isn't enough to sink from park to Zpro%d %d dbar at %.3g cm/s: the profile starts near %d dbar."
                % (n, g(m, "Pwait%d" % n), n, zpro, o["down"], p["pro"]))
        if p["end"] > 0:
            add("RISE_SHORT", "alarm", "Rise%d %d min is too short to rise %d dbar at %.3g cm/s (needs %d min): the float starts its surface phase about %d dbar down and can't send data."
                % (n, g(m, "Rise%d" % n), p["pro"], o["up"], math.ceil(p["t_rise_need"]), p["end"]))
        elif g(m, "Rise%d" % n) < o["margin"] * p["t_rise_need"]:
            add("RISE_TIGHT", "warn", "Rise%d %d min leaves less than 25%% spare over the %d min it takes to rise %d dbar at %.3g cm/s."
                % (n, g(m, "Rise%d" % n), math.ceil(p["t_rise_need"]), p["pro"], o["up"]))
        if g(m, "SAMmn%d" % n) < 0 or g(m, "Nsam%d" % n) < 0:
            add("DRIFT_NEG", "warn", "SAMmn%d or Nsam%d is negative." % (n, n))
        elif g(m, "Nsam%d" % n) == 0:
            add("DRIFT_NONE", "note", "Nsam%d is 0: no drift samples and no time at park in sub-cycle %d." % (n, n))
        if p["total"] > o["long_days"] * 1440:
            add("CYCLE_LONG", "warn", "A sub-cycle %d dive takes %.1f days (drift %d x %d min): check SAMmn%d is in minutes."
                % (n, p["total"] / 1440.0, g(m, "Nsam%d" % n), g(m, "SAMmn%d" % n), n))

    # schedule
    sch = m["sched"]
    for s in range(6):
        sp = sch["sens"].get(s)
        if sp:
            rng = [(0, 1), (0, 100), (0, 100), (0, 15), (0, 15)]
            for i, (lo, hi) in enumerate(rng):
                if not (lo <= sp[i] <= hi):
                    add("SCHED_RANGE", "warn", "S%d (%s) %s = %d is outside %d to %d." % (s, SENSORS[s], SENS_FIELDS[i], sp[i], lo, hi))
        regs = sch["reg"].get(s)
        if not regs:
            continue
        act = []
        for k, r in enumerate(regs):
            for i, nm in enumerate(["zmin", "zmax", "dz"]):
                if not (-1 <= r[i] <= 2100):
                    add("SCHED_RANGE", "warn", "S%d (%s) region %d %s = %d is outside -1 to 2100." % (s, SENSORS[s], k, nm, r[i]))
            if r[0] < 0 and r[1] < 0:
                continue
            if r[0] < 0 or r[1] <= r[0] or r[2] <= 0:
                if s > 0:
                    add("SCHED_ORDER", "warn", "S%d (%s) region %d (zmin %d, zmax %d, dz %d) takes no samples: needs 0 <= zmin < zmax and dz > 0."
                        % (s, SENSORS[s], k, r[0], r[1], r[2]))
                continue
            act.append((r[0], r[1], k))
        act.sort()
        for a, b in zip(act, act[1:]):
            if b[0] < a[1]:
                add("SCHED_OVERLAP", "warn", "S%d (%s) regions %d (%d-%d) and %d (%d-%d) overlap."
                    % (s, SENSORS[s], a[2], a[0], a[1], b[2], b[0], b[1]))
        if s > 0 and sp and sp[0] == 1 and act and runs:
            deep = max(dive_plan(m, n, o)["pro"] for n in runs)
            top = max(a[1] for a in act)
            if top < deep:
                add("SCHED_SHORT", "note", "S%d (%s) regions stop at %d dbar but profiles start as deep as %d dbar: no %s samples below %d."
                    % (s, SENSORS[s], top, deep, SENSORS[s], top))
    if sch["sens"]:
        for n in runs:
            for smp in sampling(m, n, o)[1:]:
                if smp["profile"] > o["dense"]:
                    add("SCHED_DENSE", "warn", "Sub-cycle %d: %s takes %d samples per profile; check the dz values (more than %d uses a lot of power and data)."
                        % (n, smp["name"], smp["profile"], o["dense"]))
    if sch["sens"] and not any(sch["sens"].get(s, [0])[0] == 1 for s in range(1, 6)):
        add("SCHED_NONE", "warn", "No BGC sensor is enabled (EnSen 0 for S1-S5): only the CTD samples.")
    if sch["sens"]:
        for n in runs:
            for smp in sampling(m, n, o)[1:]:
                if smp["drift"] > o["drift_store"]:
                    add("DRIFT_STORE", "note", "Sub-cycle %d: %s takes %d drift samples; the manual says only about %d drift scans fit in the drift store."
                        % (n, smp["name"], smp["drift"], o["drift_store"]))
    return f


# ---------------------------------------------------------------------------
# Simulation timeline
# ---------------------------------------------------------------------------
def simulate(m, days, opt=None):
    o = dict(ASSUMPTIONS)
    o.update(opt or {})
    t, horizon, dives = 0.0, days * 1440.0, []
    num = 0
    for n, k in chain(m):
        for _ in range(k):
            if t >= horizon:
                return dives
            p = dive_plan(m, n, o)
            if p["total"] <= 0:
                return dives
            num += 1
            dives.append({"dive": num, "sub": n, "start": t, "plan": p})
            t += p["total"]
    return dives


def dive_sequence(m, limit):
    """Sub-cycle of each dive in order: 0 for Cyc0 dives, 1 for Cyc1, 2 for Cyc2, repeat."""
    cyc = [g(m, "Cyc0"), g(m, "Cyc1"), g(m, "Cyc2")]
    if all(c <= 0 for c in cyc):
        return
    k, n = 0, 0
    while k < limit:
        for _ in range(max(cyc[n], 0)):
            if k >= limit:
                return
            yield n
            k += 1
        n = (n + 1) % 3


def dive_energy(m, n, o, e):
    """Joules used by one dive of sub-cycle n, by part."""
    p = dive_plan(m, n, o)
    rise_s = p["t_rise"] * 60.0
    nsam = max(g(m, "Nsam%d" % n), 0)
    pump_s = (max(g(m, "Tlast%d" % n), 0) + max(g(m, "PmpBtm"), 0) + max(g(m, "MnSfP"), 0)
              + max(g(m, "Nseek"), 0) * max(g(m, "mxSeek"), 0))
    out = dict.fromkeys(EN_PARTS, 0.0)
    out["Pump"] = e["pump_w"] * pump_s
    out["CTD"] = (e["ctd_w"] * rise_s if g(m, "PROup", 1) else 0.0) + e["ctd_drift_j"] * nsam
    out["Science board"] = e["sci_w"] * rise_s
    for smp in sampling(m, n, o)[1:]:
        cnt = smp["profile"] + smp["drift"] + smp.get("air", 0)
        out[SENSORS[smp["s"]]] = e[SENS_J[smp["s"]]] * cnt
    out["GPS"] = e["gps_w"] * p["t_gps"] * 60.0
    out["Iridium"] = e["iri_w"] * p["t_tx"] * 60.0
    out["Sleep"] = e["sleep_w"] * p["total"] * 60.0
    return out


def energy(m, opt=None, eopt=None, max_dives=100000):
    """Energy budget: how many dives and days the battery lasts, and what uses it."""
    o = dict(ASSUMPTIONS)
    o.update(opt or {})
    e = {k: ENERGY[k]["default"] for k in ENERGY_ORDER}
    e.update(eopt or {})
    usable = max(e["cells"], 0) * max(e["cell_ah"], 0) * max(e["cell_v"], 0) * 3600.0 * max(min(e["usable"], 100), 0) / 100.0
    per = {n: dive_energy(m, n, o, e) for n in range(3)}
    tot = {n: sum(per[n].values()) for n in range(3)}
    mins = {n: dive_plan(m, n, o)["total"] for n in range(3)}
    nd = g(m, "Ndives")
    res = {"usable_j": usable, "per_dive": per, "per_dive_total": tot, "dive_minutes": mins,
           "battery_dives": 0, "battery_days": 0.0, "mission_dives": 0, "mission_days": 0.0,
           "mission_used_j": 0.0, "used_by": dict.fromkeys(EN_PARTS, 0.0), "limited_by": "none"}
    used, t, k = 0.0, 0.0, 0
    for n in dive_sequence(m, max_dives):
        if tot[n] <= 0 or used + tot[n] > usable:
            break
        used += tot[n]
        t += mins[n]
        k += 1
        if k <= nd:
            res["mission_dives"], res["mission_days"], res["mission_used_j"] = k, t / 1440.0, used
            for part in EN_PARTS:
                res["used_by"][part] += per[n][part]
    res["battery_dives"], res["battery_days"] = k, t / 1440.0
    if k == 0:
        res["limited_by"] = "none"
    elif k >= max_dives:
        res["limited_by"] = "Ndives" if nd <= max_dives else "none"
    else:
        res["limited_by"] = "Ndives" if nd < k else "battery"
    if res["limited_by"] == "Ndives":
        res["mission_dives"] = min(nd, k)
    return res


def series(dive):
    """(t, pressure, phase) points for one dive."""
    p, t = dive["plan"], dive["start"]
    pts = [(t, 0, "descent")]
    t += p["t_fall"]
    pts.append((t, p["park"], "seek"))
    t += p["t_seek"]
    pts.append((t, p["park"], "drift"))
    t += p["t_drift"]
    pts.append((t, p["park"], "fall"))
    t += p["t_pwait"]
    pts.append((t, p["pro"], "ascent"))
    t += p["t_rise"]
    pts.append((t, p["end"], "surface"))
    t += p["t_surf"]
    pts.append((t, p["end"], "end"))
    return pts


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------
def fmt_min(x):
    x = int(round(x))
    if x < 60:
        return "%d min" % x
    h, mi = divmod(x, 60)
    if h < 48:
        return "%d h %02d" % (h, mi)
    return "%.1f d" % (x / 1440.0)


def report(m, days, opt, show_params, eopt=None):
    o = dict(ASSUMPTIONS)
    o.update(opt or {})
    out = []
    w = out.append
    fs = check(m, o)
    al = [x for x in fs if x["level"] == "alarm"]
    wa = [x for x in fs if x["level"] == "warn"]
    no = [x for x in fs if x["level"] == "note"]
    w("S2-BGC mission check")
    w("=" * 60)
    if al:
        w("!!! %d ALARM%s - settings that could lose the float or its data !!!" % (len(al), "" if len(al) == 1 else "S"))
        for x in al:
            w("  [ALARM %s] %s" % (x["id"], x["msg"]))
    else:
        w("No alarms.")
    for x in wa:
        w("  [warn %s] %s" % (x["id"], x["msg"]))
    for x in no:
        w("  [note %s] %s" % (x["id"], x["msg"]))
    w("")
    w("Assumptions: rated depth %d dbar, descent %.3g cm/s, ascent %.3g cm/s, GPS %.3g min, Iridium %.3g min."
      % (o["rated"], o["down"], o["up"], o["gps"], o["tx"]))
    ch = chain(m)
    if ch:
        w("Sub-cycle order: " + " -> ".join("%d x%d" % (n, k) for n, k in ch) + "  (Ndives %d)" % g(m, "Ndives"))
    for n in running(m):
        p = dive_plan(m, n, o)
        w("")
        w("Sub-cycle %d: park %d dbar, profile from %d dbar, cycle %s" % (n, p["park"], p["pro"], fmt_min(p["total"])))
        w("  descent %s, seek %s, drift %s (%d x %d min), fall %s, rise %s (limit %d min), surface %s"
          % (fmt_min(p["t_fall"]), fmt_min(p["t_seek"]), fmt_min(p["t_drift"]), g(m, "Nsam%d" % n), g(m, "SAMmn%d" % n),
             fmt_min(p["t_pwait"]), fmt_min(p["t_rise"]), g(m, "Rise%d" % n), fmt_min(p["t_surf"])))
        for smp in sampling(m, n, o):
            if smp["s"] == 0:
                w("  %-5s profile %4d bins, drift %3d%s" % ("CTD", smp["profile"], smp["drift"],
                  (", raw scans above %d dbar (up to %d)" % (g(m, "UBZmax"), g(m, "UBn"))) if g(m, "UNBINd") else ""))
            else:
                if not smp["on"] and not smp["regions"]:
                    continue
                regs = ", ".join("%d-%d/%d" % (r["zmin"], r["zmax"], r["dz"]) for r in smp["regions"])
                w("  %-5s %s profile %4d, drift %3d%s  [%s]" % (smp["name"], "on " if smp["on"] else "OFF", smp["profile"],
                                                             smp["drift"], (", in-air %d" % smp["air"]) if smp.get("air") else "", regs))
    en = energy(m, o, eopt) if eopt is not None else None
    if en and running(m):
        w("")
        w("ENERGY BUDGET (BETA) - NOT MEASURED ON AN S2-BGC")
        w("  Only the battery size is real. CTD, DOXY, pH, ECO, NO3, GPS, Iridium and sleep use")
        w("  APEX lab figures (Riser et al. 2018); pump, science board, CTD drift, OCR and the")
        w("  usable fraction are placeholders. This lifetime is NOT a real S2-BGC estimate.")
        w("  usable battery %.2f MJ" % (en["usable_j"] / 1e6))
        for n in running(m):
            pd = en["per_dive"][n]
            top = sorted(pd.items(), key=lambda x: -x[1])[:3]
            w("  sub-cycle %d dive: %.1f kJ (%s)" % (n, en["per_dive_total"][n] / 1000.0,
              ", ".join("%s %.1f" % (k, v / 1000.0) for k, v in top)))
        w("  battery lasts about %d dives, %.1f years (APEX and placeholder values)" % (en["battery_dives"], en["battery_days"] / 365.25))
        if en["limited_by"] == "Ndives":
            w("  the mission ends first, at Ndives %d (%.1f years), with %.0f %% of the battery left"
              % (g(m, "Ndives"), en["mission_days"] / 365.25, 100 * (1 - en["mission_used_j"] / en["usable_j"]) if en["usable_j"] else 0))
    dv = simulate(m, days, o)
    w("")
    w("Timeline, first %d days (%d dives):" % (days, len(dv)))
    for d in dv[:40]:
        p = d["plan"]
        w("  dive %3d  sub %d  day %6.2f  park %4d  profile %4d  surface %s%s"
          % (d["dive"], d["sub"], d["start"] / 1440.0, p["park"], p["pro"], fmt_min(p["total"]),
             "  ENDS %d dbar DOWN" % p["end"] if p["end"] > 0 else ""))
    if len(dv) > 40:
        w("  ... %d more" % (len(dv) - 40))
    if show_params:
        w("")
        w("Mission parameters (EEPROM)")
        last = None
        for n in CPU_ORDER:
            c = CPU[n]
            if c["cmd"] != last:
                last = c["cmd"]
                w("  -- command %s --" % c["cmd"])
            v = m["cpu"].get(n)
            std = "" if c["std"] is None else "std %d" % c["std"]
            w("  %-7s %8s %-9s %-9s %s" % (n, "-" if v is None else v, c["unit"], std, c["mean"]))
        if m["sci"]:
            w("")
            w("Science EEPROM")
            for n in SCI_ORDER:
                v = m["sci"].get(n)
                if v is None:
                    continue
                w("  %-10s %6d  (%d..%d) %s" % (n, v, SCI[n]["min"], SCI[n]["max"], SCI[n]["mean"]))
    return "\n".join(out)


def commands(m0, m1):
    """Iridium command lines that turn mission m0 into m1."""
    out = []
    for gname, names in GROUPS.items():
        if any(m0["cpu"].get(n) != m1["cpu"].get(n) for n in names):
            out.append("%s %s" % (gname, " ".join(str(m1["cpu"].get(n, 0)) for n in names)))
    for n in SCI_ORDER:
        if n in m1["sci"] and m0["sci"].get(n) != m1["sci"][n]:
            out.append("4S 2E %s %d" % (n, m1["sci"][n]))
    star = [n for n in CPU_ORDER if CPU[n]["cmd"] == "*" and m0["cpu"].get(n) != m1["cpu"].get(n)]
    if star:
        out.append("; set at the console (no Iridium command): " + ", ".join("%s %s" % (n, m1["cpu"].get(n)) for n in star))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="S2-BGC mission simulator and checker")
    ap.add_argument("file", nargs="?", help="console log or mission listing")
    ap.add_argument("--example", action="store_true", help="use the built-in example mission")
    ap.add_argument("--write-example", metavar="FILE", help="write the example mission to FILE and stop")
    ap.add_argument("--days", type=float, default=60)
    ap.add_argument("--set", action="append", metavar="NAME=VALUE", help="override a parameter (repeatable)")
    ap.add_argument("--rated", type=float, default=ASSUMPTIONS["rated"], help="rated depth, dbar (2000)")
    ap.add_argument("--down", type=float, default=ASSUMPTIONS["down"], help="descent speed, cm/s")
    ap.add_argument("--up", type=float, default=ASSUMPTIONS["up"], help="ascent speed, cm/s")
    ap.add_argument("--gps", type=float, default=ASSUMPTIONS["gps"], help="GPS fix, minutes")
    ap.add_argument("--tx", type=float, default=ASSUMPTIONS["tx"], help="Iridium, minutes")
    ap.add_argument("--params", action="store_true", help="list every parameter with its meaning")
    ap.add_argument("--json", action="store_true", help="print the findings as JSON")
    ap.add_argument("--energy-budget", action="store_true",
                    help="BETA: also print an energy budget. Its energy costs come from APEX floats or are placeholders, not S2-BGC measurements")
    ap.add_argument("--energy", action="append", metavar="KEY=VALUE",
                    help="BETA energy budget input (implies --energy-budget), e.g. no3_j=12 (keys: %s)" % ", ".join(ENERGY_ORDER))
    a = ap.parse_args(argv)
    if a.write_example:
        with open(a.write_example, "w", encoding="utf-8") as fh:
            fh.write(EXAMPLE)
        print("wrote", a.write_example)
        return 0
    if a.example:
        text = EXAMPLE
    elif a.file:
        with open(a.file, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    else:
        ap.error("give a FILE or --example")
    m = apply_sets(parse(text), a.set)
    opt = {"rated": a.rated, "down": a.down, "up": a.up, "gps": a.gps, "tx": a.tx}
    eopt = {} if (a.energy_budget or a.energy) else None
    for kv in a.energy or []:
        k, _, v = kv.partition("=")
        if k not in ENERGY:
            ap.error("unknown energy key %r" % k)
        eopt[k] = float(v)
    if a.json:
        print(json.dumps({"findings": check(m, opt),
                          "chain": chain(m)}, indent=1))
    else:
        print(report(m, a.days, opt, a.params, eopt))
    return 1 if any(x["level"] == "alarm" for x in check(m, opt)) else 0


if __name__ == "__main__":
    sys.exit(main())
