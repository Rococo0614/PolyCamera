# Turntable Integration And Acceptance

Status: ACTIVE V7 DESIGN INPUT - selected Zaber package; production release requires all acceptance gates
Applies to: PolyCamera v7 Mode A with integrated `X-RST120AK-DE50`
Related decision: [`README.md`](README.md)

PolyCamera v7 Mode A keeps the camera fixed and indexes the specimen through eight 45 deg poses. The deployment candidate acquires one stationary DoFP exposure after each accepted move and settling interval. Calibration and algorithm-selection protocols may request multiple light states at a pose, but that cardinality is not frozen. Mode B remains the unchanged v6 reference.

The baseline is `X-RST120AK-DE50` plus `X-USBDC`, with a PC controlling motion through the Zaber ASCII protocol or supported Motion Library and triggering through the LUCID SDK. The neighboring `azd_kd_*_v1.csv` files are frozen historical DGM drafts and must not be loaded into the selected system.

## Safety Boundary

This document defines functional control and test intent. It is not a machinery-safety design. A qualified controls engineer must select and validate branch protection, protective earth, power removal, E-stop, guarding, wire sizes, enclosure ratings, and applicable Chinese electrical compliance.

Do not use a PC command, Modbus state, normal driver I/O, or standard PLC output as the only personnel-safety function. Implement approved power removal and verify the final stop category for the machine.

## Common Control Topology

```text
PC -- USB / X-USBDC / Zaber protocol ----------> X-RST120AK-DE50
 |
 | GigE/PoE and LUCID SDK software trigger
 v
LUCID camera
 |
 | abstract light-state request; transport and controller TBD
 v
Ring-light / TSPOT4 controllers
```

The PC is the baseline logical orchestrator and motion/trigger arbiter. The Zaber stage retains its own closed-loop motion controller; the PC is not replacing the servo controller. No dedicated master-control board is selected. A PLC, MCU, FPGA, or trigger controller is considered only after simulation and measured timing show that the PC path or vendor light interfaces cannot meet the algorithm budget. The machine-readable contract is `../control/acquisition_contract_v1.json`.

Turntable pose, illumination state, and camera profile are independent axes. The executor must receive an explicit ordered step containing all three IDs; it must not infer a light state from a station or treat the eight poses as same-view illumination frames. A camera trigger is permitted only when all of these are true:

- The requested index has a matching sequence ID.
- No turntable or safety alarm is active.
- Motion completion has been observed through the package-specific interface.
- The validated settling interval has elapsed without motion becoming active again.
- The requested light state is confirmed and the validated light-settling interval has elapsed.
- The camera is armed and the preceding frame has been accounted for.

Record commanded angle, controller-reported angle, turntable station ID, motion sequence ID, trigger sequence ID, frame ID, host timestamps, camera timestamp, homing cycle ID, approach direction, and warning/alarm state together. This binding is required to prevent an image from being assigned to the wrong specimen orientation.

## Station Contract

The release record must define the physical fixture zero before data collection. With world `+Z` as the rotation axis, positive rotation follows the right-hand rule used in `../coordinate_convention.md`.

| Station ID | Commanded angle |
| --- | ---: |
| `TT00` | 0 deg |
| `TT01` | 45 deg |
| `TT02` | 90 deg |
| `TT03` | 135 deg |
| `TT04` | 180 deg |
| `TT05` | 225 deg |
| `TT06` | 270 deg |
| `TT07` | 315 deg |

Use monotonic positive indexing in production where practical, followed by a separately validated wrap move to `TT00`. Record commanded, controller-reported, and external-metrology angles as distinct values. Home after startup unless the exact purchased configuration is proven to retain an accepted absolute reference through power cycles.

## Optional PLC And Trigger Hardware

Candidate production PLC: `CP2E-N14DT-D`, 24 VDC, sinking transistor outputs. It is not included in the minimum PC-controlled BOM and requires a separate controls release.

Relevant output limits from Omron W613:

- 4.5 to 30 VDC.
- 0.3 A per output, 0.9 A per common, and 1.5 A per unit.
- 1 mA minimum load.
- At most 0.1 mA leakage.
- `CIO 100.00` and `CIO 100.01` have at most 0.1 ms ON/OFF response and at most 0.6 V residual voltage.

Previously considered trigger interface: Phoenix Contact `PLC-OSC-24DC/48DC/500/W`, order number `2980636`.

