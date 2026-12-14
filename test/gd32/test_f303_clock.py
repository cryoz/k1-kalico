#!/usr/bin/env python3
"""Exercise F303 startup with simulated RCU, PMU and FMC registers."""
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
src = (root / 'src/stm32/stm32f1.c').read_text()
pll_start = src.index('static uint32_t\nextended_pll_multiplier_bits')
pll = src[pll_start:src.index('\n}', pll_start)+2]
clock_start = src.index('#define GD32F303_USB_DIV2_5')
setup = src.index('clock_setup_gd32f303(void)', clock_start)
clock = src[clock_start:src.index('\n}', setup)+2]
mock = r'''
#include <assert.h>
#include <stddef.h>
#include "stm32f103xe.h"
#define CONFIG_CLOCK_FREQ 120000000
#define CONFIG_CLOCK_REF_FREQ 8000000
#define CONFIG_STM32_CLOCK_REF_INTERNAL 0
#define CONFIG_USB 0

static struct { RCC_TypeDef rcu; uint32_t reserved, cfg1; } hw;
static PWR_TypeDef pmu;
static FLASH_TypeDef fmc;
static unsigned ramp, hse_reads;
#undef RCC_BASE
#undef RCC
#undef PWR
#undef FLASH
#define RCC_BASE ((uintptr_t)&hw)
#define RCC poll_rcu()
#define PWR (&pmu)
#define FLASH (&fmc)

static RCC_TypeDef *poll_rcu(void)
{
    RCC_TypeDef *r = &hw.rcu;
    if (r->CR & RCC_CR_HSION)
        r->CR |= RCC_CR_HSIRDY;
    if (!(r->CR & RCC_CR_HSEON)) {
        r->CR &= ~RCC_CR_HSERDY;
    } else if (!(r->CR & RCC_CR_HSERDY)) {
        assert(!(r->CR & RCC_CR_PLLON));
        if (++hse_reads == 4)
            r->CR |= RCC_CR_HSERDY;
    }
    if (r->CR & RCC_CR_PLLON)
        r->CR |= RCC_CR_PLLRDY;
    else
        r->CR &= ~RCC_CR_PLLRDY;
    r->CFGR = (r->CFGR & ~RCC_CFGR_SWS_Msk) | ((r->CFGR & 3) << 2);
    unsigned div = (r->CFGR >> 4) & 15;
    if (div && (ramp & 15) != div)
        ramp = (ramp << 4) | div;
    return r;
}
'''
checks = r'''
int main(void)
{
    assert(offsetof(typeof(hw), cfg1) == 0x2c);
    for (int warm = 0; warm <= 1; warm++) {
        ramp = hse_reads = 0;
        hw.rcu.CR = warm ? RCC_CR_PLLON | RCC_CR_HSEON | RCC_CR_HSERDY : 0;
        // A loader may leave both ADC divider extension bits set.
        hw.rcu.CFGR = warm ? RCC_CFGR_SW_PLL | (1u << 28) : 0;
        hw.cfg1 = warm ? (1u << 30) | (1u << 29) : 0;
        pmu.CSR = GD32F303_PWR_HIGHDR_READY | GD32F303_PWR_SWITCH_READY;
        clock_reset_gd32f303();
        assert(ramp == (warm ? 0x89ab : 0));
        assert(hw.rcu.CFGR == 0 && hw.cfg1 == 0);
        clock_setup_gd32f303();
        assert(!(hw.cfg1 & (1u << 29)));
        assert(hse_reads == 4 && fmc.ACR == 2);
        // HXTAL x15, AHB /1, both APBs /2, ADC /8, PLL selected.
        assert(hw.rcu.CFGR == 0x0035e40a);
        assert((pmu.CR & 0x3c000) == 0x3c000);
    }
}
'''


def test_f303_clock():
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / 'clock'
        subprocess.run(['cc', '-std=gnu11', '-O2', '-Wno-int-to-pointer-cast',
                        '-Ilib/stm32f1/include', '-Ilib/cmsis-core', '-x', 'c',
                        '-', '-o', str(exe)], input='\n'.join((mock, pll, clock, checks)),
                       text=True, cwd=root, check=True)
        subprocess.run([exe], timeout=3, check=True)


if __name__ == "__main__":
    test_f303_clock()
