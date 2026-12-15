# Turntable Procurement Recommendation

Status: SELECTED FOR POLYCAMERA V7 MODE A - quotation, drawing release, safety review, and acceptance remain open
Source access date: 2026-12-15
Application: PolyCamera v7 Mode A, horizontal sample rotation through eight 45 deg absolute-angle stations

## Scope

PolyCamera v7 formally adds automated specimen indexing to Mode A. The camera remains fixed at `theta=45 deg, phi=45 deg`; one stationary DoFP exposure is acquired at each of eight specimen poses. The assembled-system acceptance requirement is a maximum absolute error of `0.05 deg` at every commanded 45 deg station.

This scope change does not claim full-360 reconstruction or complete-object fusion. Mode B remains the unchanged v6 reference, and all v6 CAD and evidence remain frozen. The v7 authority is `../cad/polycamera_concept_v7_manifest.json`; the current custom mechanics are modular concept geometry, not fabrication drawings.

## Decision

The selected package is the integrated Zaber `X-RST120AK-DE50`, controlled by a PC through `X-USBDC`. Its published unidirectional accuracy is `0.01 deg`, which provides catalog margin against the `0.05 deg` system requirement. Selection is not production acceptance: the complete loaded assembly must still pass the metrology plan in `integration_and_acceptance.md`.

Use `RST120AK-DE50T10A + X-MCC1` only if controller-local electrical trigger outputs become mandatory. That branch is not selected because the baseline has the PC wait for motion completion and settling, then trigger the camera through the LUCID SDK.

`DGM130R-AZAK + AZD-KD` is retained as historical comparison only. Its published `0.05 deg` angular transmission accuracy equals the system limit and leaves no allowance for fixture error, metrology uncertainty, temperature, or assembly effects.

Do not select `X-RST120AK-E03` for v7. Its repeatability is better than `0.005 deg`, but its published unidirectional accuracy is `0.16 deg`.

Ranked result:

| Rank | Package | Use case | Decision |
| --- | --- | --- | --- |
| 1 | `X-RST120AK-DE50` + `X-USBDC` + `PS12S-24V30` | v7 absolute-angle indexing with PC-owned triggering | Selected; obtain mainland quotation and close release gates |
| 2 | `RST120AK-DE50T10A` + `X-MCC1` | Absolute accuracy plus controller-local I/O | Conditional alternative; not selected |
| 3 | `DGM130R-AZAK` + `AZD-KD` | Historical 45 deg indexing study | Rejected for the v7 absolute-error branch |
| 4 | `X-RST120AK-E03` | Repeatability-only automation | Rejected for the v7 absolute-error branch |
| 5 | Fixed plate plus repeatable fixture | Frozen v6 Mode A reference | Historical reference only |

The package BOMs are:

- [`../bom/turntable_oriental_dgm130r.csv`](../bom/turntable_oriental_dgm130r.csv)
- [`../bom/turntable_zaber_e03.csv`](../bom/turntable_zaber_e03.csv)
- [`../bom/turntable_zaber_de50.csv`](../bom/turntable_zaber_de50.csv)
- [`../bom/turntable_zaber_de50_io.csv`](../bom/turntable_zaber_de50_io.csv)

Wiring, sequencing, power, and acceptance details are in [`integration_and_acceptance.md`](integration_and_acceptance.md). Copy-ready mainland RFQs are in [`rfq_zh-CN.md`](rfq_zh-CN.md).

### Configuration control

`../bom/turntable_zaber_de50.csv` is the selected package BOM. `bom_draft_v1.csv`, the neighboring `azd_kd_*_v1.csv`, `dgm130r_interfaces_v1.svg`, `dgm130r_mounting_coordinates_v1.csv`, and `load_check_v1.json` are frozen historical DGM inputs. Do not load their parameters or machine parts from them.

## Requirements

| Requirement | Design value | Interpretation |
| --- | ---: | --- |
| Usable sample table | 160 mm concept plate | Final usable area depends on the released fixture and swept envelope |
| Sample envelope | 120 mm diameter x 80 mm high | Fixture and swept envelope still require release |
| Sample mass | Less than 5 kg, provisional | Calculations use 5 kg |
| Mounting | Horizontal table | Rotation axis is vertical |
| Index increment | 45 deg | Eight stations per revolution |
| Index repeatability | Record during acceptance | Published DE50 repeatability is less than 0.005 deg; absolute error is the governing system criterion |
| Axial and radial runout | At most 0.05 mm | Verify on the assembled custom plate |
| Absolute angle error | At most 0.05 deg | Maximum assembled-system error at every 45 deg station, including the declared uncertainty guard band |
| Control | PC-owned | Baseline is PC through `X-USBDC`; external PLC and controller-local I/O are unselected alternatives |
| Camera trigger | LUCID SDK software trigger | Baseline is PC-owned; Line0 electrical limits are gates only if an optional hardware-trigger branch is approved |

