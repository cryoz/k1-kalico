"""Run real Kalico probe sessions and G-code against simulated contacts."""

import configparser
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
import test_parent_command as commands
from klippy_testing import PrinterShim

from klippy.configfile import ConfigWrapper
from klippy.extras import danger_options, lc_auto_z_offset, probe
from klippy.extras.gcode_move import GCodeMove
from klippy.gcode import CommandError

command_context = commands.context


@pytest.fixture
def rig(command_context):
    printer, gcode, objects = command_context
    printer.config_error = configparser.Error
    printer.command_error = CommandError
    printer.add_object = objects.__setitem__
    printer.load_object = lambda config, name: objects[name]
    objects["configfile"] = Mock()
    objects["pins"] = Mock()
    objects["gcode_macro"] = NS(load_template=lambda *a: None)
    move = objects["gcode_move"] = GCodeMove.__new__(GCodeMove)
    move.homing_position = [0, 0, 0.13, 0]
    move.base_position = move.homing_position[:]
    gcode.register_command("SET_GCODE_OFFSET", move.cmd_SET_GCODE_OFFSET)
    pos = [110.0, 40.0, 12.0, 0.0]
    status = dict(
        homed_axes="xyz", axis_minimum=[0, 0, -5], axis_maximum=[200] * 3
    )
    moves = []

    def manual_move(coords, speed):
        for i, v in enumerate(coords):
            if v is not None:
                pos[i] = v
        moves.append(pos[:])

    objects["toolhead"] = NS(
        get_position=pos.copy,
        manual_move=manual_move,
        get_status=lambda t: status,
    )
    params = configparser.RawConfigParser()
    params.read_dict(
        {
            "probe": {"x_offset": -20, "y_offset": 5, "z_offset": 3.58},
            "load_cell_probe": {"register_as_probe": False, "z_offset": 0},
            "lc_auto_z_offset": {
                "center_xy_position": "90,90",
                "offset_max": 5,
            },
            "printer": {},
        }
    )
    config = ConfigWrapper(printer, params, {}, "lc_auto_z_offset")
    samples = []
    backends = {}

    def touch(name):
        def measure(target, speed, gcmd):
            assert move.homing_position[2] == 0
            samples.append((name, *pos[:2]))
            z, good = next(backends[name].readings)
            pos[2] = z
            return pos[:], good

        return measure

    for name, z in [("probe", 4.1), ("load_cell_probe", 0.5)]:
        backend = backends[name] = Mock()
        backend.readings = iter([(z, True)])
        backend.probing_move = touch(name)
        probe.PrinterProbe(config.getsection(name), backend)
    state = {"probe_attached": 0, "probe_attached_lock": 1}
    objects["gcode_macro _KLICKY_VARIABLES"] = NS(get_status=lambda t: state)
    gcode.register_command(
        "SET_GCODE_VARIABLE",
        lambda g: state.update(probe_attached_lock=g.get_int("VALUE")),
    )
    gcode.register_command(
        "ATTACH_PROBE", lambda g: state.update(probe_attached=1)
    )
    gcode.register_command(
        "DOCK_PROBE", lambda g: state.update(probe_attached=0)
    )
    return NS(
        auto=lc_auto_z_offset.load_config(config),
        run=gcode.run_script,
        pos=pos,
        status=status,
        moves=moves,
        samples=samples,
        state=state,
        objects=objects,
        backends=backends,
        move=move,
    )


@pytest.mark.parametrize("apply,save", [(0, 0), (0, 1), (1, 0), (1, 1)])
def test_absolute_offset(rig, apply, save):
    rig.objects["axis_twist_compensation"] = NS(
        get_z_compensation_value=lambda pos, p: (
            0.08 if p.name == "probe" else -0.02
        )
    )
    rig.run(f"LC_AUTO_Z_OFFSET SET={apply} SAVE={save} KLICKY=1 NOMOVE=1")
    assert rig.samples == [("probe", 110, 40), ("load_cell_probe", 90, 45)]
    assert rig.pos[:2] == [110, 40]
    assert rig.auto.last_result["offset"] == 3.6
    assert rig.move.homing_position[2] == pytest.approx(-0.02 if apply else 0)
    assert rig.state == {"probe_attached": 0, "probe_attached_lock": 1}
    write = rig.objects["configfile"].set
    if save:
        write.assert_called_once_with("probe", "z_offset", "3.600")
    else:
        write.assert_not_called()


