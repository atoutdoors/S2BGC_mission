#!/usr/bin/env python3
"""Pressure test for the S2-BGC mission checker.

Builds dozens of S2-BGC missions with settings that could lose the float (or
its data), runs every one through BOTH checkers - s2bgc_mission_sim.py and the
JavaScript in s2bgc_mission_sim.html - and writes a report of what was tried
and what each checker caught.

  python s2bgc_pressure_test.py            # Python side + serve the page side
  python s2bgc_pressure_test.py --python-only

The page side: the script serves this folder on http://127.0.0.1:PORT and
waits. Open http://127.0.0.1:PORT/__run in any browser; that page loads
s2bgc_mission_sim.html in a frame, runs every case through its checker and
posts the results back. The report is written when they arrive.

With --logs GLOB it also runs the latest log of each float folder matching GLOB
(folders .../<float>/checkout/*.log) through both checkers; only finding IDs are
reported, but the report names the log files, so don't commit a report made
with --logs.

Outputs: ../failed_mission_Test.pdf (printed with headless Edge from
python/failed_mission_Test.html) and s2bgc_pressure_test_results.json; the
HTML and JSON are gitignored.
"""
import argparse
import glob
import html
import importlib.util
import json
import os
import re
import subprocess
import threading
import time
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler

HERE = os.path.dirname(os.path.abspath(__file__))   # python/
ROOT = os.path.dirname(HERE)                         # repo top: the page and the report
REPORT_HTML = os.path.join(HERE, "failed_mission_Test.html")   # gitignored; printed to the PDF
REPORT_PDF = os.path.join(ROOT, "failed_mission_Test.pdf")
_spec = importlib.util.spec_from_file_location("s2bgc_sim", os.path.join(HERE, "s2bgc_mission_sim.py"))
sim = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sim)

BASE = sim.EXAMPLE


def with_lines(*lines):
    """Example mission with extra lines appended (later lines win)."""
    return BASE + "\n".join(lines) + "\n"


def without(pred):
    return "\n".join(l for l in BASE.split("\n") if not pred(l)) + "\n"


def sci(name, v):
    return "4S 2E %s %d" % (name, v)


def ascii_dump():
    """The example's CPU values as an EEP> a style dump (NAME= val| cells)."""
    m = sim.parse(BASE)
    cells = ["%6s=%5d|" % (n, m["cpu"][n]) for n in sim.CPU_ORDER if n in m["cpu"]]
    rows = ["".join(cells[i:i + 6]) for i in range(0, len(cells), 6)]
    rest = [l for l in BASE.split("\n") if l.startswith(("S", "|", "schedule"))]
    return "%d parameters in mission\n" % len(cells) + "\n".join(rows) + "\n" + "\n".join(rest) + "\n"


def wrapped_sci(emu):
    """Science dump wrapped across lines the way the console prints it."""
    keep = [l for l in BASE.split("\n") if not l.startswith("|")]
    return "\n".join(keep) + (
        "\n| aSerNo      =  4099 | aProfNum    =    -1 | aEmuStat    = %5d | aDebPrint   \n"
        "=     0 |\n| sDOairTm_s  =    15 | sDOairN     =    30 | sSendPr     =   255 | phDec       \n"
        "=     1 |\n| sJumpChk    =     1 |\n" % emu)


