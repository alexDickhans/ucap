#pragma once

/*
 * Enter the STM32G4 ROM bootloader (USB DFU) from running firmware, so the
 * board can be reflashed over USB without the BOOT0 (PB8) jumper.
 *
 * Send the single byte 'B' on the USB CDC port; bootloader_poll_serial()
 * (called from loop()) then disconnects USB and jumps to system memory.
 * The board re-enumerates as 0483:df11 and dfu-util can flash it. The STAT
 * LED stays solid while the board sits in DFU.
 */
void bootloader_poll_serial();
/* For firmware with its own serial parser: jumps if c == 'B'. */
void bootloader_check_byte(int c);
void bootloader_jump();
