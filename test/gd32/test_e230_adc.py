#!/usr/bin/env python3
"""Compile the real ADC sample/read/cancel functions against simulated registers."""
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
source = (ROOT / 'src/stm32/gd32e230_adc.c').read_text()
functions = source[source.index('// A cancelled conversion'):]
preamble = r'''
#include <assert.h>
#include <stdint.h>
struct gpio_adc { void *adc; uint8_t chan; };
static volatile uint32_t mock_status, sequence, control, mock_result;
#define _ADC_STAT mock_status
#define _ADC_RSQ2 sequence
#define _ADC_CTL1 control
#define _ADC_RDATA mock_result
#define ADC_FLAG_STRC (1u << 4)
#define ADC_FLAG_EOC (1u << 1)
#define ADC_RSQX_RSQN 31u
#define ADC_CTL1_SWRCST (1u << 22)
#define ADC_SAMPLETIME_239POINT5 7u
#define ADC_SAMPLETIME_7POINT5 1u
static unsigned starts, selected_sample_time;
static uint32_t timer_from_us(uint32_t us) { return us; }
typedef unsigned irqstatus_t;
static irqstatus_t irq_save(void) { return 0; }
static void irq_restore(irqstatus_t flags) { (void)flags; }
static void adcRegularChannelConfig(uint8_t rank, uint8_t channel, uint32_t sample_time)
{ assert(rank == 0); sequence = channel; selected_sample_time = sample_time; starts++; }
'''
tests = r'''
int main(void) {
    struct gpio_adc a = {.chan=1}, b = {.chan=16};
    assert(gpio_adc_sample(a) == 20 && starts == 1 && sequence == 1);
    mock_status = ADC_FLAG_STRC;
    assert(gpio_adc_sample(b) == 30 && starts == 1);
    gpio_adc_cancel_sample(b);
    assert(!adc_cancelled && mock_status == ADC_FLAG_STRC);
    mock_result = 1234; mock_status |= ADC_FLAG_EOC;
    assert(gpio_adc_sample(b) == 30 && starts == 1);
    gpio_adc_cancel_sample(b);
    assert(mock_status == (ADC_FLAG_STRC | ADC_FLAG_EOC));
    assert(gpio_adc_sample(a) == 0 && gpio_adc_read(a) == 1234);
    assert(!(mock_status & (ADC_FLAG_STRC | ADC_FLAG_EOC)));
    assert(gpio_adc_sample(b) == 30 && starts == 2 && sequence == 16);
    assert(selected_sample_time == ADC_SAMPLETIME_239POINT5);
    mock_status = ADC_FLAG_STRC;
    gpio_adc_cancel_sample(b);
    assert(adc_cancelled);
    assert(gpio_adc_sample(a) == 20 && starts == 2);
    mock_status |= ADC_FLAG_EOC; mock_result = 333;
    assert(gpio_adc_sample(a) == 20 && starts == 3 && sequence == 1);
    assert(!adc_cancelled && !(mock_status & (ADC_FLAG_STRC | ADC_FLAG_EOC)));
    mock_status = ADC_FLAG_STRC | ADC_FLAG_EOC; mock_result = 567;
    assert(gpio_adc_sample(a) == 0 && gpio_adc_read(a) == 567);
    assert(gpio_adc_sample(a) == 20 && starts == 4);
    mock_status = ADC_FLAG_STRC | ADC_FLAG_EOC;
    gpio_adc_cancel_sample(a);
    assert(!(mock_status & (ADC_FLAG_STRC | ADC_FLAG_EOC)));
    assert(gpio_adc_sample(b) == 30 && starts == 5);
    mock_status = ADC_FLAG_STRC;
    gpio_adc_cancel_sample(b);
    mock_status |= ADC_FLAG_EOC;
    assert(gpio_adc_sample(b) == 30 && starts == 6);
    assert(!adc_cancelled);
    mock_status = ADC_FLAG_STRC | ADC_FLAG_EOC;
    assert(gpio_adc_sample(b) == 0);
    return 0;
}
'''


def test_e230_adc():
    with tempfile.TemporaryDirectory(prefix='gd32-adc-test-') as tmp:
        path = Path(tmp)
        (path / 'test.c').write_text(preamble + functions + tests)
        subprocess.run(['cc', '-std=c99', '-Wall', '-Wextra', '-Werror',
                        '-Wno-unused-parameter', str(path / 'test.c'), '-o', str(path / 'test')], check=True)
        subprocess.run([str(path / 'test')], check=True)
    print('E230 ADC ownership, foreign cancellation, pending cancellation, recovery: passed')


if __name__ == "__main__":
    test_e230_adc()
