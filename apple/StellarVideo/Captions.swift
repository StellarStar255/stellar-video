import Foundation

struct Caption: Identifiable {
  let id: String
  let label: String
  let embedded: Int?
  init(_ id: String, _ label: String, index: Int? = nil) {
    self.id = id
    self.label = label
    self.embedded = index
  }

  static func tracks(_ info: MediaInfo) -> [Caption] {
    info.embedded.filter { $0.text == true }.map {
      Caption("s:\($0.index)", "内嵌 · " + $0.label, index: $0.index)
    }
      + info.external.map { Caption("e:" + $0, "外挂 · " + ($0 as NSString).lastPathComponent) }
      + (info.shared ?? []).map { Caption($0.id, "NAS · " + $0.name) }
  }

  func fetch(_ library: Library, video: String, window: Int) async throws -> [Cue] {
    let bytes: Data
    if let embedded {
      bytes = try await library.get(
        "embedded", ["path": video, "index": String(embedded), "start": String(window)])
    } else if id.hasPrefix("e:") {
      bytes = try await library.get("subtitle", ["path": String(id.dropFirst(2))])
    } else {
      bytes = try await library.get("captions/text", ["path": video, "id": id])
    }
    return Cue.parse(bytes, offset: embedded == nil ? 0 : Double(max(0, window - 30)))
  }
}

struct Cue: Equatable {
  let begin, end: Double
  let text: String
  static func seconds(_ value: String) -> Double? {
    let parts = value.trimmingCharacters(in: .whitespaces).replacingOccurrences(of: ",", with: ".")
      .split(separator: ":")
    guard (2...3).contains(parts.count) else { return nil }
    var t = 0.0
    for part in parts {
      guard let n = Double(part), n.isFinite, n >= 0 else { return nil }
      t = t * 60 + n
    }
    return t
  }
  static func parse(_ data: Data, offset: Double = 0) -> [Cue] {
    guard data.count <= 5_000_000 else { return [] }
    let gb = String.Encoding(
      rawValue: CFStringConvertEncodingToNSStringEncoding(
        CFStringEncoding(CFStringEncodings.GB_18030_2000.rawValue)))
    guard let raw = String(data: data, encoding: .utf8) ?? String(data: data, encoding: gb) else {
      return []
    }
    let lines = raw.replacingOccurrences(of: "\r\n", with: "\n").replacingOccurrences(
      of: "\r", with: "\n"
    ).components(separatedBy: "\n")
    var cues = [Cue]()
    func add(_ a: String, _ b: String, _ s: String) {
      guard let from = seconds(a), let to = seconds(b), to > from else { return }
      let text = s.replacingOccurrences(of: "\\N", with: "\n")
        .replacingOccurrences(of: #"\{\\[^}]*\}|<[^>]*>"#, with: "", options: .regularExpression)
        .replacingOccurrences(of: "&amp;", with: "&").replacingOccurrences(of: "&lt;", with: "<")
        .replacingOccurrences(of: "&gt;", with: ">")
        .trimmingCharacters(in: .whitespacesAndNewlines)
      if !text.isEmpty { cues.append(Cue(begin: from + offset, end: to + offset, text: text)) }
    }
    var i = 0
    while i < lines.count {
      let line = lines[i]
      i += 1
      if line.hasPrefix("Dialogue:") {
        let fields = line.split(separator: ",", maxSplits: 9, omittingEmptySubsequences: false)
        if fields.count == 10 { add(String(fields[1]), String(fields[2]), String(fields[9])) }
        continue
      }
      let times = line.components(separatedBy: "-->")
      guard times.count == 2, let end = times[1].split(whereSeparator: { $0.isWhitespace }).first
      else { continue }
      let first = i
      while i < lines.count && !lines[i].trimmingCharacters(in: .whitespaces).isEmpty { i += 1 }
      add(times[0], String(end), lines[first..<i].joined(separator: "\n"))
    }
    return cues
  }
}