# (name, what was tried, text, expect [(id, level)], absent [ids], no_alarm)
CASES = [
    ("baseline", "Customer standard example as loaded", BASE, [], [], True),
    ("ascii_dump", "Same mission as an EEP> a ASCII dump (NAME= val| cells)", ascii_dump(), [], [], True),
    ("emu_template", "aEmuStat 192 (the value in the parameter-sheet template)", with_lines(sci("aEmuStat", 192)), [("EMU_ON", "alarm")], [], False),
    ("emu_neg", "aEmuStat -1", with_lines(sci("aEmuStat", -1)), [("EMU_ON", "alarm")], [], False),
    ("emu_wrapped", "aEmuStat 1 inside a console-wrapped PRM> d dump", wrapped_sci(1), [("EMU_ON", "alarm")], [], False),
    ("emu_wrapped_ok", "Console-wrapped PRM> d dump with aEmuStat 0", wrapped_sci(0), [], ["EMU_ON"], True),
    ("debug", "aDebPrint 432 (template value)", with_lines(sci("aDebPrint", 432)), [("DEBUG_ON", "warn")], [], True),
    ("rated_zpro", "Zpro2 2100 dbar", with_lines("Zpro2 2100"), [("DEPTH_RATED", "alarm")], [], False),
    ("rated_ztar", "Ztar2 2050, Zpro2 2050", with_lines("Ztar2 2050", "Zpro2 2050", "Fall2 400", "Rise2 600"), [("DEPTH_RATED", "alarm")], [], False),
    ("rated_sub0", "Zpro0 2500 in the first sub-cycle", with_lines("Zpro0 2500", "Rise0 600", "Pwait0 400"), [("DEPTH_RATED", "alarm")], [], False),
    ("rated_cmd", "Iridium command Z2 999 1000 2100 475", with_lines("Z2 999 1000 2100 475"), [("DEPTH_RATED", "alarm")], [], False),
    ("rated_edge", "Zpro2 exactly 2000 dbar (allowed)", with_lines("Zpro2 2000", "Rise2 500", "Pwait2 200"), [], ["DEPTH_RATED"], True),
    ("rated_unused", "Zpro2 3000 but sub-cycle 2 never runs (Cyc0 999)", with_lines("Cyc0 999", "Zpro2 3000"), [("SUBCYC_UNUSED", "note")], ["DEPTH_RATED"], True),
    ("rise_short", "Rise2 100 min for a 1500 dbar profile", with_lines("Rise2 100"), [("RISE_SHORT", "alarm")], [], False),
    ("rise_zero", "Rise0 0", with_lines("Rise0 0"), [("RISE_SHORT", "alarm")], [], False),
    ("rise_short1", "Rise1 150 min for a 1200 dbar profile", with_lines("Rise1 150"), [("RISE_SHORT", "alarm")], [], False),
    ("rise_tight", "Rise2 260 min (needs 250)", with_lines("Rise2 260"), [("RISE_TIGHT", "warn")], ["RISE_SHORT"], True),
    ("rise_exact", "Rise2 250 min, exactly what it needs", with_lines("Rise2 250"), [("RISE_TIGHT", "warn")], ["RISE_SHORT"], True),
    ("iri_zero", "IRIsec 0", with_lines("IRIsec 0"), [("IRI_ZERO", "alarm")], [], False),
    ("iri_cmd", "Command S 600 0 300 (IRIsec 0)", with_lines("S 600 0 300"), [("IRI_ZERO", "alarm")], [], False),
    ("gps_zero", "GPSsec 0", with_lines("GPSsec 0"), [("GPS_ZERO", "warn")], [], True),
    ("rud_6", "RUDopt 6", with_lines("RUDopt 6"), [("RUDOPT_BAD", "alarm")], [], False),
    ("rud_99", "RUDopt 99", with_lines("RUDopt 99"), [("RUDOPT_BAD", "alarm")], [], False),
    ("rud_neg", "RUDopt -1", with_lines("RUDopt -1"), [("RUDOPT_BAD", "alarm")], [], False),
    ("rud_16", "RUDopt 16 (0x10, SBD only: allowed)", with_lines("RUDopt 16"), [], ["RUDOPT_BAD"], True),
    ("ndives0", "Ndives 0", with_lines("Ndives 0"), [("NO_DIVES", "alarm")], [], False),
    ("cyc_all0", "Cyc0, Cyc1, Cyc2 all 0", with_lines("Z0 0 500 600 732", "Z1 0 1000 1200 475", "Z2 0 1000 1500 475"), [("NO_DIVES", "alarm")], [], False),
    ("cyc0_zero", "Cyc0 0: starts with sub-cycle 1 (allowed)", with_lines("Cyc0 0"), [], ["NO_DIVES"], True),
    ("ndives1", "Ndives 1: only sub-cycle 0 runs", with_lines("Ndives 1"), [("SUBCYC_UNUSED", "note")], [], True),
    ("mxhip0", "MxHiP 0", with_lines("MxHiP 0"), [("PUMP_NONE", "alarm")], [], False),
    ("pmp_both0", "PmpBtm 0 and Pmpslo 0", with_lines("PmpBtm 0", "Pmpslo 0"), [("PUMP_NONE", "alarm")], [], False),
    ("pmpbtm0", "PmpBtm 0 (Pmpslo still 16)", with_lines("PmpBtm 0"), [("PMPBTM_ZERO", "warn")], ["PUMP_NONE"], True),
    ("pmp_gt", "PmpBtm 700 s with MxHiP 600 s", with_lines("PmpBtm 700"), [("PMP_GT_MAX", "warn")], [], True),
    ("h_cmd_short", "Command H with 6 of its 7 values", with_lines("H 600 135 16 14 100 220"), [("CMD_ARGS", "warn")], [], True),
    ("surf0", "MnSfP 0 and MxSfP 0", with_lines("MnSfP 0", "MxSfP 0"), [("SURF_PUMP_NONE", "alarm")], [], False),
    ("surf_order", "MnSfP 400 with MxSfP 300", with_lines("MnSfP 400"), [("SURF_PUMP_ORDER", "warn")], [], True),
    ("wd_off", "WD_EN 0", with_lines("WD_EN 0"), [("WD_OFF", "alarm")], [], False),
    ("wd_zero", "WDhour 0", with_lines("WDhour 0"), [("WD_ZERO", "alarm")], [], False),
    ("wd_cmd", "Command W 0 24", with_lines("W 0 24"), [("WD_OFF", "alarm")], [], False),
    ("deck", "dBarGo 0", with_lines("dBarGo 0"), [("START_DECK", "warn")], [], True),
    ("maxhrs0", "MaxHrs 0", with_lines("MaxHrs 0"), [("MAXHRS_ZERO", "warn")], [], True),
    ("dive_none", "Ztar1 0 and Zpro1 0", with_lines("Ztar1 0", "Zpro1 0"), [("DIVE_NONE", "alarm")], [], False),
    ("ztar0", "Ztar2 0", with_lines("Ztar2 0"), [("ZTAR_ZERO", "warn")], [], True),
    ("zpro_lt", "Zpro2 800 shallower than Ztar2 1000", with_lines("Zpro2 800"), [("ZPRO_LT_ZTAR", "warn")], [], True),
    ("fall_short", "Fall2 60 min to reach 1000 dbar", with_lines("Fall2 60"), [("FALL_SHORT", "warn")], [], True),
    ("pwait_short", "Pwait2 10 min from 1000 to 1500 dbar", with_lines("Pwait2 10"), [("PWAIT_SHORT", "warn")], [], True),
    ("pwait0", "Pwait2 0 with Zpro2 deeper than Ztar2", with_lines("Pwait2 0"), [("PWAIT_SHORT", "warn")], [], True),
    ("nsam_neg", "Nsam1 -5", with_lines("Nsam1 -5"), [("DRIFT_NEG", "warn")], [], True),
    ("doair_tm", "sDOairTm_s 2 s (minimum 5)", with_lines(sci("sDOairTm_s", 2)), [("SCI_RANGE", "warn")], [], True),
    ("doair_n", "sDOairN 200 (maximum 100)", with_lines(sci("sDOairN", 200)), [("SCI_RANGE", "warn"), ("DOAIR_CAP", "note")], [], True),
    ("doair_cap", "sDOairN 100 x 15 s = 25 min in-air", with_lines(sci("sDOairN", 100)), [("DOAIR_CAP", "note")], [], True),
    ("doair_inf", "sDOairN -1 (no auto stop)", with_lines(sci("sDOairN", -1)), [("DOAIR_CAP", "note")], [], True),
    ("phdec0", "phDec 0 (minimum 1)", with_lines(sci("phDec", 0)), [("SCI_RANGE", "warn")], [], True),
    ("jump3", "sJumpChk 3 (documented 0-1)", with_lines(sci("sJumpChk", 3)), [("SCI_RANGE", "warn")], [], True),
    ("sci_unknown", "Science command for an unknown name", with_lines(sci("aEmuStatt", 0)), [("PARSE", "warn")], [], True),
    ("endrift", "S1 EnDrift 150 %", with_lines("S1:    1  150    1    0    6"), [("SCHED_RANGE", "warn")], [], True),
    ("datat", "S2 DataT 16", with_lines("S2:    1  100    1   16   10"), [("SCHED_RANGE", "warn")], [], True),
    ("zmax2500", "S5 region 4 zmax 2500", with_lines("S5 4:  600 2500   50    0"), [("SCHED_RANGE", "warn")], [], True),
    ("reg_order", "S3 region 1 zmin 500 > zmax 200", with_lines("S3 1:  500  200    4    0"), [("SCHED_ORDER", "warn")], [], True),
    ("reg_dz0", "S1 region 0 dz 0", with_lines("S1 0:    0  500    0    0"), [("SCHED_ORDER", "warn")], [], True),
    ("reg_overlap", "S2 regions 0 (0-500) and 1 (400-1000)", with_lines("S2 1:  400 1000    4    0"), [("SCHED_OVERLAP", "warn")], [], True),
    ("sched_off", "EnSen 0 for every BGC sensor", with_lines(*["S%d:    0  100    1    0    6" % s for s in range(1, 6)]), [("SCHED_NONE", "warn")], [], True),
    ("drift_store", "Nsam2 30 drift samples with BGC drift on", with_lines("Nsam2 30"), [("DRIFT_STORE", "note")], [], True),
    ("cmd_z2_3", "Command Z2 with 3 values (needs 4)", with_lines("Z2 99 500 1000"), [("CMD_ARGS", "warn")], [], True),
    ("cmd_t0_2", "Command T0 with 2 values (needs 3)", with_lines("T0 150 140"), [("CMD_ARGS", "warn")], [], True),
    ("cmd_n_2", "Command N with 2 values (needs 1)", with_lines("N 1 2"), [("CMD_ARGS", "warn")], [], True),
    ("cmd_bad_ignored", "Bad command Z2 3000 (1 value) is ignored, not applied", with_lines("Z2 3000"), [("CMD_ARGS", "warn")], ["DEPTH_RATED"], True),
    ("missing_rise2", "Rise2 missing from the file", without(lambda l: l.startswith("Rise2")), [("MISSING", "warn"), ("RISE_SHORT", "alarm")], [], False),
    ("no_sci", "No science EEPROM dump", without(lambda l: l.startswith("|")), [("NO_SCI", "note")], [], True),
    ("no_sched", "No sensor schedule dump", without(lambda l: l.startswith(("S", "schedule"))), [("NO_SCHED", "note")], [], True),
    ("empty", "A file with no mission in it", "Reset type = 6\nStarting..\nBAS>\n", [("NO_MISSION", "alarm")], [], False),
    ("ice_unsigned", "Ice_Tc stored as 65371 (= -165), DiveNo 65535 (= -1)", with_lines("Ice_Tc 65371", "DiveNo 65535"), [], ["DIVENO"], True),
    ("diveno", "DiveNo 5", with_lines("DiveNo 5"), [("DIVENO", "note")], [], True),
    ("ice_range", "Ice checks on with Ice_Ps 50 deeper than Ice_Pd 40", with_lines("Ice_Mn 4095", "Ice_Ps 50"), [("ICE_RANGE", "warn")], [], True),
    ("combo", "Emulator on, watchdog off, Rise2 100 and Zpro2 2200 together",
     with_lines(sci("aEmuStat", 1), "WD_EN 0", "Rise2 100", "Zpro2 2200"),
     [("EMU_ON", "alarm"), ("WD_OFF", "alarm"), ("RISE_SHORT", "alarm"), ("DEPTH_RATED", "alarm")], [], False),
]