Repeatability, lost motion, backlash, resolution, and absolute accuracy are different specifications. They must not be substituted for one another.

## Technical Comparison

The values below are part-specific. Generic series headlines on vendor pages can describe larger family members and are not used for load sizing.

| Characteristic | Oriental `DGM130R-AZAK` | Zaber `X-RST120AK-E03` | Zaber `X-RST120AK-DE50` |
| --- | ---: | ---: | ---: |
| Controller | External `AZD-KD` | Built in | Built in |
| Encoder | AZ absolute mechanical encoder | 200 CPR incremental motor encoder | Direct-reading optical encoder, 0.2 arcsec/count |
| Aperture | 62 mm | 50.8 mm H7 | 50.8 mm H7 |
| Published repeatability | +/-15 arcsec, about +/-0.00417 deg | Less than 0.005 deg | Less than 0.005 deg |
| Published angle accuracy | 3 arcmin angular transmission accuracy, 0.05 deg | 0.16 deg unidirectional | 0.01 deg unidirectional |
| Lost motion or backlash | 2 arcmin lost motion, about 0.033 deg | Less than 0.05 deg backlash | Less than 0.005 deg backlash |
| Axial error/runout | 0.015 mm output surface runout | Less than 0.003 mm | Less than 0.003 mm |
| Radial error/runout | 0.015 mm inner/outer diameter runout | +/-0.003 mm | +/-0.003 mm |
| Table parallelism or tilt | 0.03 mm parallelism | +/-0.0014 deg tilt error motion | +/-0.0014 deg tilt error motion |
| Maximum speed | 900 deg/s | 24 deg/s | 24 deg/s |
| Maximum/continuous torque | 12 N m permissible | 10 N m | 10 N m |
| Centered axial load | 2000 N | 500 N | 500 N |
| Maximum tilt moment | 160 N m | 20 N m | 20 N m |
| Maximum angular momentum | Not published in reviewed source | 0.4 kg m2/s | 0.4 kg m2/s |
| Stage weight | Confirm in RFQ | 2.6 kg | 2.6 kg |
| Approximate installed stage envelope | 130 x 130 mm plan, 109 mm behind output face | 210.1 x 144.5 x 50 mm | 210.1 x 144.5 x 50 mm |
| Native table/top diameter | 114 mm output ring | 120 mm | 120 mm |
| Current public motion subtotal | USD 2977 before power/communications | USD 5264 | USD 6872 |

The DGM's `0.05 deg` angular transmission accuracy is exactly equal to the v7 absolute-angle limit. It has no published margin for fixture, calibration, test-method, or temperature differences and is therefore not selected. The E03 is also ineligible because its published unidirectional accuracy is `0.16 deg`.

## Historical Load Model And V7 Release Gap

`load_check_v1.json` is a historical DGM comparison: a 6061-class aluminum adapter 150 mm diameter by 12 mm thick with a 62 mm aperture, a separate conservative 1 kg fixture represented as a solid 150 mm disk, and a 5 kg sample. It does not release the selected DE50 stack.

Before fabrication or production use, create a DE50-specific calculation using the v7 160 mm load plate, final fixture mass, 5 kg sample, 60 mm CG offset, stage inertia, commanded acceleration, cable load, and measured settling behavior. The capacity comparison below is screening evidence only.

| Quantity | Calculation result |
| --- | ---: |
| Adapter mass | 0.475 kg |
| Adapter polar inertia | 0.001563 kg m2 |
| Fixture mass / inertia | 1.0 kg / 0.002813 kg m2 |
| Centered 120 x 80 mm, 5 kg sample inertia | 0.008667 kg m2 |
| Centered total inertia including DGM table | 0.027780 kg m2 |
| Eccentric total inertia at 60 mm sample offset | 0.045780 kg m2 |
| External axial load | 63.50 N |
| Worst-case moment with sample CG 60 mm off axis | 2.94 N m |
| Inertial torque at 720 deg/s2 | 0.575 N m |
| Inertial torque at 1800 deg/s2 | 1.438 N m |