- 24 VDC input, typically 3 mA.
- Typical 0.03 ms response and 0.15 ms turn-off.
- Floating electronic PDT output, 3 to 48 VDC.
- The current manufacturer data specifies a non-zero minimum output load that depends on the selected output path.
- Less than 1.2 V drop at maximum rated current.
- It is an electronic output, not a mechanical dry contact.

The PLC output can drive the module input, but the module output cannot be approved until the exact LUCID input circuit is known and shown to satisfy the applicable minimum-load and voltage-drop limits. It is therefore not a released BOM item.

### Proposed trigger wiring

Control side for a sinking PLC output:

```text
+24 VDC ---------------- relay A1
relay A2 --------------- CP2E CIO 100.00
CP2E output common ----- 0 VDC
```

Camera side after LUCID confirms `VTRIG`:

```text
VTRIG+ ---- relay normally-open electronic path ---- Phoenix pin 8, OPTO IN / Line0
VTRIG0 ---------------------------------------------- Phoenix pin 6, OPTO GND
```

Observe the polarity markings for the relay's protected electronic output. Use a bench supply with current limiting for first power-up. Do not assume that camera pin 1 `VAUX` defines the Line0 input voltage; pin 1 is the camera's 12 to 24 V auxiliary power input and is a separate function.

Configure the camera for:

- `TriggerSelector = FrameStart`.
- `TriggerSource = Line0`.
- Rising-edge activation unless the exact camera manual requires otherwise.
- `TriggerMode = On`.
- Fixed exposure during timing validation.
- `Trigger Latency = One Line` only if supported by the purchased camera and firmware.

Use a 10 ms trigger pulse for commissioning. It is a system design value, not a claimed manufacturer minimum. LUCID must confirm the allowable voltage, current, polarity, off-state leakage, and minimum high/low times for the exact order code.

Optional exposure feedback uses camera pin 7, `OPTO OUT / Line1`, configured as `ExposureActive`. Design its pull-up and PLC input interface from the exact camera output manual; do not connect it directly based only on the public application-note example.

## Historical Oriental DGM Alternative

### Functional architecture

```text
PC -- USB mini-B / MEXE02 ----------------------> AZD-KD setup only
PC -- USB / Moxa UPort 1130I / Modbus RTU -----> AZD-KD runtime control
PC <---------------- status and position -------- AZD-KD
PC -- GigE / LUCID SDK -------------------------> camera software trigger
AZD-KD -- motor/encoder ------------------------> DGM130R-AZAK
AZD-KD -- optional DOUT / verified interface ---> LUCID Line0
```

Store the following absolute operation data in the driver after the mechanical zero is established: 0, 45, 90, 135, 180, 225, 270, and 315 deg. Use monotonic positive indexing where practical to reduce reversal sensitivity.

### Physical I/O option

`AZD-KD` provides six assignable CN4 open-collector outputs. They are rated for 12 to 24 VDC, 10 mA maximum, with up to 3 V saturation; they are not dry contacts or push-pull TTL outputs. The factory functions include `IN-POS`, `READY`, `MOVE`, and `ALM-B`.

The draft `azd_kd_trigger_parameters_v1.csv` generates a pulse from driver state. Treat that only as a bench-test candidate: `IN-POS` and `READY` can also change during startup, reset, excitation recovery, and configuration. The camera must be armed only for an active sequence, and testing must demonstrate zero false exposures in every recovery case.

If a PLC is later required, release a separate CN4 terminal drawing using the exact DC-driver connector and live MEXE02 assignments. Do not reuse the `AZD-CD` CN5 pinout or AC-driver cable `CC24D010C-1`.

### RS-485

Use Moxa `UPort 1130I`, which supports two-wire RS-485, 2 kV isolation, a terminal-block adapter, and current Windows 11 drivers. Configure the driver and host for Modbus RTU.

AZD CN6/CN7 communication pins:

| Pin | Signal |
| ---: | --- |
| 2 | GND |
| 3 | TR+ |
| 6 | TR- |

Wire `TR+` to Moxa `Data+`, `TR-` to `Data-`, and GND to GND. Use shielded twisted pair, route it away from motor and mains cables, and terminate only the two physical ends of the bus. Set `SW1-2` ON for Modbus RTU, select address 1 through 31, and enable both AZD termination switches only when the driver is the last device.