# Mistakes someone new to the S2-BGC mission is likely to make.
NOVICE = [
    ("nv_rise_hours", "Rise2 5, typed in hours instead of minutes", with_lines("Rise2 5"), [("RISE_SHORT", "alarm")], [], False),
    ("nv_fall_hours", "Fall2 5, typed in hours instead of minutes", with_lines("Fall2 5"), [("FALL_SHORT", "warn")], [], True),
    ("nv_pwait_hours", "Pwait2 2, typed in hours instead of minutes", with_lines("Pwait2 2"), [("PWAIT_SHORT", "warn")], [], True),
    ("nv_iri_minutes", "IRIsec 10, typed in minutes instead of seconds", with_lines("IRIsec 10"), [("IRI_SHORT", "warn")], [], True),
    ("nv_gps_minutes", "GPSsec 10, typed in minutes instead of seconds", with_lines("GPSsec 10"), [("GPS_SHORT", "warn")], [], True),
    ("nv_pmpbtm_minutes", "PmpBtm 2, typed in minutes instead of seconds", with_lines("PmpBtm 2"), [("PMPBTM_LOW", "warn")], [], True),
    ("nv_mnsfp_minutes", "MnSfP 4, typed in minutes instead of seconds", with_lines("MnSfP 4"), [("SURF_PUMP_LOW", "warn")], [], True),
    ("nv_sammn_seconds", "SAMmn2 3600, typed in seconds instead of minutes, Nsam2 30", with_lines("SAMmn2 3600", "Nsam2 30"), [("CYCLE_LONG", "warn")], [], True),
    ("nv_nsam_huge", "Nsam2 1000 drift samples (41 days at park)", with_lines("Nsam2 1000"), [("CYCLE_LONG", "warn"), ("DRIFT_STORE", "note")], [], True),
    ("nv_maxhrs_days", "MaxHrs 2, thinking it is days", with_lines("MaxHrs 2"), [("MAXHRS_SHORT", "warn")], [], True),
    ("nv_zpro_extra0", "Zpro2 15000, an extra zero", with_lines("Zpro2 15000"), [("DEPTH_RATED", "alarm")], [], False),
    ("nv_zpro_feet", "Zpro2 6560, typed in feet", with_lines("Zpro2 6560"), [("DEPTH_RATED", "alarm")], [], False),
    ("nv_zpro_neg", "Zpro2 -1500, depth typed as negative", with_lines("Zpro2 -1500"), [("NEG_VALUE", "warn"), ("ZPRO_LT_ZTAR", "warn")], [], True),
    ("nv_tlast_neg", "Tlast2 -5", with_lines("Tlast2 -5"), [("NEG_VALUE", "warn")], [], True),
    ("nv_cyc_neg", "Cyc2 -1, thinking it means forever", with_lines("Cyc2 -1"), [("NEG_VALUE", "warn"), ("SUBCYC_UNUSED", "note")], [], True),
    ("nv_ndives_neg", "Ndives -1, thinking it means no limit", with_lines("Ndives -1"), [("NO_DIVES", "alarm")], [], False),
    ("nv_cyc_zero", "Cyc2 0, thinking it means forever", with_lines("Cyc2 0"), [("SUBCYC_UNUSED", "note")], [], True),
    ("nv_ndives_small", "Ndives 3", with_lines("Ndives 3"), [("NDIVES_LOW", "warn")], [], True),
    ("nv_deeper_only", "Zpro2 2000 changed without touching Pwait2 or Rise2", with_lines("Zpro2 2000"), [("PWAIT_SHORT", "warn")], [], True),
    ("nv_deeper_pwait", "Zpro2 2000 and Pwait2 200, Rise2 left at 320", with_lines("Zpro2 2000", "Pwait2 200"), [("RISE_SHORT", "alarm")], [], False),
    ("nv_park_deeper", "Ztar2 and Zpro2 2000, Fall2 and Rise2 left alone", with_lines("Ztar2 2000", "Zpro2 2000"), [("FALL_SHORT", "warn"), ("RISE_SHORT", "alarm")], [], False),
    ("nv_zpro0_2000", "Zpro0 2000 in the first sub-cycle, nothing else changed", with_lines("Zpro0 2000"), [("PWAIT_SHORT", "warn")], [], True),
    ("nv_swap_tar_pro", "Z2 999 1500 1000 475: Ztar and Zpro swapped", with_lines("Z2 999 1500 1000 475"), [("ZPRO_LT_ZTAR", "warn")], [], True),
    ("nv_z2_order", "Z2 1000 1500 999 475: values in the wrong order", with_lines("Z2 1000 1500 999 475"), [("ZPRO_LT_ZTAR", "warn")], [], True),
    ("nv_t2_order", "T2 320 300 100: Fall and Rise swapped", with_lines("T2 320 300 100"), [("RISE_TIGHT", "warn")], [], True),
    ("nv_cmd_lower", "z2 999 1000 2500 475: command in lower case", with_lines("z2 999 1000 2500 475"), [("CMD_CASE", "warn")], ["DEPTH_RATED"], True),
    ("nv_name_lower", "zpro2 2500: name in lower case", with_lines("zpro2 2500"), [("UNKNOWN_NAME", "warn")], ["DEPTH_RATED"], True),
    ("nv_name_nodigit", "Zpro 2500: sub-cycle digit left off", with_lines("Zpro 2500"), [("UNKNOWN_NAME", "warn")], [], True),
    ("nv_name_sub3", "Ztar3 500: there is no sub-cycle 3", with_lines("Ztar3 500"), [("UNKNOWN_NAME", "warn")], [], True),
    ("nv_equals", "Zpro2 = 2500, written with an equals sign (read correctly)", with_lines("Zpro2 = 2500"), [("DEPTH_RATED", "alarm")], [], False),
    ("nv_tabs_crlf", "Zpro2<tab>2500 with Windows line endings (read correctly)", BASE.replace("\n", "\r\n") + "Zpro2\t2500\r\n", [("DEPTH_RATED", "alarm")], [], False),
    ("nv_hex", "RUDopt 0x10, typed as hex", with_lines("RUDopt 0x10"), [("PARSE_BADNUM", "warn")], [], True),
    ("nv_decimal", "Zpro2 1500.5, a decimal", with_lines("Zpro2 1500.5"), [("PARSE_BADNUM", "warn")], [], True),
    ("nv_comma", "Ndives 1,000, with a thousands comma", with_lines("Ndives 1,000"), [("PARSE_BADNUM", "warn")], [], True),
    ("nv_dbargo_deep", "dBarGo 2500", with_lines("dBarGo 2500"), [("START_DEEP", "warn")], [], True),
    ("nv_dbargo_neg", "dBarGo -5", with_lines("dBarGo -5"), [("START_DECK", "warn"), ("NEG_VALUE", "warn")], [], True),
    ("nv_ice_sign", "Ice_Tc 165, the minus sign left off, with ice checks on", with_lines("Ice_Mn 4095", "Ice_Tc 165"), [("ICE_SIGN", "warn")], [], True),
    ("nv_nsam_zero", "Nsam2 0, thinking it means sample all the time", with_lines("Nsam2 0"), [("DRIFT_NONE", "note")], [], True),
    ("nv_emu_left_on", "Lab test left in: aEmuStat 192 and sEmuZmax 100", with_lines(sci("aEmuStat", 192), sci("sEmuZmax", 100)), [("EMU_ON", "alarm")], [], False),
    ("nv_debug_left_on", "aDebPrint 432 left on after a lab test", with_lines(sci("aDebPrint", 432)), [("DEBUG_ON", "warn")], [], True),
    ("nv_dz1", "NO3 sampled every 1 dbar from 0 to 2000", with_lines(*['S5 0:    0 2000    1    0', 'S5 1:   -1   -1   -1    0', 'S5 2:   -1   -1   -1    0', 'S5 3:   -1   -1   -1    0', 'S5 4:   -1   -1   -1    0']), [("SCHED_DENSE", "warn")], [], True),
    ("nv_ph_off", "pH turned off on purpose (S2 EnSen 0): allowed, nothing raised", with_lines("S2:    0  100    1    0   10"), [], [], True),
    ("nv_all_off", "Every BGC sensor turned off by mistake", with_lines(*["S%d:    0  100    1    0    6" % s for s in range(1, 6)]), [("SCHED_NONE", "warn")], [], True),
    ("nv_drift_all", "EnDrift 100 on all sensors with Nsam2 115", with_lines("Nsam2 115", *["S%d:    1  100    1    0    6" % s for s in range(1, 6)]), [("DRIFT_STORE", "note")], [], True),
]


