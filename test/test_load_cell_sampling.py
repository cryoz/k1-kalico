"""Exercise demand-driven load cell reads using the real bulk dispatcher."""
import unittest
from unittest.mock import Mock

from klippy.extras.bulk_sensor import BatchBulkHelper
from klippy.extras.load_cell.load_cell import LoadCell
from klippy.extras.load_cell.load_cell_probe import HomingMove


class SamplingTest(unittest.TestCase):
    def make_cell(self, section="load_cell_probe", auto_start=None):
        config = Mock()
        config.get_name.return_value = section
        config.getboolean.side_effect = (
            lambda key, default: default if auto_start is None else auto_start
        )
        config.getintlist.return_value = (100,)
        config.getfloat.return_value = 10.0
        config.getchoice.return_value = 1.0
        printer = config.get_printer()
        printer.command_error = RuntimeError
        reactor = printer.get_reactor()
        reactor.monotonic.return_value = 0.0
        sensor = Mock()
        sensor.get_samples_per_second.return_value = 80
        sensor.get_channel_count.return_value = 1
        sensor.get_mcu().is_fileoutput.return_value = False
        sensor.get_status.return_value = {"errors": 0, "overflows": 0}
        self.start, self.stop = Mock(), Mock()
        self.bulk = BatchBulkHelper(
            printer,
            lambda t: {"data": [(t, 120)], "errors": 0, "overflows": 0},
            self.start,
            self.stop,
        )
        sensor.add_client = self.bulk.add_client
        self.cell = LoadCell(config, sensor)
        mux = printer.lookup_object("gcode").register_mux_command
        self.commands = {c.args[0]: c.args[3] for c in mux.call_args_list}
        self.cell._handle_do_ready(0.0)
        self.assertEqual(printer.send_event.call_count, 2)

    def test_idle_defaults_and_overrides(self):
        for section, option, active in [
            ("load_cell scale", None, True),
            ("load_cell scale", False, False),
            ("load_cell_probe", None, False),
            ("load_cell_probe", True, True),
        ]:
            with self.subTest(section=section, option=option):
                self.make_cell(section, option)
                self.assertEqual(self.bulk.is_started, active)
                self.cell.add_client(lambda msg: False)
                self.bulk._proc_batch(1.0)
                self.assertEqual(self.bulk.is_started, active)
                self.start.assert_called_once()

    def test_overlapping_reads_and_restart(self):
        self.make_cell()
        first = self.cell.get_collector()
        second = self.cell.get_collector()
        first.start_collecting()
        second.start_collecting()
        first.stop_collecting()
        self.bulk._proc_batch(1.0)
        self.stop.assert_not_called()
        samples, errors = second.stop_collecting()
        self.assertEqual(samples[0][1], 2.0)
        self.assertFalse(errors)
        self.bulk._proc_batch(2.0)
        self.stop.assert_called_once()
        self.cell.add_client(lambda msg: False)
        self.bulk._proc_batch(3.0)
        self.assertEqual(self.start.call_count, 2)
        self.assertEqual(self.stop.call_count, 2)

    def test_reads_and_tare(self):
        self.make_cell()
        sensor = self.cell.sensor
        sensor.get_range.return_value = (-8388608, 8388607)
        sensor.get_mcu().estimated_print_time.return_value = 0.0
        reactor = self.cell.printer.get_reactor()
        self.bulk.batch_cb = lambda t: {
            "data": [(i / 80.0, 120) for i in range(80)],
            "errors": 0,
            "overflows": 0,
        }
        toolhead = self.cell.printer.lookup_object("toolhead")
        toolhead.get_last_move_time.return_value = 0.0
        reactor.completion().wait.side_effect = lambda waketime: (
            self.bulk._proc_batch(1.0)
        )
        gcmd = Mock()
        gcmd.get.return_value = "False"
        for name in ("LOAD_CELL_READ", "LOAD_CELL_TARE", "LOAD_CELL_READ"):
            self.commands[name](gcmd)
            self.assertFalse(self.bulk.is_started)
        self.assertEqual(self.cell.tare_counts, 120)
        self.assertEqual(self.start.call_count, 3)
        self.assertEqual(self.stop.call_count, 3)

    def test_diagnostic_stops_after_last_batch(self):
        self.make_cell()
        self.cell.sensor.get_range.return_value = (-8388608, 8388607)
        reactor = self.cell.printer.get_reactor()
        reactor.pause.side_effect = lambda t: self.bulk._proc_batch(t)
        self.commands["LOAD_CELL_DIAGNOSTIC"](Mock())
        self.bulk._proc_batch(11.0)
        self.stop.assert_called_once()

    def test_force_subscription(self):
        self.make_cell()
        request = Mock()
        request.get_dict.return_value = {}
        connection = request.get_client_connection()
        connection.is_closed.return_value = False
        self.cell.clients._add_webhooks_client(request)
        self.bulk._proc_batch(1.0)
        connection.send.assert_called_once()
        connection.is_closed.return_value = True
        self.bulk._proc_batch(2.0)
        self.stop.assert_called_once()

    def test_trigger_wait_after_tare(self):
        self.make_cell()
        with self.assertRaisesRegex(RuntimeError, "cancel"):
            with self.cell.keep_sampling():
                self.cell.add_client(lambda msg: False)
                self.bulk._proc_batch(1.0)
                self.bulk._proc_batch(2.0)
                self.stop.assert_not_called()
                raise RuntimeError("cancel")
        self.bulk._proc_batch(3.0)
        self.stop.assert_called_once()

    def test_homing_without_tap_collector(self):
        self.make_cell()
        config, primitives = Mock(), Mock()
        primitives.keep_sampling = self.cell.keep_sampling
        move = HomingMove(config, primitives)
        move.probe_prepare(Mock())
        move.home_start(0.0, 0.0, 0, 0.0)
        self.bulk._proc_batch(1.0)
        self.stop.assert_not_called()
        primitives.home_wait.side_effect = RuntimeError("timeout")
        with self.assertRaisesRegex(RuntimeError, "timeout"):
            move.home_wait(2.0)
        self.bulk._proc_batch(3.0)
        self.stop.assert_called_once()


if __name__ == "__main__":
    unittest.main()
