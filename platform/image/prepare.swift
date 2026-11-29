import CoreGraphics
import CoreText
import Foundation
import ImageIO
import UniformTypeIdentifiers

struct ImageError: LocalizedError {
    let message: String
    init(_ message: String) { self.message = message }
    var errorDescription: String? { message }
}

let shortEdge = 1056
let longEdge = 1664
let byteLimit = 1_153_433

func printableImage(from url: URL) throws -> CGImage {
    guard let source = CGImageSourceCreateWithURL(url as CFURL, nil) else {
        throw ImageError("Cannot open the input image.")
    }
    let index = CGImageSourceGetPrimaryImageIndex(source)
    guard let properties = CGImageSourceCopyPropertiesAtIndex(source, index, nil) as? [CFString: Any],
          let width = properties[kCGImagePropertyPixelWidth] as? Int, width > 0,
          let height = properties[kCGImagePropertyPixelHeight] as? Int, height > 0 else {
        throw ImageError("Missing or invalid image dimensions.")
    }

    // Keep enough pixels along the short edge for a full-bleed center crop.
    let aspect = Double(max(width, height)) / Double(min(width, height))
    let maxDecodedEdge = min(Double(max(width, height)), max(Double(longEdge), ceil(Double(shortEdge) * aspect)))
    let options: [CFString: Any] = [
        kCGImageSourceCreateThumbnailFromImageAlways: true,
        kCGImageSourceCreateThumbnailWithTransform: true,
        kCGImageSourceThumbnailMaxPixelSize: Int(maxDecodedEdge)
    ]
    guard let image = CGImageSourceCreateThumbnailAtIndex(source, index, options as CFDictionary) else {
        throw ImageError("Cannot decode the input image.")
    }

    let landscape = image.width > image.height
    let outputWidth = landscape ? longEdge : shortEdge
    let outputHeight = landscape ? shortEdge : longEdge
    guard let colorSpace = CGColorSpace(name: CGColorSpace.sRGB),
          let context = CGContext(data: nil, width: outputWidth, height: outputHeight,
                                  bitsPerComponent: 8, bytesPerRow: 0, space: colorSpace,
                                  bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else {
        throw ImageError("Cannot create the print canvas.")
    }

    let bounds = CGRect(x: 0, y: 0, width: outputWidth, height: outputHeight)
    context.setFillColor(red: 1, green: 1, blue: 1, alpha: 1)
    context.fill(bounds)
    let scale = max(bounds.width / CGFloat(image.width), bounds.height / CGFloat(image.height))
    let size = CGSize(width: CGFloat(image.width) * scale, height: CGFloat(image.height) * scale)
    let rect = CGRect(x: bounds.midX - size.width / 2, y: bounds.midY - size.height / 2,
                      width: size.width, height: size.height)
    context.interpolationQuality = .high
    context.draw(image, in: rect)
    guard let raster = context.makeImage() else {
        throw ImageError("Cannot render the print image.")
    }
    return raster
}

// The returned context owns the mutable RGBX pixels.
func editableRaster(_ raster: CGImage) throws -> (CGContext, UnsafeMutablePointer<UInt8>) {
    let width = raster.width
    let height = raster.height
    let bitmapInfo = CGBitmapInfo.byteOrder32Big.rawValue | CGImageAlphaInfo.noneSkipLast.rawValue
    guard let space = CGColorSpace(name: CGColorSpace.sRGB),
          let context = CGContext(data: nil, width: width, height: height,
                                  bitsPerComponent: 8, bytesPerRow: width * 4,
                                  space: space, bitmapInfo: bitmapInfo),
          let data = context.data else {
        throw ImageError("Cannot create the photo adjustment canvas.")
    }
    context.draw(raster, in: CGRect(x: 0, y: 0, width: width, height: height))
    return (context, data.assumingMemoryBound(to: UInt8.self))
}

// Apply a bounded adjustment to the final print raster in display-referred sRGB.
func photoTuned(_ raster: CGImage) throws -> CGImage {
    let width = raster.width
    let height = raster.height
    let (context, pixels) = try editableRaster(raster)
    var luma = [Float](repeating: 0, count: width * height)
    for index in luma.indices {
        let offset = index * 4
        luma[index] = 0.2126 * Float(pixels[offset])
            + 0.7152 * Float(pixels[offset + 1]) + 0.0722 * Float(pixels[offset + 2])
    }

    func smoothstep(_ lower: Float, _ upper: Float, _ value: Float) -> Float {
        let t = min(1, max(0, (value - lower) / (upper - lower)))
        return t * t * (3 - 2 * t)
    }

    for y in 0..<height {
        for x in 0..<width {
            let index = y * width + x
            let light = luma[index]
            let offset = index * 4
            let r = Float(pixels[offset]), g = Float(pixels[offset + 1]), b = Float(pixels[offset + 2])
            let peak = max(r, g, b)
            let chroma = peak - min(r, g, b)
            // Keep highly saturated colors and the paper white close to the source.
            let protection = (1 - smoothstep(90, 210, chroma)) * (1 - smoothstep(195, 225, light))
            guard light > 0, protection > 0 else { continue }

            let shadowLift = 18 * smoothstep(0, 74, light) * (1 - smoothstep(74, 218, light))
            var detail: Float = 0
            if x > 0, x + 1 < width, y > 0, y + 1 < height {
                let above = index - width, below = index + width
                let topLeft = luma[above - 1], top = luma[above], topRight = luma[above + 1]
                let left = luma[index - 1], right = luma[index + 1]
                let lowLeft = luma[below - 1], low = luma[below], lowRight = luma[below + 1]
                let blurred = (topLeft + topRight + lowLeft + lowRight
                    + 2 * (top + left + right + low) + 4 * light) / 16
                let delta = light - blurred
                let darkest = min(light, topLeft, top, topRight, left, right, lowLeft, low, lowRight)
                let brightest = max(light, topLeft, top, topRight, left, right, lowLeft, low, lowRight)
                // Suppress grain in flat regions and halos at high-contrast edges.
                let edgeWeight = 1 - smoothstep(32, 72, brightest - darkest)
                let amount = min(3, 0.40 * max(0, abs(delta) - 1.5)) * edgeWeight
                detail = delta < 0 ? -amount : amount
            }

            // A single gain preserves channel ratios. Limit it before any channel clips.
            let gain = min(255 / peak, max(0, 1 + protection * (shadowLift + detail) / light))
            pixels[offset] = UInt8(clamping: Int((r * gain).rounded()))
            pixels[offset + 1] = UInt8(clamping: Int((g * gain).rounded()))
            pixels[offset + 2] = UInt8(clamping: Int((b * gain).rounded()))
        }
    }
    guard let result = context.makeImage() else {
        throw ImageError("Cannot render the adjusted photo.")
    }
    return result
}

func monochromePhoto(_ raster: CGImage) throws -> CGImage {
    let (context, pixels) = try editableRaster(raster)
    let linear = (0...255).map { value -> Float in
        let s = Float(value) / 255
        return s <= 0.04045 ? s / 12.92 : pow((s + 0.055) / 1.055, 2.4)
    }
    for offset in stride(from: 0, to: raster.width * raster.height * 4, by: 4) {
        // A little extra red weight separates warm skin from blue surroundings.
        let y = 0.30 * linear[Int(pixels[offset])] + 0.63 * linear[Int(pixels[offset + 1])]
            + 0.07 * linear[Int(pixels[offset + 2])]
        let s = y <= 0.0031308 ? 12.92 * y : 1.055 * pow(y, 1 / 2.4) - 0.055
        let remaining = 1 - s
        // Lift dark detail and taper the slope gently into paper white.
        let lift = s * remaining * (0.04 + 0.26 * s + 0.32 * pow(remaining, 5))
        let gray = UInt8(clamping: Int((255 * (s + lift)).rounded()))
        pixels[offset] = gray
        pixels[offset + 1] = gray
        pixels[offset + 2] = gray
    }
    guard let result = context.makeImage() else {
        throw ImageError("Cannot render the black-and-white photo.")
    }
    return result
}

func encodedJPEG(_ image: CGImage, quality: Int) throws -> Data {
    let buffer = NSMutableData()
    guard let destination = CGImageDestinationCreateWithData(buffer, UTType.jpeg.identifier as CFString, 1, nil) else {
        throw ImageError("Cannot create a JPEG encoder.")
    }
    let options: [CFString: Any] = [kCGImageDestinationLossyCompressionQuality: Double(quality) / 100]
    CGImageDestinationAddImage(destination, image, options as CFDictionary)
    guard CGImageDestinationFinalize(destination) else {
        throw ImageError("Cannot encode the print image.")
    }
    return buffer as Data
}

enum Preset: String {
    case standard, photo, bw, compare
}

func comparisonSheet(standard: CGImage, photo: CGImage) throws -> CGImage {
    let width = CGFloat(standard.width)
    let height = CGFloat(standard.height)
    guard let colorSpace = CGColorSpace(name: CGColorSpace.sRGB),
          let context = CGContext(data: nil, width: standard.width, height: standard.height,
                                  bitsPerComponent: 8, bytesPerRow: 0, space: colorSpace,
                                  bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else {
        throw ImageError("Cannot create the comparison sheet.")
    }
    context.setFillColor(gray: 1, alpha: 1)
    context.fill(CGRect(x: 0, y: 0, width: width, height: height))
    let landscape = width > height
    let panelWidth = landscape ? width / 2 : width
    let panelHeight = landscape ? height : height / 2
    let font = CTFontCreateWithName("HelveticaNeue-Medium" as CFString, 35, nil)
    let attributes: [NSAttributedString.Key: Any] = [
        .init(kCTFontAttributeName as String): font,
        .init(kCTForegroundColorAttributeName as String): CGColor(gray: 0.1, alpha: 1)
    ]
    for (i, item) in [(standard, "A   Стандарт"), (photo, "B   Фото")].enumerated() {
        let x = landscape ? CGFloat(i) * panelWidth : 0
        let y = landscape ? 0 : CGFloat(1 - i) * panelHeight
        let footerHeight: CGFloat = 112
        let area = CGRect(x: x, y: y + footerHeight, width: panelWidth,
                          height: panelHeight - 80 - footerHeight)
        // Both panels show precisely the same central crop at final print resolution.
        context.saveGState()
        context.clip(to: area)
        context.draw(item.0, in: CGRect(x: area.midX - width / 2, y: area.midY - height / 2,
                                        width: width, height: height))
        context.restoreGState()
        let label = NSAttributedString(string: item.1, attributes: attributes)
        context.textPosition = CGPoint(x: x + 44, y: area.maxY + 17)
        CTLineDraw(CTLineCreateWithAttributedString(label), context)

        // Draw the identical neutral references after both photo treatments.
        let margin: CGFloat = 44, gap: CGFloat = 18, patchHeight: CGFloat = 72
        let patchWidth = (panelWidth - 2 * margin - 2 * gap) / 3
        for (column, level) in [48, 128, 255].enumerated() {
            let patch = CGRect(x: x + margin + CGFloat(column) * (patchWidth + gap),
                               y: y + (footerHeight - patchHeight) / 2,
                               width: patchWidth, height: patchHeight)
            let value = CGFloat(level) / 255
            context.setFillColor(red: 0.35, green: 0.35, blue: 0.35, alpha: 1)
            context.fill(patch)
            context.setFillColor(red: value, green: value, blue: value, alpha: 1)
            context.fill(patch.insetBy(dx: 3, dy: 3))
        }
    }
    guard let sheet = context.makeImage() else { throw ImageError("Cannot render the comparison sheet.") }
    return sheet
}

func prepare(input: URL, output: URL, preset: Preset) throws {
    guard input.standardizedFileURL.resolvingSymlinksInPath() != output.standardizedFileURL.resolvingSymlinksInPath() else {
        throw ImageError("Choose an output path different from the input image.")
    }
    let standard = try printableImage(from: input)
    let image: CGImage
    switch preset {
    case .standard: image = standard
    case .photo: image = try photoTuned(standard)
    case .bw: image = try monochromePhoto(standard)
    case .compare: image = try comparisonSheet(standard: standard, photo: photoTuned(standard))
    }
    for quality in stride(from: 100, through: 0, by: -1) {
        let data = try autoreleasepool { try encodedJPEG(image, quality: quality) }
        if data.count <= byteLimit {
            try data.write(to: output, options: .atomic)
            return
        }
    }
    throw ImageError("Cannot encode a JPEG within the printer’s size limit.")
}

func validatePrepared(_ data: Data) throws {
    guard data.count <= byteLimit,
          data.prefix(2).elementsEqual([0xff, 0xd8]), data.suffix(2).elementsEqual([0xff, 0xd9]),
          let source = CGImageSourceCreateWithData(data as CFData, nil),
          CGImageSourceGetType(source) as String? == UTType.jpeg.identifier,
          CGImageSourceGetCount(source) == 1,
          CGImageSourceGetStatus(source) == .statusComplete else {
        throw ImageError("Expected one complete JPEG within the printer's size limit.")
    }
    guard let properties = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any],
          let width = properties[kCGImagePropertyPixelWidth] as? Int,
          let height = properties[kCGImagePropertyPixelHeight] as? Int,
          min(width, height) == shortEdge, max(width, height) == longEdge else {
        throw ImageError("Prepared JPEG dimensions must be 1056 × 1664 or 1664 × 1056 pixels.")
    }
    let options = [kCGImageSourceShouldCacheImmediately: true] as CFDictionary
    guard CGImageSourceCreateImageAtIndex(source, 0, options) != nil,
          CGImageSourceGetStatusAtIndex(source, 0) == .statusComplete else {
        throw ImageError("Cannot decode the complete prepared JPEG.")
    }
}

func run() throws {
    let args = CommandLine.arguments
    if Array(args.dropFirst()) == ["--validate-prepared"] {
        // Validate the exact byte snapshot that the CLI will pass to the transport.
        try validatePrepared(FileHandle.standardInput.readDataToEndOfFile())
        return
    }
    let usage = "Usage: prepare INPUT OUTPUT [--preset standard|photo|bw|compare]"
    let preset: Preset
    if args.count == 3 {
        preset = .photo
    } else if (args.count == 4 || (args.count == 5 && args[3] == "--preset")),
              let requested = Preset(rawValue: args.last!) {
        preset = requested
    } else {
        throw ImageError(usage)
    }
    try prepare(input: URL(fileURLWithPath: args[1]), output: URL(fileURLWithPath: args[2]), preset: preset)
}

do {
    try run()
} catch {
    FileHandle.standardError.write(Data(("prepare: " + error.localizedDescription + "\n").utf8))
    exit(1)
}