def real_logs(pattern):
    """Latest log containing a mission dump for each float (text kept in memory only)."""
    out = []
    try:
        files = glob.glob(pattern)
    except OSError:
        return out
    by_float = {}
    for f in files:
        fl = os.path.basename(os.path.dirname(os.path.dirname(f)))
        try:
            mt = os.path.getmtime(f)
        except OSError:
            continue
        by_float.setdefault(fl, []).append((mt, f))
    for fl in sorted(by_float):
        for mt, f in sorted(by_float[fl], reverse=True):
            try:
                with open(f, encoding="utf-8", errors="replace") as fh:
                    t = fh.read()
            except OSError:
                continue
            if re.search(r"Ztar2\s*=?\s*-?\d", t):
                out.append(("log_" + fl, "Float %s: %s" % (fl, os.path.basename(f)), t))
                break
    return out


def energy_key(text):
    e = sim.energy(sim.parse(text))
    return [e["battery_dives"], e["mission_dives"], round(e["usable_j"]),
            round(e["per_dive_total"][0]), round(e["per_dive_total"][1]), round(e["per_dive_total"][2])]


def run_python(cases):
    res = {}
    for c in cases:
        f = sim.check(sim.parse(c[2]))
        res[c[0]] = [[x["id"], x["level"]] for x in f]
    return res


