import AppKit
import CoreText
import Foundation
import ImageIO
import UniformTypeIdentifiers

struct Tile: Decodable {
    let id: String
    let rgb: [[Int]]
}

struct Chart: Decodable {
    struct Pack: Decodable { let name: String }
    let base: Pack
    let zone: String
    let step: Int
    let tiles: [Tile]
}

struct ChartError: LocalizedError {
    var errorDescription: String? { "Could not render the calibration sheet." }
}

func render(_ chart: Chart) throws -> Data {
    let width = 1664, height = 1056
    guard chart.tiles.count == 9, let color = CGColorSpace(name: CGColorSpace.sRGB),
          let ctx = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8,
                              bytesPerRow: width * 4, space: color,
                              bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else { throw ChartError() }
    ctx.setFillColor(red: 1, green: 1, blue: 1, alpha: 1)
    ctx.fill(CGRect(x: 0, y: 0, width: width, height: height))
    func label(_ text: String, _ x: Int, _ y: Int, _ size: CGFloat, bold: Bool = false) {
        let attrs: [NSAttributedString.Key: Any] = [
            .init(kCTFontAttributeName as String): CTFontCreateWithName((bold ? "HelveticaNeue-Bold" : "HelveticaNeue") as CFString, size, nil),
            .init(kCTForegroundColorAttributeName as String): CGColor(gray: 0.08, alpha: 1)]
        ctx.textPosition = CGPoint(x: x, y: height-y)
        CTLineDraw(CTLineCreateWithAttributedString(NSAttributedString(string: text, attributes: attrs)), ctx)
    }
    label("Paper calibration  /  " + chart.zone.capitalized, 35, 74, 49, bold: true)
    label("Step " + String(chart.step) + "     B2 = current", 1080, 72, 37)
    let chroma = chart.zone == "color"
    let columns = chroma ? ["1   Muted", "2   Current", "3   Vivid"] : ["1   Cooler", "2   Current", "3   Warmer"]
    for (i, title) in columns.enumerated() {
        label(title, 215+i*476, 157, 39, bold: true)
    }
    for (i,tile) in chart.tiles.enumerated() {
        let row = i/3, col = i%3
        let x = 211 + col*476, y = 196 + row*278
        if col == 0 {
            label(["A","B","C"][row], 39, y+65, 57, bold: true)
            let rows = chroma ? ["Darker", "Current", "Lighter"] : ["Magenta", "Current", "Green"]
            label(rows[row], 39, y+121, 31)
        }
        guard tile.rgb.count == 10 else { throw ChartError() }
        for (j,rgb) in tile.rgb.enumerated() {
            guard rgb.count == 3, rgb.allSatisfy({ (0...255).contains($0) }) else { throw ChartError() }
            let box = CGRect(x: x+(j%5)*90, y: height-y-((j/5)+1)*96, width: 90, height: 96)
            ctx.setFillColor(red: CGFloat(rgb[0])/255, green: CGFloat(rgb[1])/255, blue: CGFloat(rgb[2])/255, alpha: 1)
            ctx.fill(box)
        }
        label(tile.id, x, y+233, 32, bold: true)
    }
    let name = chart.base.name
    let displayName = name.count <= 32 ? name : String(name.prefix(31)) + "…"
    label("Pack   " + displayName, 39, 1027, 30)
    guard let image = ctx.makeImage() else { throw ChartError() }
    let data = NSMutableData()
    guard let dst = CGImageDestinationCreateWithData(data, UTType.jpeg.identifier as CFString, 1, nil) else { throw ChartError() }
    CGImageDestinationAddImage(dst, image, [kCGImageDestinationLossyCompressionQuality: 0.96] as CFDictionary)
    guard CGImageDestinationFinalize(dst) else { throw ChartError() }
    return data as Data
}

do {
    let chart = try JSONDecoder().decode(Chart.self, from: FileHandle.standardInput.readDataToEndOfFile())
    FileHandle.standardOutput.write(try render(chart))
} catch {
    FileHandle.standardError.write(Data(("chart: " + error.localizedDescription + "\n").utf8))
    exit(1)
}
