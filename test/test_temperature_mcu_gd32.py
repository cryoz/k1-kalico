from unittest.mock import Mock

import pytest

from klippy.extras.temperature_mcu import PrinterTemperatureMCU


@pytest.mark.parametrize(
    "model, volts_per_degree",
    [
        ("gd32e230", -0.0043),
        ("gd32e230x8", -0.0043),
        ("gd32f303", -0.0041),
        ("gd32f303xe", -0.0041),
        ("gd32f303xb", -0.0041),
    ],
)
def test_gd32_temperature(model, volts_per_degree):
    sensor = PrinterTemperatureMCU.__new__(PrinterTemperatureMCU)
    sensor.mcu_adc = Mock()
    mcu = sensor.mcu_adc.get_mcu.return_value
    mcu.get_constants.return_value = {"MCU": model}
    sensor.diag_helper = Mock()
    sensor.temp1 = None
    sensor._danger_check_count = 4
    sensor.setup_minmax(0, 100)
    sensor._build_config()

    assert sensor.calc_temp(1.45 / 3.3) == pytest.approx(25)
    hot_adc = (1.45 + 50 * volts_per_degree) / 3.3
    assert sensor.calc_temp(hot_adc) == pytest.approx(75)
    assert sensor.calc_adc(75) == pytest.approx(hot_adc)