def judge(case, found):
    name, what, text, expect, absent, no_alarm = case
    s = {(i, lv) for i, lv in found}
    ids = {i for i, _ in found}
    miss = [e for e in expect if tuple(e) not in s]
    extra = [a for a in absent if a in ids]
    al = sorted({i for i, lv in found if lv == "alarm"})
    exp_al = {i for i, lv in expect if lv == "alarm"}
    bad_al = no_alarm and bool(al)
    surprise = [a for a in al if a not in exp_al]
    ok = not miss and not extra and not bad_al and not surprise
    return ok, miss, extra, surprise


HARNESS = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>S2-BGC pressure test runner</title>
<style>body{font:16px/1.5 "Segoe UI",system-ui,sans-serif;margin:2em;max-width:60em}</style></head><body>
<h1>S2-BGC pressure test runner</h1><p id="st">Loading the simulator page…</p>
<iframe id="f" src="/s2bgc_mission_sim.html" style="width:49%;height:300px;border:1px solid #ccc"></iframe>
<iframe id="b" src="/s2bgc_mission_sim_beta.html" style="width:49%;height:300px;border:1px solid #ccc"></iframe>
<script>
const loaded=id=>new Promise(r=>{const f=document.getElementById(id);if(f.contentWindow&&f.contentWindow.S2BGC)r();else f.addEventListener("load",r,{once:true});});
window.addEventListener("load",async()=>{
 const st=document.getElementById("st");
 try{
  await loaded("f");await loaded("b");
  const S=document.getElementById("f").contentWindow.S2BGC,B=document.getElementById("b").contentWindow.S2BGC;
  const cases=await (await fetch("/__cases.json")).json();
  const out={tables:{CPU_TABLE:S.CPU_TABLE,SCI_TABLE:S.SCI_TABLE,EXAMPLE:S.EXAMPLE,
    beta_CPU_TABLE:B.CPU_TABLE,beta_SCI_TABLE:B.SCI_TABLE,beta_EXAMPLE:B.EXAMPLE,ENERGY_TABLE:B.ENERGY_TABLE,main_has_energy:!!S.energy},
   results:{},beta_results:{},energy:{},ua:navigator.userAgent};
  for(const c of cases){out.results[c.name]=S.check(S.parse(c.text)).map(x=>[x.id,x.level]);
   const m=B.parse(c.text);out.beta_results[c.name]=B.check(m).map(x=>[x.id,x.level]);
   const e=B.energy(m);out.energy[c.name]=[e.battery_dives,e.mission_dives,Math.round(e.usable_j),Math.round(e.per_dive_total[0]),Math.round(e.per_dive_total[1]),Math.round(e.per_dive_total[2])];}
  const r=await fetch("/__results",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(out)});
  st.textContent="Ran "+cases.length+" cases in the page and sent the results ("+r.status+"). You can close this tab.";
 }catch(e){st.textContent="Failed: "+e;}
});
</script></body></html>"""


def serve_and_wait(cases, port, wait):
    box = {}
    ev = threading.Event()
    payload = json.dumps([{"name": c[0], "text": c[2]} for c in cases]).encode()

    class H(SimpleHTTPRequestHandler):
        def __init__(self, *a, **k):
            super().__init__(*a, directory=ROOT, **k)

        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path.startswith("/__cases.json"):
                body = payload
                ctype = "application/json"
            elif self.path.startswith("/__run"):
                body = HARNESS.encode()
                ctype = "text/html; charset=utf-8"
            elif self.path.split("?")[0] in ("/s2bgc_mission_sim.html", "/s2bgc_mission_sim_beta.html"):
                return super().do_GET()
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            if not self.path.startswith("/__results"):
                self.send_error(404)
                return
            n = int(self.headers.get("Content-Length", 0))
            box["data"] = json.loads(self.rfile.read(n))
            self.send_response(204)
            self.end_headers()
            ev.set()

    srv = ThreadingHTTPServer(("127.0.0.1", port), H)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    print("Page side: open http://127.0.0.1:%d/__run in a browser (waiting up to %d s)..." % (port, wait), flush=True)
    ev.wait(wait)
    time.sleep(0.2)
    srv.shutdown()
    return box.get("data")


def write_report(cases, py, js, tables_ok, logs):
    rows, n_ok = [], 0
    summary = []
    for c in cases:
        name, what, text, expect, absent, no_alarm = c
        is_log = name.startswith("log_")
        pf = py[name]
        jf = js["results"].get(name) if js else None
        ok_py, miss, extra, surprise = judge(c, pf) if not is_log else (True, [], [], [])
        same = (jf is not None and sorted(map(tuple, jf)) == sorted(map(tuple, pf)))
        en_same = True
        if js and "energy" in js:
            pe, je = energy_key(text), js["energy"].get(name)
            # per-dive joules may differ by 1 from rounding a .5 differently
            en_same = je is not None and pe[:3] == je[:3] and all(abs(a - b) <= 1 for a, b in zip(pe[3:], je[3:]))
        bj = js["beta_results"].get(name) if js and "beta_results" in js else None
        beta_same = (not js) or (bj is not None and sorted(map(tuple, bj)) == sorted(map(tuple, pf)))
        same = same and en_same and beta_same
        ok_js = judge(c, jf)[0] if (jf is not None and not is_log) else (jf is not None)
        ok = ok_py and (ok_js and same if js else True)
        n_ok += ok
        summary.append({"case": name, "tried": what, "expected": [list(e) for e in expect], "must_not": absent,
                        "python": pf, "page": jf, "same": same if js else None, "pass": ok,
                        "missed": [list(m) for m in miss], "unexpected": extra + surprise})
        rows.append((c, pf, jf, ok, same, miss, extra + surprise))
    data = {"generated": time.strftime("%Y-%m-%d %H:%M"), "cases": len(cases), "passed": n_ok,
            "page_ran": js is not None, "tables_identical": tables_ok, "results": summary}
    with open(os.path.join(HERE, "s2bgc_pressure_test_results.json"), "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1)

    def chips(found):
        if found is None:
            return '<span class="mute">not run</span>'
        if not found:
            return '<span class="mute">nothing</span>'
        return " ".join('<span class="c %s">%s</span>' % (lv, html.escape(i)) for i, lv in found)

    tr = []
    heads = {CASES[0][0]: "Settings that could lose the float", NOVICE[0][0]: "Mistakes by someone new to the mission"}
    for c, pf, jf, ok, same, miss, unexp in rows:
        name, what, text, expect, absent, no_alarm = c
        if name in heads or (name.startswith("log_") and "Real float logs" not in "".join(tr)):
            tr.append('<tr class="sec"><th colspan="5">%s</th></tr>' % (heads.get(name) or "Real float logs"))
        exp = " ".join('<span class="c %s">%s</span>' % (lv, i) for i, lv in expect) or ""
        if absent:
            exp += " " + " ".join('<span class="c no">not %s</span>' % a for a in absent)
        if no_alarm:
            exp += ' <span class="c ok">no alarm</span>'
        if name.startswith("log_"):
            exp = '<span class="mute">real configuration: both checkers must agree</span>'
        note = ""
        if miss:
            note += "missed " + ", ".join("%s (%s)" % tuple(m) for m in miss) + ". "
        if unexp:
            note += "unexpected " + ", ".join(unexp) + ". "
        if js and not same:
            note += "page and Python differ%s. " % ("" if en_same and beta_same else " (beta page)" if en_same else " (energy budget)")
        tr.append('<tr class="%s"><td><b>%s</b><br><small>%s</small></td><td>%s</td><td>%s</td><td>%s</td><td class="res">%s<small>%s</small></td></tr>'
                  % ("pass" if ok else "fail", html.escape(name), html.escape(what), exp.strip(), chips(pf), chips(jf),
                     "PASS" if ok else "FAIL", html.escape(note)))
    n_al = sum(1 for c in cases if any(lv == "alarm" for _, lv in c[3]))
    doc = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>S2-BGC failed mission test</title><style>
:root{color-scheme:light dark;--bg:#f4f6fa;--card:#fff;--ink:#14213d;--mute:#56637a;--line:#dbe2ec;--panel:#edf1f7;--navy:#0b1f4b;--red:#c62828;--orange:#b45309;--green:#2e7d32}
@media(prefers-color-scheme:dark){:root{--bg:#070f26;--card:#0d1934;--ink:#e6ecf7;--mute:#9aa8c3;--line:#22335c;--panel:#142347;--red:#ff6b6b;--orange:#ffb74d;--green:#66bb6a}}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 "Segoe UI Variable Text","Segoe UI",system-ui,sans-serif}
header{background:var(--navy);color:#fff;padding:28px 0 22px}header h1{margin:0 0 8px;font-size:34px;line-height:1.1}header p{color:#c6d2ea;margin:0}
.wrap{max-width:1500px;margin:auto;padding:0 max(16px,3vw)}
.figs{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin:20px 0}
.fig{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 16px}.fig b{display:block;font-size:28px}.fig span{color:var(--mute);font-size:13px}
section{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:18px 22px;margin-bottom:20px;overflow-x:auto}
table{border-collapse:collapse;width:100%%;font-size:14px}th,td{text-align:left;vertical-align:top;padding:6px 8px;border-bottom:1px solid var(--line)}
thead th{color:var(--mute);font-size:13px}small{color:var(--mute)}
.c{display:inline-block;font:12px Consolas,ui-monospace,monospace;padding:1px 6px;border-radius:999px;margin:1px;background:var(--panel)}
.c.alarm{background:#b71c1c;color:#fff}.c.warn{color:var(--orange);font-weight:700}.c.note{color:var(--mute)}.c.no{text-decoration:line-through;color:var(--mute)}.c.ok{color:var(--green)}
.mute{color:var(--mute)}td.res{font-weight:700;white-space:nowrap}tr.pass td.res{color:var(--green)}tr.fail td.res{color:var(--red)}tr.fail{background:rgba(198,40,40,.08)}
td.res small{display:block;font-weight:400;white-space:normal;max-width:18em}
tr.sec th{background:var(--panel);color:var(--ink);font-size:15px;padding-top:10px}
@page{size:A4 landscape;margin:10mm}
@media print{body{font-size:11px;background:#fff}header{padding:14px 0 12px;-webkit-print-color-adjust:exact;print-color-adjust:exact}header h1{font-size:24px}
 .figs{grid-template-columns:repeat(5,1fr);margin:10px 0}.fig{padding:6px 10px}.fig b{font-size:18px}section{border:0;padding:0;overflow:visible}
 table{font-size:10.5px}th,td{padding:3px 5px}tr{break-inside:avoid}.c{font-size:9.5px;-webkit-print-color-adjust:exact;print-color-adjust:exact}tr.sec th{-webkit-print-color-adjust:exact;print-color-adjust:exact}}
</style></head><body><header><div class="wrap"><h1>S2-BGC failed mission test</h1>
<p>Every mission below was run through the Python checker (s2bgc_mission_sim.py) and the checkers in the released page (s2bgc_mission_sim.html) and the beta page (s2bgc_mission_sim_beta.html). Generated %s.</p></div></header>
<main class="wrap"><div class="figs">
<div class="fig"><b>%d / %d</b><span>cases passed</span></div>
<div class="fig"><b>%d</b><span>cases that must raise an alarm</span></div>
<div class="fig"><b>%s</b><span>page checker ran</span></div>
<div class="fig"><b>%s</b><span>parameter tables identical in page and Python</span></div>
<div class="fig"><b>%d</b><span>real float logs checked</span></div></div>
<section><p>A case passes when each checker raises every expected finding at the expected level, raises none of the "not" findings, raises no alarm it shouldn't, and the released page, the beta page and Python agree exactly. The beta page's energy budget (with placeholder energy values) must also match Python's. Red chips are alarms (settings that could lose the float or its data), orange are warnings, grey are notes. Rated depth 2000 dbar (confirmed). Assumed: descent and ascent 10 cm/s, GPS 2 min, Iridium 10 min.</p>
<table><thead><tr><th>Case, what was tried</th><th>Expected</th><th>Python caught</th><th>Page caught</th><th>Result</th></tr></thead><tbody>
%s
</tbody></table></section></main></body></html>""" % (
        data["generated"], n_ok, len(cases), n_al, "yes" if js else "no",
        "yes" if tables_ok else ("no" if js else "not checked"), len(logs), "\n".join(tr))
    with open(REPORT_HTML, "w", encoding="utf-8") as fh:
        fh.write(doc)
    return n_ok


