// Watchdog handler on STM32
//
// Copyright (C) 2019  Kevin O'Connor <kevin@koconnor.net>
//
// This file may be distributed under the terms of the GNU GPLv3 license.

#include "autoconf.h" // CONFIG_MACH_STM32H7
#include "internal.h" // IWDG
#include "command.h"
#include "sched.h" // DECL_TASK

#if CONFIG_MACH_STM32H7 // stm32h7 libraries only define IWDG1 and IWDG2
#define IWDG IWDG1
#endif

void
watchdog_reset(void)
{
    IWDG->KR = 0xAAAA;
}
DECL_TASK(watchdog_reset);

void
watchdog_init(void)
{
#if CONFIG_MACH_GD32F303
    // F30x SDK: write each value before waiting for its update flag.
    IWDG->KR = 0xCCCC;
    IWDG->KR = 0x5555;
    IWDG->PR = 1; // IRC40K / 8, matching the working fork
    uint32_t timeout = 0xffff;
    while (IWDG->SR & 1)
        if (!--timeout)
            shutdown("watchdog prescaler update timeout");
    IWDG->RLR = 2500;
    timeout = 0xffff;
    while (IWDG->SR & 2)
        if (!--timeout)
            shutdown("watchdog reload update timeout");
    IWDG->KR = 0xAAAA;
#else
    IWDG->KR = 0x5555;
    IWDG->PR = 0;
    IWDG->RLR = 0x0FFF; // 410-512ms timeout (depending on stm32 chip)
    IWDG->KR = 0xCCCC;
#endif
}
DECL_INIT(watchdog_init);
