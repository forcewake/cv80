# CV80 print protocol

The Mac opens the Bluetooth Classic Serial Port Profile on a paired CV80. It discovers the RFCOMM channel through SDP service UUID `00001101-0000-1000-8000-00805F9B34FB`. Pairing can require a one-second press of the printer's power button. [Huawei CV80 user guide](https://fcc.report/FCC-ID/QISCV80/4048079.pdf)

The exchange below was reconstructed from the normal photo-print path in Huawei Printer for Android 1.0.0.127. A CV80 reporting MCU `00.73.00` completed physical prints from the Mac client. Earlier firmware branches have simulator coverage. The test suite includes wire examples checked against the Android request serializer. [Protocol tests](../tests/test_protocol.py)

## Framing

All multibyte integers are little-endian. The length field counts the entire frame. A request starts with ASCII `Ab`, a 16-bit length, an 8-bit group and an 8-bit opcode. Reply and event headers add a result byte at offset 6. The payload starts at offset 7. The parser accepts `aB` and `Ab` on incoming frames and recognizes events by group `EE`. An event can arrive before the command reply.

For example, the read-only status request is `41 62 06 00 06 00`. On success, the first three payload bytes in the reply give device state, print state and charging state.

## Sending one photo

The gallery path uses a JPEG of at most 1,153,433 bytes. The Mac prepares a 1056 × 1664 portrait or a 1664 × 1056 landscape image.

| Command (hex) | Request payload and result |
| --- | --- |
| `05/00` | Exchange client information and read the MCU version. The three MCU version bytes follow a length-prefixed product-version string in the reply. |
| `06/F0`, `06/00`, `06/01` | Starting at MCU `00.42.00`, poll readiness. Read printer state and battery level before clearing the image buffer. |
| `06/03` | On MCU `00.73.00`, a 16-byte response includes the last image index at payload offsets 8–9. Increment this little-endian value for the new upload. |
| `04/01` | Clear the previous image buffer. |
| `07/00` | Send JPEG length (32 bits), image index (16 bits), zero (16 bits) and starting offset (32 bits, zero for a new transfer). Wait for the ready response. |
| `08/00` | Each chunk carries a final-chunk flag (one byte), image index (16 bits), chunk length (16 bits) and up to 979 JPEG bytes. Before MCU `00.1B.00`, wait for every chunk reply. From that version, stream the chunks and wait for the final reply. |
| `08/01` | Send mode zero (one byte), image index (16 bits), digest length (16 bits) and the 32 raw SHA-256 bytes of the entire JPEG. Wait for the command reply and the matching `EE/00` verification event. |
| `04/00` | After verification succeeds and the battery level permits printing, send the image index (16 bits) once. A successful matching `EE/01` event confirms completion. |

Both `EE/00` and `EE/01` contain the image index in the first two payload bytes. A result of zero means success. A timeout after sending `04/00` leaves the physical outcome unknown. Check the printer before submitting another copy.

The `06/03` observation came from consecutive upload sessions with both transfer lengths at zero and retained indices advancing from 2 to 3. This sequence can advance before a sheet prints. A separate read-only command, `06/04`, returns the lifetime printed-sheet count as a 32-bit value. The implementation scopes the retained-index behavior to the observed MCU version. [Driver implementation](../cv80_protocol.py)

## Optional telemetry and receipts

On MCU `00.73.00`, `status --details` also requests `06/02` (signed byte, temperature in °C), `06/04` (unsigned 32-bit little-endian lifetime sheet count) and `06/05` (a signed paper-type code). The paper-type code carries no pack identity or remaining-sheet count. On other MCU versions the client returns null for these fields and explains why in `unavailable`. The basic battery value is a device level. [Status implementation](../cv80_protocol.py)

The Mac writes a local receipt before connection and records the submitting stage before writing `04/00`. If the process exits or the connection drops after submission, the receipt can have the outcome `unknown`. Inspect the physical result before another submission. With `print --measure`, a confirmed print triggers one extra read of the available telemetry. The print outcome stays confirmed if this optional read fails. [Receipt implementation](../cv80_jobs.py)

## Blue card and paper feed on MCU 00.73.00

Two jobs returned `EE/01` with result −24 (invalid paper) when only a blue card came out. In a separate cleaning pass with only the original Huawei card loaded, the operator saw the card exit completely. The print job then returned −25 (paper feed error), the next status read returned −20 (out of paper), and the sheet counter stayed at 219. The observed exchange used the ordinary print path. The physical observation confirmed the card's exit. A negative result alone cannot establish which sheet moved.

During the same run, several RFCOMM open timeouts occurred before upload or submission. Closing the Mac's connection to that printer and reconnecting allowed a later job to complete. Check the receipt stage and physical output before retrying any interrupted submission. [Print observations and counters](../examples/paper-calibration/observations.md)