EDGE = [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"]


def to_pdf(src, dst):
    """Print the HTML report to PDF with headless Edge. Returns True on success."""
    edge = next((e for e in EDGE if os.path.exists(e)), None)
    if not edge:
        print("Edge not found: open %s and print it to PDF as %s" % (src, dst))
        return False
    if os.path.exists(dst):
        os.remove(dst)
    url = "file:///" + os.path.abspath(src).replace("\\", "/")
    subprocess.run([edge, "--headless", "--disable-gpu", "--no-pdf-header-footer",
                    "--print-to-pdf=" + os.path.abspath(dst), url],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180)
    # Edge can return before the file is written: wait until its size settles.
    last = -1
    for _ in range(60):
        size = os.path.getsize(dst) if os.path.exists(dst) else -1
        if size > 0 and size == last:
            return True
        last = size
        time.sleep(1)
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--python-only", action="store_true")
    ap.add_argument("--port", type=int, default=8766)
    ap.add_argument("--wait", type=int, default=300)
    ap.add_argument("--no-pdf", action="store_true", help="write only python/failed_mission_Test.html")
    ap.add_argument("--logs", metavar="GLOB", help="also check real float logs, e.g. \"X:\\Floats\\*\\checkout\\*.log\" (latest per float folder)")
    a = ap.parse_args()
    logs = real_logs(a.logs) if a.logs else []
    cases = list(CASES) + list(NOVICE) + [(n, w, t, [], [], False) for n, w, t in logs]
    py = run_python(cases)
    js = None if a.python_only else serve_and_wait(cases, a.port, a.wait)
    tables_ok = None
    if js:
        t = js["tables"]
        tables_ok = (t["CPU_TABLE"] == sim.CPU_TABLE and t["SCI_TABLE"] == sim.SCI_TABLE and t["EXAMPLE"] == sim.EXAMPLE
                     and t["beta_CPU_TABLE"] == sim.CPU_TABLE and t["beta_SCI_TABLE"] == sim.SCI_TABLE
                     and t["beta_EXAMPLE"] == sim.EXAMPLE and t.get("ENERGY_TABLE") == sim.ENERGY_TABLE
                     and not t.get("main_has_energy"))
    n_ok = write_report(cases, py, js, tables_ok, logs)
    pdf = (not a.no_pdf) and to_pdf(REPORT_HTML, REPORT_PDF)
    print("%d / %d cases passed (page %s, tables identical: %s). Report: %s"
          % (n_ok, len(cases), "ran" if js else "not run", tables_ok,
             "failed_mission_Test.pdf" if pdf else "python/failed_mission_Test.html"))
    for c in cases:
        ok = judge(c, py[c[0]])[0] if not c[0].startswith("log_") else True
        if not ok:
            print("  python FAIL", c[0], py[c[0]])
    return 0 if n_ok == len(cases) else 1


if __name__ == "__main__":
    raise SystemExit(main())
