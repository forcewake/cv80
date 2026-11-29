import CoreBluetooth
import Darwin
import Foundation
import IOBluetooth

let usage = """
Usage: swift platform/macos/discover.swift [--all | --address AA:BB:CC:DD:EE:FF] [--scan] [--refresh]

Lists paired CV80 candidates and their cached Classic Bluetooth services as JSON.
--all      Include other Bluetooth device names.
--address  Select one exact device, even if renamed.
--scan     Search nearby for eight seconds. Use --scan --all to include devices whose names macOS does not report.
--refresh  Query the selected paired printer for its current SDP services.
"""

func diagnostic(_ message: String) {
    FileHandle.standardError.write(Data((message + "\n").utf8))
}

func fail(_ message: String, _ code: Int32 = 1) -> Never {
    diagnostic(message)
    exit(code)
}

func normalizedAddress(_ value: String) -> String? {
    let parts = value.uppercased().replacingOccurrences(of: "-", with: ":").components(separatedBy: ":")
    guard parts.count == 6, parts.allSatisfy({ $0.count == 2 && UInt8($0, radix: 16) != nil }) else { return nil }
    return parts.joined(separator: ":")
}

func printerName(_ name: String) -> Bool {
    let upper = name.uppercased()
    return upper.contains("CV80") || upper.hasPrefix("HUAWEI PRINTER-") || upper.hasPrefix("HONOR PRINTER-")
}

func waitForResult(_ message: String, timeout: TimeInterval, result: () -> IOReturn?) {
    let end = ProcessInfo.processInfo.systemUptime + timeout
    while result() == nil {
        guard ProcessInfo.processInfo.systemUptime < end else { fail("\(message) timed out.") }
        RunLoop.current.run(until: Date(timeIntervalSinceNow: 0.05))
    }
    if let status = result(), status != kIOReturnSuccess {
        fail("\(message) failed (\(status)).")
    }
}

final class ServiceQuery: NSObject {
    var connectionStatus: IOReturn?
    var status: IOReturn?
    @objc func connectionComplete(_ device: IOBluetoothDevice, status: IOReturn) {
        connectionStatus = status
    }
    @objc func sdpQueryComplete(_ device: IOBluetoothDevice, status: IOReturn) {
        self.status = status
    }
}

final class Inquiry: NSObject, IOBluetoothDeviceInquiryDelegate {
    var status: IOReturn?
    var started = false
    var found: [IOBluetoothDevice] = []

    func deviceInquiryStarted(_ sender: IOBluetoothDeviceInquiry!) {
        started = true
    }

    func deviceInquiryDeviceFound(_ sender: IOBluetoothDeviceInquiry!, device: IOBluetoothDevice!) {
        if let device { found.append(device) }
    }

    func deviceInquiryComplete(_ sender: IOBluetoothDeviceInquiry!, error: IOReturn, aborted: Bool) {
        status = aborted && error == kIOReturnSuccess ? kIOReturnAborted : error
    }
}

struct Service: Encodable {
    let name: String?
    let uuids: [String]
    let rfcommChannel: BluetoothRFCOMMChannelID?

    init(_ record: IOBluetoothSDPServiceRecord) {
        name = record.getServiceName()
        // macOS can flatten a single UUID in ServiceClassIDList.
        let classList = record.getAttributeDataElement(0x0001)
        let serviceClasses = (classList?.getArrayValue() as? [IOBluetoothSDPDataElement]) ?? [classList].compactMap { $0 }
        uuids = serviceClasses.compactMap { element in
            guard let uuid = element.getUUIDValue() else { return nil }
            let bytes = uuid as Data
            let hex = bytes.map { String(format: "%02X", $0) }.joined()
            return bytes.count == 4 && hex.hasPrefix("0000") ? String(hex.suffix(4)) : hex
        }
        var channel: BluetoothRFCOMMChannelID = 0
        rfcommChannel = record.getRFCOMMChannelID(&channel) == kIOReturnSuccess ? channel : nil
    }
}

struct Device: Encodable {
    let address: String
    let name: String?
    let paired: Bool
    let connected: Bool
    let foundInScan: Bool?
    let services: [Service]
    let servicesUpdated: Date?
}