CN6/CN7 use communication connectors but are not Ethernet ports. Label the custom breakout to prevent accidental network connection.

Set identical baud, parity, stop-bit, and address parameters at both ends. The driver supports 9600 through 230400 bps; 115200 bps is the working target. Cycle driver power after changing hardware switches and verify the live configuration before enabling motion.

### Motion and trigger sequence

1. `INIT`: Confirm the safety system is healthy, no driver alarm is active, the camera state is known, and the configuration revision matches.
2. `READY`: Require `READY = 1`, `MOVE = 0`, and no active trigger transaction.
3. `SELECT`: Write or select the requested stored operation data over Modbus and read it back.
4. `START`: Issue the runtime operation command with a new sequence ID.
5. `MOVE_WAIT`: Require `MOVE` to become active or `IN-POS` to clear within a timeout.
6. `COMPLETE_WAIT`: Require `MOVE = 0`, `READY = 1`, `IN-POS = 1`, no alarm, and actual position consistent with the requested station for a debounce interval.
7. `SETTLE`: Run a host-owned `T_SETTLE_VALIDATED` timer. Start commissioning at 100 ms and replace it with the measured accepted value.
8. `TRIGGER`: Request one software-triggered frame, or pulse a validated hardware output for `T_TRIGGER_VALIDATED`, initially 10 ms.
9. `FRAME_WAIT`: Require the expected frame or `ExposureActive` acknowledgement before accepting the station.
10. `NEXT`: Increment the sequence ID and move to the next station.
11. `FAULT`: Remove normal motion commands, inhibit trigger, retain diagnostic state, and require an explicit reset.

Set the `IN-POS` range as tightly as stable for operation and record the value. It is a controller-state threshold, not an external accuracy measurement. `DELAY-BSY` can be logged for diagnostics, but one host timer must remain the single owner of imaging settle time.

## Selected Zaber Baseline

### PC-owned path

```text
PC -- X-USBDC / Zaber ASCII or Motion Library --> X-RST120AK stage
PC -- GigE / LUCID SDK -------------------------> LUCID camera
```

The PC must not merely delay for an estimated move time. It must observe a successful move reply, wait for the device to report `IDLE`, reject any warning, enforce the validated settling interval, and then request exactly one frame with the matching sequence ID.

Home the stage after startup unless Zaber confirms and the acceptance test proves that the exact encoder configuration preserves a valid absolute reference through power cycles. A direct-reading encoder is not automatically a power-cycle absolute encoder.

The integrated `X-RST120AK-DE50` has no discrete electrical I/O. If the trigger must be generated locally by the motion controller, use the motor-only `RST120AK-DE50T10A` with `X-MCC1`. The controller supplies four isolated inputs and four isolated current-sinking outputs, but each output is limited to 3 mA; validate or buffer it for the exact camera/PLC input.

## Power Budget

### Historical Oriental 24 VDC rail

The `AZD-KD` manual requires at least 3.55 A for the DG130 without a brake. `NDR-120-24` is a 24 V, 5 A, 120 W candidate and leaves 1.45 A nominal margin before derating or auxiliary loads. It is not released because the driver manual requires reinforced insulation between the supply primary and secondary, while the reviewed public power-supply data does not state that classification explicitly. Obtain written evidence or select a supply that explicitly declares it.

Do not add a PLC, interface relays, or other cabinet loads to this supply without recalculating current, startup behavior, temperature derating, voltage drop, fusing, and fault behavior. The camera remains on its approved PoE path.

### Zaber 24 VDC rail

`X-RST120AK-E03` and `X-RST120AK-DE50` each publish a maximum current draw of 1.1 A at 24 to 48 VDC. The current product page displays `PS12S-24V30`, rated 24 V and 3 A, as the compatible supply; use that as the integrated-stage BOM baseline and reconfirm it in the RFQ. The motor-only/X-MCC branch uses the controller-specific supply listed in its BOM.

Keep the Zaber DC lead at or below the manufacturer's allowed length and use approved AC mains cords for the installation region.

The camera should remain on its approved PoE path unless the exact camera power architecture is deliberately changed. Do not add camera power to the control-rail calculation by assumption.

## Acceptance Plan

Record all instruments, calibration dates, environmental conditions, firmware, settings, source revisions, serial numbers, and raw results. Do not accept a vendor statement in place of the assembled-system tests.

