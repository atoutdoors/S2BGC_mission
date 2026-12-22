# S2-BGC mission simulator

A mission simulator and checker for S2-BGC (BGC SOLO) profiling floats.

**Open [`s2bgc_mission_sim.html`](s2bgc_mission_sim.html) in a browser.** It is one file with no dependencies and works offline. Load a float console log or mission listing, see the dive cycles and the BGC sensor sampling scheme, get a red alarm for settings that could lose the float, edit values and save the result with the commands to send.

**Beta:** [`s2bgc_mission_sim_beta.html`](s2bgc_mission_sim_beta.html) is the same page plus an energy budget and battery lifetime estimate. None of its energy costs are measured on an S2-BGC. The battery size (6 Tadiran packs × 8 lithium D cells) is real. Most sensor, GPS, Iridium and sleep costs come from lab measurements on SOCCOM APEX floats (Riser et al. 2018). The pump and a few others are placeholders. Its lifetimes are not real S2-BGC estimates yet.

* [`S2BGC_MISSION_SIM_README.md`](S2BGC_MISSION_SIM_README.md): every rule, the dive model and the assumptions.
* [`failed_mission_Test.pdf`](failed_mission_Test.pdf): the latest pressure test. It lists every dangerous mission and every common mistake tried, and what each checker caught.
* `python/`: the command-line checker (`s2bgc_mission_sim.py`) and the pressure test (`s2bgc_pressure_test.py`). Python 3, standard library only.