| Capacity margin | DGM130R | Either Zaber variant |
| --- | ---: | ---: |
| Axial load | 31.5x | 7.9x |
| Tilt moment | 54.4x | 6.8x |
| Torque at 1800 deg/s2 | 8.3x | Recalculate with Zaber inertia/acceleration |

These margins do not replace acceleration sizing. Freeze the DE50 acceleration profile after a loaded move-and-settle test. The historical DGM's 900 deg/s figure is not a v7 operating target.

The historical DGM profile used 180 deg/s and 720 deg/s2. The ideal constant-speed time for 45 deg is 1.875 s at the Zaber 24 deg/s maximum. Neither value is a cycle-time commitment; freeze acceleration and settling only after loaded testing.

Operate the index sequence in one direction where possible: 0, 45, 90, 135, 180, 225, 270, and 315 deg, followed by the validated wrap procedure. This reduces reversal sensitivity. Acceptance testing must still include both approach directions if bidirectional operation is required.

## Mechanical Integration

### Common top plate

The v7 concept currently uses the following preliminary, not-for-machining geometry:

- Material: 6061-T6 aluminum or locally available equivalent with material certificate.
- Finished diameter and thickness: 160 x 12 mm; re-size only through controlled design review.
- Face flatness and mounting-face parallelism target: 0.02 mm or better.
- Assembled axial and radial TIR acceptance: 0.05 mm maximum.
- Retain the concept's three 6 mm locator pins on 68 mm radius only after the sample fixture is reviewed.
- Mask precision locating faces if the plate is black anodized.
- Maintain the top surface at the current world Z coordinate so the measurement center remains 40 mm above the stage.
- Produce a package-specific native CAD drawing before machining. Do not machine from this report.

The 160 mm plate is the v7 concept baseline. Its fixture interface, swept sample clearance, flatness, material, locating strategy, and fastener engagement remain drawing-release gates.

### Historical DGM adapter and pedestal

The official DGM130 drawing shows:

- Six M5 load holes at 60 deg intervals on a 104 mm pitch circle, 8 mm effective thread depth.
- Recommended M5 tightening torque of 3.5 N m.
- Two 5 mm load-positioning pin holes, 6 mm deep.
- Four 9 mm through base holes on the 110 mm square frame pattern.
- 62 mm through aperture, about 114 mm output ring, and 130 mm square frame.
- About 109 mm from the output face to the back of the vertical motor package.

The official raster dimension drawing identifies the 104 mm pitch circle; the nearby 73.5 mm value is a projected reference dimension and is not the pitch-circle diameter. Confirm the 104 mm pitch circle and all pin coordinates against native vendor CAD before releasing the plate. Secure positioning pins in the load plate rather than driving them into the actuator bearing.

The current concept stack is 104 mm from sample-table top to the bottom of the base (`12 + 24 + 58 + 10 mm`). A 12 mm top plate plus the DGM's approximately 109 mm rear depth requires about 121 mm. The actuator therefore extends roughly 17 mm below the present concept base before connector and cable clearance is added.

Replace the solid 90 mm square pedestal with an open-frame or four-standoff support. Do not create an approximately 80 mm motor relief hole in the existing 90 mm pedestal, because the remaining walls would be inadequate. Update the next CAD revision with the actuator, motor, connectors, service access, and strain relief, then rerun interference checks.

The `AZD-KD` is a separate cabinet component. Obtain its native CAD, preserve the manual's installation clearances, and route motor, encoder, RS-485, and optional I/O wiring separately from mains and noisy loads.

### Zaber adapter and base

The official X-RST120 drawing shows:

- 50.8 mm H7 aperture and 120 mm rotating top.
- Eight M6 x 1 top holes, 6 mm deep: four on a 50 mm grid and four on a 75 mm grid.
- Twelve M2.5 x 0.45 top holes: six each on 75 mm and 100 mm pitch circles.
- Four base mounting holes for M6 screws.
- Overall envelope approximately 210.1 x 144.5 x 50 mm.

The v7 concept uses four M6 table fasteners, a 160 x 12 mm load plate, and a 220 x 300 x 18 mm open-center base adapter. The official stage table top is at world `z=-52 mm`, the load-plate top remains at `z=-40 mm`, and the base-adapter top is at `z=-102 mm`. Calculate final screw lengths from released counterbores and keep engagement within the documented 6 mm table-hole depth. The official 210.1 x 144.5 x 50 mm stage envelope is present in the v7 assembly; connector access, cable bend radius, and strain relief still require physical validation.

## Control And Trigger Decision

