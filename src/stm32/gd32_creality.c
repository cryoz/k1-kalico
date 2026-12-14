// This file may be distributed under the terms of the GNU GPLv3 license.
// Creality loader request using the working GD32 fork backup-register ABI.
#include "autoconf.h"
#include "board/irq.h"
#include "internal.h"

#if CONFIG_MACH_GD32E230
typedef uint32_t loader_flag_t;
#else
#include <stddef.h>
_Static_assert(offsetof(BKP_TypeDef, DR2) == 0x08, "GD32 BKP_DATA1 offset");
typedef uint16_t loader_flag_t;
#endif

static volatile loader_flag_t *
loader_flag(void)
{
#if CONFIG_MACH_GD32E230
    RCU_APB1EN |= RCU_APB1EN_PMUEN;
    PMU_CTL |= PMU_CTL_BKPWEN;
    RCU_BDCTL &= ~RCU_BDCTL_BKPRST;
    return &RTC_BKP1;
#else
    RCC->APB1ENR |= RCC_APB1ENR_PWREN | RCC_APB1ENR_BKPEN;
    PWR->CR |= PWR_CR_DBP;
    RCC->BDCR &= ~RCC_BDCR_BDRST;
    return (volatile uint16_t *)&BKP->DR2;
#endif
}

void
gd32_creality_request(void)
{
    irq_disable();
    *loader_flag() = 0x4254;
    NVIC_SystemReset();
}

void
gd32_creality_check(void)
{
    volatile loader_flag_t *flag = loader_flag();
    if (*flag != 0x4254)
        return;
    *flag = 0;
    uint32_t *vectors = (void *)0x08000000;
    asm volatile("mov sp, %0\n bx %1" : : "r"(vectors[0]), "r"(vectors[1]));
}
