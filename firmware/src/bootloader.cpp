#include "bootloader.h"

#include <Arduino.h>

#include "usb_line.h"

namespace {
/* STM32G4 system memory (ROM bootloader), RM0440 / AN2606. */
constexpr uint32_t kSystemMemory = 0x1FFF0000u;
} // namespace

void bootloader_check_byte(int c) {
  if (c == 'B') {
    /* Never Serial.flush(): it spins forever if USB TX is stuck. */
    UsbLine line;
    line.println(F("entering DFU bootloader"));
    line.send();
    delay(30);
    bootloader_jump();
  }
}

void bootloader_poll_serial() {
  while (Serial.available() > 0) {
    bootloader_check_byte(Serial.read());
  }
}

void bootloader_jump() {
  /* Drop the USB D+ pull-up so the host sees a disconnect before the ROM
   * bootloader enumerates as DFU. */
  USB->BCDR &= ~USB_BCDR_DPPU;
  USB->CNTR = USB_CNTR_PDWN | USB_CNTR_FRES;
  delay(50);

  __disable_irq();

  /* Stop SysTick and silence every NVIC line. */
  SysTick->CTRL = 0;
  SysTick->LOAD = 0;
  SysTick->VAL = 0;
  for (unsigned i = 0; i < sizeof(NVIC->ICER) / sizeof(NVIC->ICER[0]); ++i) {
    NVIC->ICER[i] = 0xFFFFFFFFu;
    NVIC->ICPR[i] = 0xFFFFFFFFu;
  }

  /* Return clocks to reset state (HSI16), as the bootloader expects. */
  HAL_RCC_DeInit();
  HAL_DeInit();

  /* HAL_DeInit resets the GPIO ports; light STAT (PA5) again and leave it
   * on through the jump so DFU mode is visible on the board. */
  RCC->AHB2ENR |= RCC_AHB2ENR_GPIOAEN;
  (void)RCC->AHB2ENR;
  GPIOA->MODER = (GPIOA->MODER & ~(3u << (5 * 2))) | (1u << (5 * 2));
  GPIOA->BSRR = 1u << 5;

  /* Map system memory at 0x00000000 and jump to its reset handler. */
  __HAL_RCC_SYSCFG_CLK_ENABLE();
  __HAL_SYSCFG_REMAPMEMORY_SYSTEMFLASH();

  const uint32_t sp = *reinterpret_cast<volatile uint32_t *>(kSystemMemory);
  const uint32_t pc = *reinterpret_cast<volatile uint32_t *>(kSystemMemory + 4u);
  __set_MSP(sp);
  /* All NVIC sources are disabled; the ROM loader expects PRIMASK clear. */
  __enable_irq();
  reinterpret_cast<void (*)()>(pc)();
  for (;;) {
  }
}