For the selected integrated Zaber baseline, use the PC as motion and trigger-sequence owner. Connect through `X-USBDC`, wait for a successful move reply, `IDLE`, no warning, and the validated settling interval, then request exactly one frame through the LUCID SDK with the matching sequence ID.

The following DGM sequence is retained only as historical reference:

- Store the eight 45 deg positions in `AZD-KD` operation data.
- Connect a Moxa `UPort 1130I` to CN6 or CN7 and use two-wire Modbus RTU.
- Poll `READY`, `MOVE`, `IN-POS`, alarm state, and actual position; do not infer completion from elapsed time alone.
- Require stable completion, then wait a measured settling interval before requesting an image.
- Use the LUCID SDK/software trigger first. Add the driver DOUT or PLC hardware-trigger path only after the exact camera GPIO interface is known and startup/reset false-trigger cases pass testing.

The mini-B USB connector on `AZD-KD` is for MEXE02 setup and monitoring, not the normal Modbus runtime transport. CN6/CN7 are EIA-485 connectors, not Ethernet ports.

`IN-POS` is only a state signal. Its range parameter cannot prove either 0.05 deg repeatability or 0.05 deg absolute accuracy. Those values require external metrology in the assembled system.

The integrated `X-RST120AK-DE50` has no native discrete I/O. If an electrical output must be generated inside the motion controller, reopen the architecture decision and evaluate `RST120AK-DE50T10A + X-MCC1`; do not silently substitute it into the selected BOM.

If an optional hardware-trigger branch is approved, use a 10 ms pulse only as a commissioning value, not as a claimed LUCID minimum. The reviewed public LUCID note does not state the exact project's Line0 voltage/current thresholds or minimum pulse width. Do not release a direct or isolated interface until those values are confirmed for the purchased camera order code.

The approximately 61 us trigger latency and typically less than 100 ns jitter published by LUCID apply to a measured `PHX050S-PC (IMX250MZR)` with `Trigger Latency = One Line`. They are not a guarantee for an unidentified PHX050S/PHX050S1 configuration.

## Reference Pricing

Prices are public North American web references accessed on 2026-12-06. They are not mainland-China quotations, landed costs, or purchase authorizations.

| Package item | Public reference price |
| --- | ---: |
| `DGM130R-AZAK` | USD 2393 |
| `AZD-KD` | USD 534 |
| `CC010VZF2-M` motor cable, 1 m | USD 21 |
| `CC010VNF-E2` encoder cable, 1 m | USD 29 |
| Oriental known motion subtotal | USD 2977 |
| `X-RST120AK-E03` | USD 5168 |
| `X-RST120AK-DE50` | USD 6776 |
| `X-USBDC` | USD 46 |
| `PS12S-24V30` | USD 50 |
| Zaber E03 known-item subtotal | USD 5264 |
| Zaber DE50 known-item subtotal | USD 6872 |
| `RST120AK-DE50T10A + X-MCC1` local-I/O system | USD 7240 |

The Oriental subtotal uses current individual component listings. The legacy combined `DGM130R-AZAK / AZD-KD` listing is USD 2927 before the USD 50 cable set but is categorized as legacy/discontinued, so it is not the procurement baseline.

All subtotals exclude the Moxa adapter where applicable, camera cable, trigger interface, DGM 24 V supply, safety components, mains protection, enclosure, custom mechanics, freight, insurance, duty, and mainland VAT.

Zaber lists 1-5 day North American lead time for both stages and warns of holiday delays through 2027-01-04. Oriental's US page marks the actuator available to ship but directs users to the local sales office. Neither statement establishes mainland stock.

## Purchase And Release Gates

| Gate | Required closure |
| --- | --- |
| G1 - scope and stage selection | Closed for concept design: v7 requires maximum absolute station error <=0.05 deg and selects `X-RST120AK-DE50` |
| G2 - commercial | Receive a dated mainland quote for the exact stage, `X-USBDC`, supply, cord, VAT, stock, lead time, warranty, and Incoterm |
| G3 - machining release | Release native drawings for the 160 mm load plate, 220 x 300 x 18 mm adapter, holes, tolerances, materials, torque, and screw engagement |
| G4 - load and service | Complete DE50-specific inertia/acceleration sizing and validate fixture sweep, connectors, cable bend radius, strain relief, and loaded settling |
| G5 - camera identity | Record exact camera order code, serial, sensor, firmware, and GPIO manual revision |
| G6 - trigger interface | Baseline SDK triggering passes sequence tests; any Line0 branch requires LUCID electrical confirmation and bench validation |
| G7 - electrical safety | Qualified controls engineer approves PE, branch protection, power removal, E-stop, guarding, and enclosure design |
| G8 - acceptance | Complete loaded runout, guarded absolute-angle, trigger, power-cycle, and endurance tests in `integration_and_acceptance.md` |