### A. Receiving and document control

- Verify every full part-number suffix against the purchase order.
- Record serial numbers for actuator/stage, driver, PLC, camera, and trigger interface.
- Archive the exact manuals, native CAD, certificates, and SHA-256 values.
- Inspect shipping damage, connectors, aperture, table face, and included mating connectors.
- Confirm mainland warranty start date and return restrictions.

### B. Mechanical fit and safety

- Verify the top surface remains 40.0 mm below the measurement center.
- Check the full motion envelope, motor/controller protrusion, connector access, cable bend radii, and strain relief.
- For DGM, prove clearance below the 109 mm rear envelope and inspect the open pedestal under full load.
- For Zaber, prove clearance for the 210.1 x 144.5 mm plan envelope.
- Torque fasteners to the released drawing and witness-mark safety-critical joints.
- Verify protective earth continuity and independent safety power removal before automated motion.

### C. Runout

Instrumentation: calibrated 1 um or better indicator and rigid stand.

1. Measure native table axial and radial runout before adding the plate.
2. Install the released plate and fixture with production fasteners and torque.
3. Measure axial TIR near 60 mm radius and near the usable outer radius.
4. Measure radial TIR on a qualified cylindrical plate feature.
5. Repeat unloaded and with the 5 kg qualification load.

Pass criterion: assembled axial TIR at most 0.05 mm and radial TIR at most 0.05 mm at every tested condition.

### D. Angle performance

Instrumentation: calibrated autocollimator, polygon/encoder standard, or equivalent system with uncertainty no worse than 0.01 deg.

1. Warm the system for 30 minutes under normal control power.
2. Establish the released zero procedure.
3. Visit all eight stations for at least 10 complete revolutions using the production direction.
4. Repeat with alternating approach directions if reverse moves can occur in service.
5. Repeat after three complete power cycles and re-home operations.
6. Repeat with the 5 kg qualification load and worst approved CG offset.

Supporting repeatability criterion: peak-to-peak result at each station at most 0.05 deg, with no missed or false-complete move. Record the achieved value; passing repeatability alone does not satisfy v7.

Governing v7 pass criterion: at every commanded 45 deg station, `max(abs(measured error)) + U <= 0.05 deg`, where `U` is the predeclared expanded measurement uncertainty for the accepted metrology method. Apply this guard band to production-direction, reverse-approach, loaded, and power-cycle tests. The E03 is not eligible because its published accuracy is 0.16 deg.

### E. Settling and trigger timing

For the selected software-trigger baseline, capture host monotonic timestamps for move completion, settling release, SDK trigger request, frame receipt, and the camera timestamp/frame ID. Use the actual exposure and lighting configuration.

- Determine the shortest settling time for which angular motion and image registration remain inside acceptance limits.
- Add documented production margin and store the result as `T_SETTLE_VALIDATED`.
- Verify each accepted SDK request produces exactly one frame with the expected sequence ID and no stale buffered frame.
- Confirm no SDK trigger request is issued during motion, warning/alarm, safety-open, startup, shutdown, or communications timeout.
- Measure SDK-request-to-frame latency and jitter on the purchased camera and host configuration; do not substitute a public example from another order code.

If a hardware-trigger branch is later approved, additionally use an oscilloscope or logic analyzer on the host/controller command, trigger-interface output, and camera `ExposureActive`. Verify actual Line0 voltage, current, polarity, off-state level, and pulse timing; use 10 ms only as an initial commissioning pulse, and require exactly one accepted frame per pulse. These electrical tests are not gates for the selected SDK-only baseline.

### F. Endurance and data binding

Run at least 100 complete eight-station revolutions, producing at least 800 triggered frames under the qualification load.

Pass criteria:

- Zero dropped, duplicated, or out-of-order frame IDs.
- Zero motion or driver alarms.
- Zero triggers outside the accepted stationary window.
- Every frame maps to exactly one command sequence ID and station angle.
- Final runout and reference-angle checks remain within limits.
- Cable temperatures, driver temperature, and mechanical fasteners remain acceptable.

### G. Release record

The release record must identify the exact DE50 package and camera, state the external-metrology method and uncertainty guard band, list all non-default settings, include the approved electrical and machining drawings, and give the next calibration due date. Any change to plate, fixture, stage, controller parameters, camera firmware, trigger interface, station contract, or control timing requires impact review and potentially re-acceptance.
