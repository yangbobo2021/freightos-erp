// SPDX-FileCopyrightText: 2026 yangbobo2021
// One document per process. Both source input and JSON output use pipes.
import Foundation
import Vision
import ImageIO
import CoreGraphics

enum Failure: Error { case unreadable, oversized, unsupported }

struct Line: Encodable {
    let text: String
    let confidence: Float
    let page: Int
    let clipped: Bool
}

struct Result: Encodable {
    let pages: Int
    let scanned: Int
    let lines: [Line]
}

let maxInput = 8 * 1024 * 1024
let maxPages = 5
let maxResolution = 2600
let maxLines = 1500

func recognize(_ image: CGImage, at page: Int) throws -> [Line] {
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.recognitionLanguages = ["zh-Hans", "en-US"]
    request.usesLanguageCorrection = false
    try VNImageRequestHandler(cgImage: image).perform([request])
    return (request.results ?? []).compactMap { item in
        guard let best = item.topCandidates(1).first else { return nil }
        return Line(text: String(best.string.prefix(500)), confidence: best.confidence,
                    page: page, clipped: best.string.count > 500)
    }
}

func imagePage(_ data: Data) throws -> CGImage {
    guard let source = CGImageSourceCreateWithData(data as CFData, nil),
          let properties = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any],
          let width = properties[kCGImagePropertyPixelWidth] as? Int,
          let height = properties[kCGImagePropertyPixelHeight] as? Int else {
        throw Failure.unreadable
    }
    guard width > 0, height > 0, width <= 16000, height <= 16000, width * height <= 40_000_000 else {
        throw Failure.oversized
    }
    let options: [CFString: Any] = [
        kCGImageSourceCreateThumbnailFromImageAlways: true,
        kCGImageSourceCreateThumbnailWithTransform: true,
        kCGImageSourceThumbnailMaxPixelSize: maxResolution,
    ]
    guard let image = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary) else {
        throw Failure.unreadable
    }
    return image
}

func rasterize(_ page: CGPDFPage) throws -> CGImage {
    let bounds = page.getBoxRect(.cropBox)
    let sideways = (page.rotationAngle % 180 != 0)
    let sourceWidth = sideways ? bounds.height : bounds.width
    let sourceHeight = sideways ? bounds.width : bounds.height
    guard sourceWidth > 0, sourceHeight > 0, sourceWidth.isFinite, sourceHeight.isFinite else {
        throw Failure.unreadable
    }
    let scale = min(3, CGFloat(maxResolution) / max(sourceWidth, sourceHeight))
    let width = max(1, Int(sourceWidth * scale))
    let height = max(1, Int(sourceHeight * scale))
    guard let canvas = CGContext(
        data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0,
        space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue
    ) else { throw Failure.oversized }
    let rect = CGRect(x: 0, y: 0, width: width, height: height)
    canvas.setFillColor(CGColor(gray: 1, alpha: 1))
    canvas.fill(rect)
    canvas.concatenate(page.getDrawingTransform(.cropBox, rect: rect, rotate: 0, preserveAspectRatio: true))
    canvas.drawPDFPage(page)
    guard let image = canvas.makeImage() else { throw Failure.unreadable }
    return image
}

func analyze(_ data: Data, type: String) throws -> Result {
    guard !data.isEmpty, data.count <= maxInput else { throw Failure.oversized }
    if type == "application/pdf" {
        guard let provider = CGDataProvider(data: data as CFData),
              let pdf = CGPDFDocument(provider), !pdf.isEncrypted, pdf.numberOfPages > 0 else {
            throw Failure.unreadable
        }
        let amount = min(pdf.numberOfPages, maxPages)
        var lines: [Line] = []
        for index in 1...amount {
            let batch = try autoreleasepool { () throws -> [Line] in
                guard let page = pdf.page(at: index) else { throw Failure.unreadable }
                return try recognize(rasterize(page), at: index)
            }
            lines.append(contentsOf: batch)
            if lines.count > maxLines { throw Failure.oversized }
        }
        return Result(pages: pdf.numberOfPages, scanned: amount, lines: lines)
    }
    guard type == "image/jpeg" || type == "image/png" else { throw Failure.unsupported }
    let lines = try recognize(imagePage(data), at: 1)
    guard lines.count <= maxLines else { throw Failure.oversized }
    return Result(pages: 1, scanned: 1, lines: lines)
}

do {
    guard CommandLine.arguments.count == 2 else { throw Failure.unsupported }
    let data = try FileHandle.standardInput.readToEnd() ?? Data()
    let output = try analyze(data, type: CommandLine.arguments[1])
    FileHandle.standardOutput.write(try JSONEncoder().encode(output))
} catch {
    FileHandle.standardError.write(Data("Document recognition failed.\n".utf8))
    exit(1)
}