## Mainland Procurement

Request an official mainland quote rather than converting the web prices.

- Zaber listed distributor: Onset Electro-Optics (Suzhou), Room 1702, No. 28 Laodong Road, Suzhou 215004, China; `+86-512-6866-7233`; `sales@onset-eo.com`; <https://www.onset-eo.com/contact/>

Oriental Motor China remains listed in the historical comparison records only; do not request the DGM package unless the v7 stage decision is formally reopened.

The RFQ must request exact suffixes, China stock, committed ship date, RMB price with VAT, freight, warranty, return restrictions, certificates, current manuals/CAD, and written technical confirmations. See [`rfq_zh-CN.md`](rfq_zh-CN.md).

## Source Register

Official product and price pages:

- DGM130R-AZAK: <https://catalog.orientalmotor.com/item/egories-shop-online-components-actuator-components/dgii-az-closed-loop-absolute-rotary-actuators/dgm130r-azak>
- AZD-KD: <https://catalog.orientalmotor.com/item/azd-closed-loop-absolute-type-drivers-dc/azd-absolute-stepper-driver-stored-data-dc/azd-kd>
- AZD-KD operating manual `HM-60315-7E`: <https://www.orientalmotor.com/products/pdfs/opmanuals/HM-60315-7E.pdf>
- DC cable set: <https://catalog.orientalmotor.com/item/egories-shop-online-accessories-peripherals-cables/tion-cables-dc-input-cable-type-standard-azm4-azm6/cc010vzf2-m-cc010vnf-e2>
- Moxa UPort 1100 series: <https://www.moxa.com.cn/products/industrial-edge-connectivity/usb-to-serial-converters-usb-hubs/usb-to-serial-converters/uport-1100-series>
- X-RST120AK-E03: <https://www.zaber.com/products/rotary-stages/X-RST-E?part=X-RST120AK-E03>
- X-RST120AK-DE50: <https://www.zaber.com/products/rotary-stages/X-RST-DE?part=X-RST120AK-DE50>
- X-USBDC: <https://www.zaber.com/products/accessories/X-USBDC>
- PS12S: <https://www.zaber.com/products/accessories/PS12S>
- Zaber connection guide: <https://www.zaber.com/connection-guide>
- Zaber ASCII protocol: <https://www.zaber.com/protocol-manual?protocol=ASCII>
- LUCID GPIO application note: <https://thinklucid.com/using-gpio-on-lucid-cameras/>

Reviewed official files and SHA-256 values:

| Document | SHA-256 |
| --- | --- |
| Oriental DGII catalog `L-149` | `5533FDA5E9D28D8740EC8F871EF0CF39A7B9C999AB474052EBE646BFD5143700` |
| Oriental DGII operating manual `HL-80002-14E` | `7869C02E1B2D24084AEFD61C01632472E6487ABF66E7D65793AF812838BB8ECC` |
| Oriental DGII function setting `HL-80019-3E` | `8CC19F536C71A5B6EB7FFF5060D71AA7A4A4B554733C819C26A61254F9E5CD9F` |
| Oriental AZ AC-driver alternative manual `HM-60314-11E` | `7FAFF35C5AF028D0A4610831D29A2D86D9258AB76AA748863036F1FA30534DDF` |
| Oriental AZ function manual `HM-60262-12E` | `3BD551493E591072A55F41D3E7E3EECA6D9D7FC3DF4222CBFCD86DB40FCF4B9B` |
| Zaber E03 datasheet | `E84C05E405CA9842C19A73E0BA50A13C2B48883AEA4606910E5BB1FCFAAA7201` |
| Zaber DE50 datasheet | `270E712165A33EA8AA5B6A9E0F530349D2659ADF36A71FE57FA390612F76AF17` |
| Omron CP2E W613 manual | `443BC368C1AA1F73049FC18095D3D7A5EEB36200E1D242D3031EEF2CB47515C2` |
| Phoenix Contact 2980636 datasheet | `1E336F512C0E50CB5C28751A197109216095DF850CC32F062600D3B62B5FB194` |

Manufacturer specifications remain authoritative. Recheck revisions and hashes when a quote is converted into a purchase order.