def test_same_point_retries_and_median(rig):
    rig.backends["probe"].readings = iter(
        [(z, True) for z in [4.1, 4.14, 4.09]]
    )
    rig.backends["load_cell_probe"].readings = iter(
        [(9, False), (0.5, True), (0.46, True), (0.51, True)]
    )
    rig.run(
        "LC_AUTO_Z_OFFSET SAMPLES=3 SAMPLES_RESULT=median OFFSETADJUST=0.01"
    )
    assert (
        rig.samples
        == [("probe", 110, 85)] * 3 + [("load_cell_probe", 90, 90)] * 4
    )
    assert rig.auto.last_result["offset"] == 3.61


@pytest.mark.parametrize("failure", ["unhomed", "outside", "same", "missing"])
def test_preflight(rig, failure):
    if failure == "unhomed":
        rig.status["homed_axes"] = "xy"
    elif failure == "outside":
        rig.auto.center = (195, 40)
    else:
        rig.auto.contact_name = "probe" if failure == "same" else "absent"
    with pytest.raises(CommandError):
        rig.run("LC_AUTO_Z_OFFSET SET=1 SAVE=1")
    assert not rig.moves and not rig.samples
    assert rig.move.homing_position[2] == 0.13
    rig.objects["configfile"].set.assert_not_called()


@pytest.mark.parametrize("failure", ["dock", "sensor", "range"])
def test_no_apply_or_save_on_failure(rig, failure):
    if failure == "dock":
        rig.objects["gcode"].ready_gcode_handlers["DOCK_PROBE"] = lambda g: None
    elif failure == "sensor":
        rig.backends["load_cell_probe"].probing_move = Mock(
            side_effect=CommandError("failed tap")
        )
    else:
        rig.auto.maximum = 3.5
    with pytest.raises(CommandError):
        rig.run("LC_AUTO_Z_OFFSET KLICKY=1 SET=1 SAVE=1")
    if failure == "dock":
        assert len(rig.samples) == 1
    if failure == "sensor":
        rig.backends["load_cell_probe"].multi_probe_end.assert_called_once()
        assert rig.moves[-1][:2] == [90, 90]
    assert rig.state["probe_attached_lock"] == 1
    assert rig.auto.last_result is None and rig.move.homing_position[2] == 0
    rig.objects["configfile"].set.assert_not_called()


def test_drift_blocks_contact(rig):
    def drift(*args):
        rig.pos[0] += 1
        return rig.pos[:], True

    rig.backends["probe"].probing_move = drift
    with pytest.raises(CommandError, match="measurement point"):
        rig.run("LC_AUTO_Z_OFFSET SET=1 SAVE=1")
    assert not rig.samples
    rig.objects["configfile"].set.assert_not_called()


@pytest.mark.parametrize("included", [False, True])
def test_native_save_config(rig, tmp_path, monkeypatch, included):
    monkeypatch.setattr(danger_options, "DANGER_OPTIONS", None)
    root = tmp_path / "printer.cfg"
    section = "[probe]\nz_offset: 3.58\n"
    if included:
        (tmp_path / "probe.cfg").write_text(section)
        section = "[include probe.cfg]\n"
    root.write_text("[danger_options]\nautosave_includes: False\n" + section)
    before = root.read_text()
    with PrinterShim({"config_file": str(root)}) as printer:
        printer.load_config()
        cfg = printer.lookup_object("configfile")
        rig.objects["configfile"] = cfg
        rig.run("LC_AUTO_Z_OFFSET SAVE=1")
        assert root.read_text() == before
        assert cfg.status_save_pending == {"probe": {"z_offset": "3.600"}}
        if included:
            with pytest.raises(Exception, match="conflicts with included"):
                printer.call("SAVE_CONFIG RESTART=0")
            assert root.read_text() == before
        else:
            printer.call("SAVE_CONFIG RESTART=0")
            assert "#*# z_offset = 3.600" in root.read_text()
