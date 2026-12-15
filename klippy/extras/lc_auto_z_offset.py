# Calibrate the default probe against a second, nozzle-mounted contact probe.
# Based on the load cell workflow by Marc Hillesheim and CryoZ.
# This file may be distributed under the terms of the GNU GPLv3 license.
import math
from decimal import Decimal, ROUND_HALF_UP

from .probe import ProbeList, RetrySession, RetryStrategy


class AutoZOffsetCalibration:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.center = config.getfloatlist("center_xy_position", count=2)
        self.z_hop = config.getfloat("z_hop", 10.0, above=0.0)
        self.z_hop_speed = config.getfloat("z_hop_speed", 15.0, above=0.0)
        self.speed = config.getfloat("speed", 10.0, above=0.0)
        self.adjust = config.getfloat("offsetadjust", 0.0)
        self.minimum = config.getfloat("offset_min", -2.0)
        self.maximum = config.getfloat("offset_max", 2.0, above=self.minimum)
        self.contact_name = config.get("secondary_probe", "load_cell_probe")
        self.last_result = None
        self.printer.lookup_object("gcode").register_command(
            "LC_AUTO_Z_OFFSET",
            self.cmd_AUTO_Z_OFFSET,
            desc="Measure absolute primary probe Z offset",
        )

    def _sample(self, probe, xy, gcmd):
        # Keep retries at the requested XY and reject invalid taps. Kalico
        # reports the requested XY even when circular retries moved elsewhere.
        policy = probe.retry_policy_factory.customize(gcmd, RetryStrategy.RETRY)
        session = RetrySession(policy, gcmd)
        session.set_position(xy)
        pos = probe.run_probe(gcmd, session)
        actual = self.printer.lookup_object("toolhead").get_position()
        if not all(
            abs(measured[i] - xy[i]) <= 0.01
            for measured in (pos, actual)
            for i in range(2)
        ):
            raise gcmd.error("Auto Z: probe moved away from measurement point")
        # run_probe returns toolhead coordinates before probe Z offset, mesh
        # and thermal transforms. Twist adds the same constant to every sample
        # at this XY, so undo it once after averaging or taking the median.
        twist = self.printer.lookup_object("axis_twist_compensation", None)
        z = pos[2]
        if twist is not None:
            z -= twist.get_z_compensation_value(pos, probe)
        if not math.isfinite(z):
            raise gcmd.error("Auto Z: invalid probe result")
        return z

    def _lift(self, toolhead, maximum, gcmd):
        z = toolhead.get_position()[2]
        target = min(z + self.z_hop, maximum)
        if target <= z:
            raise gcmd.error("Auto Z: no room for Z retract")
        toolhead.manual_move([None, None, target], self.z_hop_speed)

    def _set_lock(self, gcmd, value):
        gcmd.run_script(
            "SET_GCODE_VARIABLE MACRO=_KLICKY_VARIABLES "
            f"VARIABLE=probe_attached_lock VALUE={value}"
        )

    def cmd_AUTO_Z_OFFSET(self, gcmd):
        self.last_result = None
        toolhead = self.printer.lookup_object("toolhead")
        now = self.printer.get_reactor().monotonic()
        status = toolhead.get_status(now)
        if not all(axis in status["homed_axes"] for axis in "xyz"):
            raise gcmd.error("Auto Z: home X, Y and Z first")
        nomove = gcmd.get_int("NOMOVE", 0, minval=0, maxval=1)
        apply = gcmd.get_int("SET", 0, minval=0, maxval=1)
        save = gcmd.get_int("SAVE", 0, minval=0, maxval=1)
        klicky = gcmd.get_int("KLICKY", 0, minval=0, maxval=1)
        adjustment = gcmd.get_float("OFFSETADJUST", self.adjust)
        probes = ProbeList.get_list(self.printer)
        primary = probes.get_default_probe()
        contact = probes.get_probe(self.contact_name)
        if primary is None or primary.probe_name == "manual":
            raise gcmd.error("Auto Z: missing default physical probe")
        if (
            contact is None
            or contact is primary
            or contact.probe_name == "manual"
        ):
            raise gcmd.error(
                "Auto Z: a separate nozzle contact probe is required"
            )
        if any(contact.get_offsets()):
            raise gcmd.error("Auto Z: nozzle contact offsets must be zero")
        self.printer.lookup_object("manual_probe").verify_no_manual_probe()
        offsets = primary.get_offsets()
        start = toolhead.get_position()
        point = list(self.center)
        if nomove:
            point = [start[i] + offsets[i] for i in range(2)]
        main_xy = [point[i] - offsets[i] for i in range(2)]
        for xy in (main_xy, point):
            for i, coord in enumerate(xy):
                if (
                    not status["axis_minimum"][i]
                    <= coord
                    <= status["axis_maximum"][i]
                ):
                    raise gcmd.error("Auto Z: measurement point outside travel")
        maximum = status["axis_maximum"][2]
        if klicky:
            variables = self.printer.lookup_object(
                "gcode_macro _KLICKY_VARIABLES", None
            )
            if variables is None:
                raise gcmd.error("Auto Z: missing _KLICKY_VARIABLES")
            state = variables.get_status(now)
            if (
                "probe_attached" not in state
                or "probe_attached_lock" not in state
            ):
                raise gcmd.error("Auto Z: missing Klicky state variables")
            lock = state["probe_attached_lock"]

        # Discard previous babystepping, including in measurement-only mode.
        gcmd.run_script("SET_GCODE_OFFSET Z=0")
        try:
            self._lift(toolhead, maximum, gcmd)
            if klicky:
                self._set_lock(gcmd, 1)
                gcmd.run_script("ATTACH_PROBE")
                if not variables.get_status(now)["probe_attached"]:
                    raise gcmd.error("Auto Z: Klicky did not attach")
            toolhead.manual_move(main_xy, self.speed)
            main_z = self._sample(primary, main_xy, gcmd)
            self._lift(toolhead, maximum, gcmd)
            if klicky:
                self._set_lock(gcmd, 0)
                gcmd.run_script("DOCK_PROBE")
                if variables.get_status(now)["probe_attached"]:
                    raise gcmd.error("Auto Z: Klicky did not dock")
            toolhead.manual_move(point, self.speed)
            contact_z = self._sample(contact, point, gcmd)
            self._lift(toolhead, maximum, gcmd)
            if nomove:
                toolhead.manual_move(start[:2], self.speed)
        finally:
            if klicky and not self.printer.is_shutdown():
                self._set_lock(gcmd, lock)

        value = main_z - contact_z + adjustment
        if (
            not math.isfinite(value)
            or not self.minimum <= value <= self.maximum
        ):
            raise gcmd.error(
                "Auto Z: calculated offset outside configured limits"
            )
        value = float(
            Decimal(str(value)).quantize(
                Decimal(".001"), rounding=ROUND_HALF_UP
            )
        )
        gcmd.respond_info(
            f"Auto Z: primary probe test_z={main_z:.6f}, "
            f"nozzle contact_z={contact_z:.6f}, absolute offset={value:.3f}"
        )
        if save:
            configfile = self.printer.lookup_object("configfile")
            configfile.set(primary.name, "z_offset", f"{value:.3f}")
            gcmd.respond_info(
                "Run SAVE_CONFIG to write the absolute probe offset"
            )
        if apply:
            gcmd.run_script(f"SET_GCODE_OFFSET Z={offsets[2] - value:.9f}")
        self.last_result = {
            "offset": value,
            "main_test_z": main_z,
            "nozzle_contact_z": contact_z,
        }

    def get_status(self, eventtime):
        return {"last_result": self.last_result}


def load_config(config):
    return AutoZOffsetCalibration(config)
