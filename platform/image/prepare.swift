import CoreGraphics
import CoreImage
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

enum Fit: String { case fill, contain }

struct Framing {
    var fit: Fit = .fill
    // Relative position in the available crop range, measured from the upper left.
    var focus = CGPoint(x: 0.5, y: 0.5)
}

func printableImage(from url: URL, framing: Framing, target: CGSize? = nil) throws -> CGImage {
    guard let source = CGImageSourceCreateWithURL(url as CFURL, nil) else {
        throw ImageError("Cannot open the input image.")
    }
    let index = CGImageSourceGetPrimaryImageIndex(source)
    guard let properties = CGImageSourceCopyPropertiesAtIndex(source, index, nil) as? [CFString: Any],
          let width = properties[kCGImagePropertyPixelWidth] as? Int, width > 0,
          let height = properties[kCGImagePropertyPixelHeight] as? Int, height > 0 else {
        throw ImageError("Missing or invalid image dimensions.")
    }

    // Decode only as many pixels as the chosen fit and oriented panel can use.
    let aspect = Double(max(width, height)) / Double(min(width, height))
    let orientation = properties[kCGImagePropertyOrientation] as? Int ?? 1
    let sourceIsWide = (5...8).contains(orientation) ? height > width : width > height
    let along = target.map { sourceIsWide ? $0.width : $0.height } ?? CGFloat(longEdge)
    let across = target.map { sourceIsWide ? $0.height : $0.width } ?? CGFloat(shortEdge)
    let scaledAcross = ceil(Double(across) * aspect)
    let needed = framing.fit == .fill ? max(Double(along), scaledAcross) : min(Double(along), scaledAcross)
    let maxDecodedEdge = min(Double(max(width, height)), needed)
    let options: [CFString: Any] = [
        kCGImageSourceCreateThumbnailFromImageAlways: true,
        kCGImageSourceCreateThumbnailWithTransform: true,
        kCGImageSourceThumbnailMaxPixelSize: Int(maxDecodedEdge)
    ]
    guard let image = CGImageSourceCreateThumbnailAtIndex(source, index, options as CFDictionary) else {
        throw ImageError("Cannot decode the input image.")
    }

    let landscape = image.width > image.height
    let outputWidth = target.map { Int($0.width) } ?? (landscape ? longEdge : shortEdge)
    let outputHeight = target.map { Int($0.height) } ?? (landscape ? shortEdge : longEdge)
    guard let colorSpace = CGColorSpace(name: CGColorSpace.sRGB),
          let context = CGContext(data: nil, width: outputWidth, height: outputHeight,
                                  bitsPerComponent: 8, bytesPerRow: 0, space: colorSpace,
                                  bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else {
        throw ImageError("Cannot create the print canvas.")
    }

    let bounds = CGRect(x: 0, y: 0, width: outputWidth, height: outputHeight)
    context.setFillColor(red: 1, green: 1, blue: 1, alpha: 1)
    context.fill(bounds)
    let sx = bounds.width / CGFloat(image.width), sy = bounds.height / CGFloat(image.height)
    let scale = framing.fit == .contain ? min(sx, sy) : max(sx, sy)
    let size = CGSize(width: CGFloat(image.width) * scale, height: CGFloat(image.height) * scale)
    let origin = framing.fit == .fill ? framing.focus : CGPoint(x: 0.5, y: 0.5)
    let rect = CGRect(x: (bounds.width - size.width) * origin.x, y: (bounds.height - size.height) * (1 - origin.y),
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

struct PaperProfile: Decodable {
    struct Color: Decodable {
        let shadows, midtones, highlights: [Int]
    }
    let version: Int
    let name: String
    let color: Color
    let bw_cell: String
    let saturation: Int?

    init(file: URL) throws {
        self = try JSONDecoder().decode(Self.self, from: Data(contentsOf: file))
        guard version == 1, !name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
              (60...140).contains(saturation ?? 100),
              ["A1","A2","A3","B1","B2","B3","C1","C2","C3"].contains(bw_cell),
              [color.shadows, color.midtones, color.highlights].allSatisfy({
                  $0.count == 3 && $0.allSatisfy { (-32...32).contains($0) }
              }) else { throw ImageError("Invalid version, name, RGB correction, saturation or BW cell in the paper profile.") }
    }
}

typealias RGB = SIMD3<Double>

func smoothRamp(_ value: Double, from a: Double, to b: Double) -> Double {
    let t = min(1, max(0, (value - a) / (b - a)))
    return t * t * (3 - 2 * t)
}

func calibrated(_ image: CGImage, profile: PaperProfile?, monochrome: Bool) throws -> CGImage {
    guard let profile else { return image }
    let tones = [profile.color.shadows, profile.color.midtones, profile.color.highlights]
    let applyCell = monochrome && profile.bw_cell != "A1"
    let saturation = monochrome ? 1 : Double(profile.saturation ?? 100) / 100
    guard applyCell || saturation != 1 || tones.joined().contains(where: { $0 != 0 }) else { return image }
    let limits = [0, 64, 128, 220, 255]
    let offsets = [RGB.zero] + tones.map { RGB(Double($0[0]), Double($0[1]), Double($0[2])) } + [RGB.zero]
    let correction: [RGB] = (0...255).map { value in
        let upper = limits.firstIndex(where: { $0 >= value && $0 > 0 })!
        let t = smoothRamp(Double(value), from: Double(limits[upper - 1]), to: Double(limits[upper]))
        return offsets[upper - 1] * (1 - t) + offsets[upper] * t
    }
    let cell = Array(profile.bw_cell.utf8)
    let row = Double(cell[0] - 65), column = Double(cell[1] - 49)
    // These two tapered ranges reproduce the bundled nine-cell calibration sheet.
    let blackAndWhite: [RGB] = (0...255).map { value in
        let g = Double(value)
        let m = column * smoothRamp(g, from: 42, to: 112) * (1 - smoothRamp(g, from: 144, to: 193))
        let h = row * smoothRamp(g, from: 172, to: 212) * (1 - smoothRamp(g, from: 231, to: 255))
        return RGB(repeating: g) + m * RGB(4, 0, -12) + h * RGB(-6, 3, -9)
    }
    func component(_ value: Double) -> UInt8 { UInt8(clamping: Int(value.rounded())) }
    func luma(_ r: UInt8, _ g: UInt8, _ b: UInt8) -> Int {
        Int((0.2126 * Double(r) + 0.7152 * Double(g) + 0.0722 * Double(b)).rounded())
    }
    let (context, pixels) = try editableRaster(image)
    for i in stride(from: 0, to: image.width * image.height * 4, by: 4) {
        if applyCell {
            let rgb = blackAndWhite[Int(pixels[i])]
            pixels[i] = component(rgb.x)
            pixels[i + 1] = component(rgb.y)
            pixels[i + 2] = component(rgb.z)
        }
        if saturation != 1 {
            let gray = Double(luma(pixels[i], pixels[i + 1], pixels[i + 2]))
            for channel in i...i + 2 {
                pixels[channel] = component(gray + (Double(pixels[channel]) - gray) * saturation)
            }
        }
        let r = Double(pixels[i]), g = Double(pixels[i + 1]), b = Double(pixels[i + 2])
        let offset = correction[luma(pixels[i], pixels[i + 1], pixels[i + 2])]
        pixels[i] = component(r + offset.x)
        pixels[i + 1] = component(g + offset.y)
        pixels[i + 2] = component(b + offset.z)
    }
    guard let result = context.makeImage() else { throw ImageError("Cannot render the calibrated image.") }
    return result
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

func processed(_ standard: CGImage, preset: Preset, profile: PaperProfile?) throws -> CGImage {
    switch preset {
    case .standard: return try calibrated(standard, profile: profile, monochrome: false)
    case .photo: return try calibrated(photoTuned(standard), profile: profile, monochrome: false)
    case .bw: return try calibrated(monochromePhoto(standard), profile: profile, monochrome: true)
    case .compare:
        let treated = try calibrated(photoTuned(standard), profile: profile, monochrome: false)
        return try comparisonSheet(standard: standard, photo: treated)
    }
}

func saveJPEG(_ image: CGImage, to output: URL) throws {
    for quality in stride(from: 100, through: 0, by: -1) {
        let data = try autoreleasepool { try encodedJPEG(image, quality: quality) }
        if data.count <= byteLimit {
            try data.write(to: output, options: .atomic)
            return
        }
    }
    throw ImageError("Cannot encode a JPEG within the printer’s size limit.")
}

enum Layout: String {
    case diptych, qr, qrTest = "qr-test"

    var inputCount: Int {
        switch self {
        case .diptych: return 2
        case .qr: return 1
        case .qrTest: return 0
        }
    }
}

func drawCaption(_ text: String, in rect: CGRect, context: CGContext) throws {
    let font = CTFontCreateWithName("HelveticaNeue-Medium" as CFString, 38, nil)
    let attributes: [NSAttributedString.Key: Any] = [
        .init(kCTFontAttributeName as String): font,
        .init(kCTForegroundColorAttributeName as String): CGColor(gray: 0.12, alpha: 1)
    ]
    let caption = NSAttributedString(string: text, attributes: attributes)
    let setter = CTFramesetterCreateWithAttributedString(caption)
    let size = CTFramesetterSuggestFrameSizeWithConstraints(setter, CFRange(), nil,
        CGSize(width: rect.width, height: CGFloat.greatestFiniteMagnitude), nil)
    let height = min(rect.height, ceil(size.height) + 6)
    let box = CGRect(x: rect.minX, y: rect.midY - height / 2, width: rect.width, height: height)
    let frame = CTFramesetterCreateFrame(setter, CFRange(), CGPath(rect: box, transform: nil), nil)
    guard CTFrameGetVisibleStringRange(frame).length == caption.length else {
        throw ImageError("The caption does not fit this card. Shorten the text.")
    }
    CTFrameDraw(frame, context)
}

struct QRCode {
    let width: Int
    let rowBytes: Int
    let border: Int
    let modules: [UInt8]

    init(_ string: String) throws {
        guard let url = URLComponents(string: string), ["http", "https"].contains(url.scheme?.lowercased() ?? ""),
              let host = url.host, !host.isEmpty, string.rangeOfCharacter(from: .whitespacesAndNewlines) == nil else {
            throw ImageError("The QR link must be an HTTP or HTTPS URL with a host.")
        }
        let options: [String: Any] = ["inputMessage": Data(string.utf8), "inputCorrectionLevel": "M"]
        guard let code = CIFilter(name: "CIQRCodeGenerator", parameters: options)?.outputImage else {
            throw ImageError("Cannot encode this URL as a QR code. Try a shorter link.")
        }
        width = Int(code.extent.width)
        // Core Image on macOS 15 can leave an L8 buffer untouched when its rows are unaligned.
        let stride = ((width + 63) / 64) * 64
        rowBytes = stride
        var pixels = [UInt8](repeating: 255, count: stride * width)
        CIContext().render(code, toBitmap: &pixels, rowBytes: stride, bounds: code.extent, format: .L8, colorSpace: nil)
        // Core Image includes a border. Locate the first finder corner to measure it.
        guard let margin = (0..<width / 2).first(where: { pixels[$0 * stride + $0] < 128 }) else {
            throw ImageError("The QR generator returned an empty symbol.")
        }
        modules = pixels
        border = margin
    }

    func draw(center: CGPoint, millimeters: CGFloat, context: CGContext) throws {
        // The CV80's portrait raster has different horizontal and vertical sampling densities.
        let w = millimeters * CGFloat(shortEdge) / 50, h = millimeters * CGFloat(longEdge) / 76
        let side = width - 2 * border
        let stepX = w / CGFloat(side + 8), stepY = h / CGFloat(side + 8)
        guard min(stepX, stepY) >= 6 else {
            throw ImageError("The QR modules at \(Int(millimeters)) mm would be too small. Use a shorter URL.")
        }
        let left = center.x - w / 2, top = center.y + h / 2
        context.setFillColor(gray: 1, alpha: 1)
        context.fill(CGRect(x: left.rounded(), y: (top - h).rounded(), width: w.rounded(), height: h.rounded()))
        context.setFillColor(gray: 0, alpha: 1)
        for row in 0..<side {
            let y1 = (top - CGFloat(row + 4) * stepY).rounded(), y2 = (top - CGFloat(row + 5) * stepY).rounded()
            for col in 0..<side where modules[(row + border) * rowBytes + col + border] < 128 {
                let x1 = (left + CGFloat(col + 4) * stepX).rounded(), x2 = (left + CGFloat(col + 5) * stepX).rounded()
                context.fill(CGRect(x: x1, y: y2, width: x2 - x1, height: y1 - y2))
            }
        }
    }
}

func photoSheet(_ layout: Layout, inputs: [URL], options: Options) throws -> CGImage {
    guard options.preset != .compare else { throw ImageError("Choose standard, photo or bw for sheet pictures.") }
    guard let space = CGColorSpace(name: CGColorSpace.sRGB),
          let context = CGContext(data: nil, width: shortEdge, height: longEdge, bitsPerComponent: 8,
                                  bytesPerRow: 0, space: space, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)
    else { throw ImageError("Cannot create the card canvas.") }
    context.setFillColor(gray: 1, alpha: 1)
    context.fill(CGRect(x: 0, y: 0, width: shortEdge, height: longEdge))
    let width = CGFloat(shortEdge), height = CGFloat(longEdge), margin: CGFloat = 36
    let inside = width - 2 * margin
    func drawPhoto(_ input: URL, in rect: CGRect) throws {
        let image = try printableImage(from: input, framing: options.framing, target: rect.size)
        context.draw(try processed(image, preset: options.preset, profile: options.profile), in: rect)
    }
    switch layout {
    case .diptych:
        guard options.link == nil else { throw ImageError("The URL option belongs to the QR layout.") }
        let captionHeight: CGFloat = options.caption.isEmpty ? 0 : 110
        let panelHeight = (height - 2 * margin - 24 - captionHeight) / 2
        try drawPhoto(inputs[0], in: CGRect(x: margin, y: height - margin - panelHeight,
                                            width: inside, height: panelHeight))
        try drawPhoto(inputs[1], in: CGRect(x: margin, y: margin + captionHeight,
                                            width: inside, height: panelHeight))
        if !options.caption.isEmpty {
            try drawCaption(options.caption, in: CGRect(x: margin, y: margin, width: inside, height: captionHeight),
                            context: context)
        }
    case .qr:
        guard let link = options.link else { throw ImageError("The QR layout requires --url URL.") }
        let qrSize: CGFloat = 448
        let qrX = options.caption.isEmpty ? (width - qrSize) / 2 : width - margin - qrSize
        try QRCode(link).draw(center: CGPoint(x: qrX + qrSize / 2, y: margin + qrSize / 2), millimeters: 20,
                              context: context)
        if !options.caption.isEmpty {
            try drawCaption(options.caption, in: CGRect(x: margin, y: margin, width: qrX - margin - 24,
                                                        height: qrSize), context: context)
        }
        let y = margin + qrSize + 24
        try drawPhoto(inputs[0], in: CGRect(x: margin, y: y, width: inside, height: height - margin - y))
    case .qrTest:
        guard let link = options.link else { throw ImageError("The QR sizing proof requires --url URL.") }
        let code = try QRCode(link)
        for (index, mm) in [12, 16, 20].enumerated() {
            let y = height * (CGFloat(3 - index) - 0.5) / 3
            try drawCaption("\(mm) mm", in: CGRect(x: 108, y: y - 60, width: 270, height: 120), context: context)
            try code.draw(center: CGPoint(x: 694, y: y), millimeters: CGFloat(mm), context: context)
        }
    }
    guard let card = context.makeImage() else { throw ImageError("Cannot render the card.") }
    return card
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

struct Options {
    var preset: Preset = .photo
    var framing = Framing()
    var profile: PaperProfile?
    var profileFile: URL?
    var caption = ""
    var link: String?

    init(_ args: ArraySlice<String>, layout: Layout?) throws {
        var iterator = args.makeIterator()
        while let key = iterator.next() {
            if layout == .qrTest && key != "--url" {
                throw ImageError("The QR sizing proof accepts only --url URL.")
            }
            if let legacyPreset = Preset(rawValue: key) {
                preset = legacyPreset
                continue
            }
            guard let value = iterator.next() else { throw ImageError("Missing value for " + key) }
            switch key {
            case "--preset":
                guard let mode = Preset(rawValue: value) else { throw ImageError("Unknown photo preset: " + value) }
                preset = mode
            case "--fit":
                guard let fit = Fit(rawValue: value) else { throw ImageError("Choose fill or contain for --fit.") }
                framing.fit = fit
            case "--focus":
                let coordinates = value.split(separator: ",", omittingEmptySubsequences: false)
                guard coordinates.count == 2, let x = Double(coordinates[0]), let y = Double(coordinates[1]),
                      (0...1).contains(x), (0...1).contains(y) else {
                    throw ImageError("Use normalized X,Y coordinates between 0 and 1 for --focus.")
                }
                framing.focus = CGPoint(x: x, y: y)
            case "--profile":
                let file = URL(fileURLWithPath: value)
                profile = try PaperProfile(file: file)
                profileFile = file
            case "--caption" where layout != nil: caption = value
            case "--url" where layout != nil: link = value
            default: throw ImageError("Unknown image option: " + key)
            }
        }
    }
}

func run() throws {
    let args = Array(CommandLine.arguments.dropFirst())
    if args == ["--validate-prepared"] {
        // Validate the exact byte snapshot that the CLI will pass to the transport.
        try validatePrepared(FileHandle.standardInput.readDataToEndOfFile())
        return
    }
    let usage = "Usage: prepare INPUT OUTPUT [options] or prepare --sheet diptych|qr|qr-test OUTPUT [INPUT…] [options]"
    let layout: Layout?
    let output: URL
    let inputs: [URL]
    let options: Options
    if args.first == "--sheet" {
        guard args.count >= 3, let kind = Layout(rawValue: args[1]) else { throw ImageError(usage) }
        layout = kind
        let end = 3 + kind.inputCount
        guard args.count >= end else { throw ImageError(usage) }
        output = URL(fileURLWithPath: args[2])
        inputs = args[3..<end].map { URL(fileURLWithPath: $0) }
        options = try Options(args.dropFirst(end), layout: kind)
    } else {
        guard args.count >= 2 else { throw ImageError(usage) }
        layout = nil
        inputs = [URL(fileURLWithPath: args[0])]
        output = URL(fileURLWithPath: args[1])
        options = try Options(args.dropFirst(2), layout: nil)
    }
    let files = inputs + [options.profileFile].compactMap { $0 }
    guard files.allSatisfy({ $0.standardizedFileURL.resolvingSymlinksInPath() !=
                             output.standardizedFileURL.resolvingSymlinksInPath() }) else {
        throw ImageError("Choose an output path different from the input files.")
    }
    let image: CGImage
    if let layout {
        image = try photoSheet(layout, inputs: inputs, options: options)
    } else {
        let raster = try printableImage(from: inputs[0], framing: options.framing)
        image = try processed(raster, preset: options.preset, profile: options.profile)
    }
    try saveJPEG(image, to: output)
}

do {
    try run()
} catch {
    FileHandle.standardError.write(Data(("prepare: " + error.localizedDescription + "\n").utf8))
    exit(1)
}
