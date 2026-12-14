# GD32E23x device headers

`include/` is copied from the user-supplied GigaDevice
GD32E23x_Firmware_Library_V2.6.0 package. Device and peripheral headers identify
themselves as V2.6.0, 2026-08-04. The changelog also labels the release section
2026-08-15; these are vendor metadata, not our import date.

The 22 headers are unmodified byte-for-byte copies: 19 peripheral headers,
`gd32e23x.h`, `system_gd32e23x.h`, and the Template `gd32e23x_libopt.h`.
The complete include set is retained because `gd32e23x_libopt.h` includes
every peripheral header, including peripherals not used by a particular board.

Keep the existing Klipper `lib/cmsis-core`. Do not add the vendor SystemInit,
startup, linker scripts, newlib support, or standard peripheral `.c` files to
the Klipper build. Runtime specialization belongs in `src/stm32`.

Original notices remain in every header; the accompanying vendor license is
`LICENSE-SLA-GD0001-version1.1.pdf`. Import provenance and SHA-256 hashes are in
the enclosing step5-sdk package's `manifest.json`.

This import was compile-checked against PR #7369 snapshot
9edd5a344080f6a0b77ef5e14a01fc9a260f9758. It does not by itself implement the
updated vendor clock/watchdog sequences or Creality bootloader integration.
