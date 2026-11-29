import CoreBluetooth
import Darwin
import Foundation
import IOBluetooth

let usage = """
Usage: swift platform/macos/spp.swift AA:BB:CC:DD:EE:FF
Connect to the standard Serial Port service on an already-paired device.
Wait for READY on stderr. Write commands on stdin and read replies on stdout.
Keep stdin open while waiting for replies. EOF closes the channel.
"""

func diagnostic(_ message: String) {
    FileHandle.standardError.write(Data((message + "\n").utf8))
}

func fail(_ message: String, _ code: Int32 = 1) -> Never {
    diagnostic(message)
    exit(code)
}

func addressKey(_ value: String) -> String? {
    let parts = value.uppercased().replacingOccurrences(of: "-", with: ":").components(separatedBy: ":")
    guard parts.count == 6, parts.allSatisfy({ $0.count == 2 && UInt8($0, radix: 16) != nil }) else { return nil }
    return parts.joined(separator: ":")
}

func awaitStatus(_ operation: String, seconds: Double, status: () -> IOReturn?) {
    let deadline = ProcessInfo.processInfo.systemUptime + seconds
    while status() == nil {
        guard ProcessInfo.processInfo.systemUptime < deadline else { fail("\(operation) timed out.") }
        _ = RunLoop.current.run(mode: .default, before: Date(timeIntervalSinceNow: 0.02))
    }
    if let error = status(), error != kIOReturnSuccess { fail("\(operation) failed (\(error)).") }
}

func serialChannelID(_ device: IOBluetoothDevice) -> BluetoothRFCOMMChannelID {
    let serialUUID = IOBluetoothSDPUUID(uuid16: 0x1101)!
    let records = device.services as? [IOBluetoothSDPServiceRecord] ?? []
    var channels = Set<BluetoothRFCOMMChannelID>()
    for record in records {
        // The same advertised class may arrive as a single UUID or an SDP sequence.
        let classList = record.getAttributeDataElement(0x0001)
        let classes = (classList?.getArrayValue() as? [IOBluetoothSDPDataElement]) ?? [classList].compactMap { $0 }
        guard classes.contains(where: { $0.getUUIDValue()?.isEqual(to: serialUUID) == true }) else { continue }
        var id: BluetoothRFCOMMChannelID = 0
        if record.getRFCOMMChannelID(&id) == kIOReturnSuccess && (1...30).contains(id) {
            channels.insert(id)
        }
    }
    guard channels.count == 1, let id = channels.first else {
        fail("Expected one RFCOMM channel advertising Serial Port (0x1101), found \(channels.sorted()).")
    }
    return id
}

final class Bridge: NSObject, IOBluetoothRFCOMMChannelDelegate {
    var connectionStatus: IOReturn?
    var queryStatus: IOReturn?
    var openStatus: IOReturn?
    var writeStatus: IOReturn?
    var closing = false

    @objc func connectionComplete(_ device: IOBluetoothDevice, status: IOReturn) {
        connectionStatus = status
    }

    @objc func sdpQueryComplete(_ device: IOBluetoothDevice, status: IOReturn) {
        queryStatus = status
    }

    func rfcommChannelOpenComplete(_ channel: IOBluetoothRFCOMMChannel!, status error: IOReturn) {
        openStatus = error
    }

    func rfcommChannelWriteComplete(_ channel: IOBluetoothRFCOMMChannel!, refcon: UnsafeMutableRawPointer!, status error: IOReturn) {
        writeStatus = error
    }

    func rfcommChannelClosed(_ channel: IOBluetoothRFCOMMChannel!) {
        if !closing { fail("Printer disconnected.") }
    }

    func rfcommChannelData(_ channel: IOBluetoothRFCOMMChannel!, data pointer: UnsafeMutableRawPointer!, length: Int) {
        guard let pointer, length > 0 else { return }
        do {
            try FileHandle.standardOutput.write(contentsOf: Data(bytes: pointer, count: length))
        } catch {
            fail("Could not forward printer response to stdout: \(error.localizedDescription)")
        }
    }

    func run(device: IOBluetoothDevice) {
        // Connecting first lets macOS populate services for a disconnected paired printer.
        if !device.isConnected() {
            let start = device.openConnection(self)
            if !device.isConnected() {
                guard start == kIOReturnSuccess else { fail("Bluetooth connection could not start (\(start)).") }
                awaitStatus("Bluetooth connection", seconds: 12) {
                    device.isConnected() ? kIOReturnSuccess : self.connectionStatus
                }
            }
        }
        // Resolve the advertised SPP class at session setup instead of guessing a channel.
        let query = device.performSDPQuery(self)
        guard query == kIOReturnSuccess else { fail("SDP query could not start (\(query)).") }
        awaitStatus("SDP query", seconds: 15) { self.queryStatus }

        let channelID = serialChannelID(device)
        var opened: IOBluetoothRFCOMMChannel?
        let openResult = device.openRFCOMMChannelAsync(&opened, withChannelID: channelID, delegate: self)
        guard openResult == kIOReturnSuccess, let channel = opened else { fail("RFCOMM open could not start (\(openResult)).") }
        awaitStatus("RFCOMM open", seconds: 15) { self.openStatus }
        let mtu = Int(channel.getMTU())
        guard mtu > 0 else { fail("Printer returned an invalid RFCOMM MTU.") }
        diagnostic("READY")

        // Keep one MTU in flight. The buffer is reused only after the write callback.
        let buffer = UnsafeMutableRawPointer.allocate(byteCount: mtu, alignment: 1)
        defer { buffer.deallocate() }
        var input = pollfd(fd: STDIN_FILENO, events: Int16(POLLIN), revents: 0)
        while true {
            let ready = poll(&input, 1, 0)
            if ready < 0 && errno != EINTR { fail("Failed to poll stdin: \(String(cString: strerror(errno)))") }
            if ready > 0 {
                let count = Darwin.read(STDIN_FILENO, buffer, mtu)
                if count == 0 { break }
                if count < 0 {
                    if errno == EINTR || errno == EAGAIN { continue }
                    fail("Failed to read stdin: \(String(cString: strerror(errno)))")
                }
                writeStatus = nil
                let start = channel.writeAsync(buffer, length: UInt16(count), refcon: nil)
                guard start == kIOReturnSuccess else { fail("RFCOMM write could not start (\(start)).") }
                awaitStatus("RFCOMM write", seconds: 10) { self.writeStatus }
            } else {
                _ = RunLoop.current.run(mode: .default, before: Date(timeIntervalSinceNow: 0.02))
            }
        }
        closing = true
        _ = channel.close()
    }
}

let args = Array(CommandLine.arguments.dropFirst())
if args == ["--help"] || args == ["-h"] { print(usage); exit(0) }
guard args.count == 1, let address = addressKey(args[0]) else { fail(usage, 2) }
if #available(macOS 10.15, *), [.denied, .restricted].contains(CBManager.authorization) {
    fail("Bluetooth access is disabled for this process. Check System Settings > Privacy & Security > Bluetooth.")
}
let paired = IOBluetoothDevice.pairedDevices() as? [IOBluetoothDevice] ?? []
guard let device = paired.first(where: { $0.addressString.flatMap(addressKey) == address }) else {
    fail("No paired Bluetooth device at \(address). Pair the printer in System Settings > Bluetooth.")
}
Bridge().run(device: device)