var args = CommandLine.arguments.dropFirst().makeIterator()
var showAll = false
var refresh = false
var scan = false
var requestedAddress: String?
while let arg = args.next() {
    switch arg {
    case "-h", "--help": print(usage); exit(0)
    case "--all": showAll = true
    case "--scan": scan = true
    case "--refresh": refresh = true
    case "--address":
        guard let raw = args.next(), let address = normalizedAddress(raw) else { fail(usage, 2) }
        requestedAddress = address
    default: fail(usage, 2)
    }
}
if showAll && (requestedAddress != nil || refresh) {
    fail("Use --address or the default printer name filter to select a printer for --refresh. --all can be used by itself or with --scan.", 2)
}

if #available(macOS 10.15, *), [.denied, .restricted].contains(CBManager.authorization) {
    fail("Bluetooth access is disabled for this process. Check System Settings > Privacy & Security > Bluetooth.")
}
var devices = IOBluetoothDevice.pairedDevices() as? [IOBluetoothDevice] ?? []
func scanNearby() -> [IOBluetoothDevice] {
    let callback = Inquiry()
    guard let inquiry = IOBluetoothDeviceInquiry(delegate: callback) else {
        diagnostic("Nearby scan unavailable. Showing paired devices from the macOS cache.")
        return []
    }
    // The Objective-C delegate is assign, not weak. Clear it before Swift releases it.
    defer { inquiry.delegate = nil }
    inquiry.inquiryLength = 8
    // Name lookups can block completion well after the radio inquiry ends.
    inquiry.updateNewDeviceNames = false
    let startStatus = inquiry.start()
    guard startStatus == kIOReturnSuccess else {
        diagnostic("Nearby scan did not start (\(startStatus)). Showing paired devices from the macOS cache.")
        return []
    }

    return withExtendedLifetime(callback) {
        let deadline = ProcessInfo.processInfo.systemUptime + 16
        while callback.status == nil && ProcessInfo.processInfo.systemUptime < deadline {
            _ = RunLoop.current.run(mode: .default, before: Date(timeIntervalSinceNow: 0.05))
        }
        if callback.status == nil {
            let phase = callback.started ? "never reported completion" : "never reported starting"
            _ = inquiry.stop()
            diagnostic("Partial nearby scan: macOS \(phase) within 16 seconds. Returning paired devices and any observed so far.")
        } else if let status = callback.status, status != kIOReturnSuccess {
            diagnostic("Partial nearby scan: macOS returned \(status). Returning paired devices and any observed so far.")
        }
        return callback.found + (inquiry.foundDevices() as? [IOBluetoothDevice] ?? [])
    }
}

let nearby = scan ? scanNearby() : []
devices += nearby
let nearbyAddresses = Set(nearby.compactMap { $0.addressString.flatMap(normalizedAddress) })

var selected: [String: IOBluetoothDevice] = [:]
for device in devices {
    guard let raw = device.addressString, let address = normalizedAddress(raw) else { continue }
    let matches = requestedAddress.map { address == $0 } ?? (showAll || printerName(device.name ?? ""))
    if matches { selected[address] = device }
}

var result: [Device] = []
for address in selected.keys.sorted() {
    guard let device = selected[address] else { continue }
    if refresh {
        guard device.isPaired() else { fail("Pair \(address) in System Settings before refreshing its services.") }
        let query = ServiceQuery()
        if !device.isConnected() {
            let start = device.openConnection(query)
            if !device.isConnected() {
                guard start == kIOReturnSuccess else { fail("Bluetooth connection could not start (\(start)).") }
                waitForResult("Bluetooth connection to \(address)", timeout: 12) {
                    device.isConnected() ? kIOReturnSuccess : query.connectionStatus
                }
            }
        }
        let start = device.performSDPQuery(query)
        guard start == kIOReturnSuccess else { fail("Service discovery could not start (\(start)).") }
        waitForResult("Service discovery on \(address)", timeout: 15) { query.status }
    }
    let records = device.services as? [IOBluetoothSDPServiceRecord] ?? []
    result.append(Device(address: address, name: device.name, paired: device.isPaired(),
                         connected: device.isConnected(), foundInScan: scan ? nearbyAddresses.contains(address) : nil,
                         services: records.map(Service.init),
                         servicesUpdated: device.getLastServicesUpdate()))
}
let encoder = JSONEncoder()
encoder.dateEncodingStrategy = .iso8601
encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
let data = try encoder.encode(result)
FileHandle.standardOutput.write(data)
FileHandle.standardOutput.write(Data("\n".utf8))
