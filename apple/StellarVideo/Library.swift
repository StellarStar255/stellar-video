import AVFoundation
import Security
import SwiftUI

struct Entry: Codable, Hashable, Identifiable {
  let path, name: String
  var folder: Bool?
  var size: Int64?
  var star: Int?
  var pos, duration: Double?
  var frame_ms: Int?
  var id: String { path }
  var title: String { folder == true ? name : (name as NSString).deletingPathExtension }
  var parent: String { (path as NSString).deletingLastPathComponent }
  var favorite: Bool { star == 1 }
  var progress: Double { min(1, (pos ?? 0) / max(duration ?? 0, 1)) }
}

enum ChannelOutput: String, CaseIterable {
  case auto, stereo, left, right, mono
  var label: String {
    switch self {
    case .auto: return "自动"
    case .stereo: return "双声道立体声"
    case .left: return "仅左声道（双耳）"
    case .right: return "仅右声道（双耳）"
    case .mono: return "单声道混合"
    }
  }
}

struct MediaInfo: Decodable {
  struct Track: Decodable, Identifiable {
    var index: Int
    var lang, codec: String
    var text: Bool?
    var layout: String?
    var layoutLabel: String {
      guard let layout else { return "" }
      return " · "
        + (["1.0": "单声道", "2.0": "2.0 立体声", "5.1": "5.1 环绕声", "7.1": "7.1 环绕声"][layout] ?? layout)
    }
    var id: Int { index }
    var label: String {
      let language =
        lang == "und"
        ? "未标明" : Locale(identifier: "zh_CN").localizedString(forLanguageCode: lang) ?? lang
      return "\(index + 1) · \(language) · \(codec.uppercased())" + layoutLabel
    }
  }
  struct Shared: Decodable { let id, name: String }
  var audio, embedded: [Track]
  var shared: [Shared]?
  var external: [String]
  var choice: Choice?
  var localKey: String?
  var audioOffset: Bool?
  var channelOutput: Bool?
}

struct Choice: Codable, Equatable {
  var audio = 0
  var main = ""
  var second = ""
  var delay = 0.0
  var font = 24
}

enum LibraryError: LocalizedError {
  case address, auth, inaccessible, storage
  case service(Int)
  case insecureHTTP
  var errorDescription: String? {
    switch self {
    case .address: return "请填写完整的 http 或 https 服务器地址，例如 http://nas.local:18770"
    case .auth: return "访问码不正确或登录已过期，请重新连接。"
    case .inaccessible: return "连接失败，请检查服务器地址、网络或 Tailscale。"
    case .insecureHTTP: return "系统已拦截此 HTTP 地址，请改用 HTTPS 或受支持的私网地址。"
    case .storage: return "钥匙串不可用，请取消记住登录后重试。"
    case .service(let status): return "服务器请求失败（\(status)）"
    }
  }
}

enum Vault {
  static let query: [String: Any] = [
    kSecClass as String: kSecClassGenericPassword,
    kSecAttrAccount as String: "last-session",
    kSecAttrService as String: Bundle.main.bundleIdentifier ?? "StellarVideo",
  ]
  static func clear() { SecItemDelete(query as CFDictionary) }
  static func store(_ client: Library) throws {
    clear()
    var q = query
    q[kSecValueData as String] = try JSONEncoder().encode([
      client.base.absoluteString, client.cookie.value,
    ])
    q[kSecAttrAccessible as String] = kSecAttrAccessibleWhenUnlockedThisDeviceOnly
    guard SecItemAdd(q as CFDictionary, nil) == errSecSuccess else { throw LibraryError.storage }
  }
  static func load() -> Library? {
    var q = query
    q[kSecReturnData as String] = true
    var item: CFTypeRef?
    guard SecItemCopyMatching(q as CFDictionary, &item) == errSecSuccess,
      let data = item as? Data,
      let tuple = try? JSONDecoder().decode([String].self, from: data), tuple.count == 2,
      let base = try? Library.address(tuple[0])
    else { return nil }
    return try? Library(base: base, token: tuple[1])
  }
}

private final class NoRedirect: NSObject, URLSessionTaskDelegate {
  func urlSession(
    _ session: URLSession, task: URLSessionTask,
    willPerformHTTPRedirection response: HTTPURLResponse,
    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void
  ) {
    completionHandler(nil)
  }
}

final class Library {
  let base: URL
  let cookie: HTTPCookie
  let covers = NSCache<NSString, NSData>()
  static let session: URLSession = {
    let config = URLSessionConfiguration.ephemeral
    config.httpCookieStorage = nil
    config.httpShouldSetCookies = false
    config.urlCache = nil
    config.timeoutIntervalForRequest = 24
    return URLSession(configuration: config, delegate: NoRedirect(), delegateQueue: nil)
  }()

  static func address(_ value: String) throws -> URL {
    let trimmed = value.trimmingCharacters(in: .whitespacesAndNewlines)
    guard var parts = URLComponents(string: trimmed),
      let scheme = parts.scheme?.lowercased(), ["http", "https"].contains(scheme),
      let host = parts.host, !host.isEmpty, parts.user == nil, parts.password == nil,
      parts.path.isEmpty || parts.path == "/", parts.query == nil, parts.fragment == nil,
      (1...65535).contains(parts.port ?? 80)
    else { throw LibraryError.address }
    parts.path = ""
    guard let url = parts.url else { throw LibraryError.address }
    return url
  }

  init(base: URL, token: String) throws {
    guard
      let cookie = HTTPCookie(properties: [
        .name: "stellar", .value: token, .path: "/", .originURL: base, .domain: base.host ?? "",
      ])
    else { throw LibraryError.auth }
    self.base = base
    self.cookie = cookie
    covers.totalCostLimit = 24 * 1024 * 1024
  }

  func url(_ route: String, _ values: [String: String] = [:]) -> URL {
    let items = values.sorted { $0.key < $1.key }.map {
      URLQueryItem(name: $0.key, value: $0.value)
    }
    var parts = URLComponents(
      url: base.appendingPathComponent(route), resolvingAgainstBaseURL: false)!
    if !items.isEmpty {
      parts.queryItems = items
      parts.percentEncodedQuery = parts.percentEncodedQuery?.replacingOccurrences(
        of: "+", with: "%2B")
    }
    return parts.url!
  }

  private static func send(_ url: URL, cookie: HTTPCookie? = nil, body: [String: Any]? = nil)
    async throws -> (Data, HTTPURLResponse)
  {
    var req = URLRequest(url: url)
    if let cookie { req.setValue("stellar=" + cookie.value, forHTTPHeaderField: "Cookie") }
    if let body {
      req.httpMethod = "POST"
      req.setValue("1", forHTTPHeaderField: "X-Stellar")
      req.setValue("application/json", forHTTPHeaderField: "Content-Type")
      req.httpBody = try JSONSerialization.data(withJSONObject: body)
    }
    let (data, response): (Data, URLResponse)
    do {
      (data, response) = try await session.data(for: req)
    } catch let error as URLError where error.code == .appTransportSecurityRequiresSecureConnection
    {
      throw LibraryError.insecureHTTP
    }
    guard let http = response as? HTTPURLResponse else { throw LibraryError.inaccessible }
    if http.statusCode == 401 { throw LibraryError.auth }
    guard (200..<300).contains(http.statusCode) else { throw LibraryError.service(http.statusCode) }
    return (data, http)
  }

  static func login(address: String, code: String) async throws -> Library {
    let base = try self.address(address)
    let (_, response) = try await send(base.appendingPathComponent("login"), body: ["code": code])
    guard let header = response.value(forHTTPHeaderField: "Set-Cookie"),
      let cookie = HTTPCookie.cookies(withResponseHeaderFields: ["Set-Cookie": header], for: base)
        .first(where: { $0.name == "stellar" })
    else { throw LibraryError.auth }
    return try Library(base: base, token: cookie.value)
  }

  func get(_ route: String, _ values: [String: String]) async throws -> Data {
    try await Self.send(url(route, values), cookie: cookie).0
  }

  @discardableResult
  func post(_ route: String, _ body: [String: Any]) async throws -> Data {
    try await Self.send(url(route), cookie: cookie, body: body).0
  }

  func list(_ path: String = "", mode: String = "") async throws -> [Entry] {
    try JSONDecoder().decode([Entry].self, from: await get("list", ["path": path, "mode": mode]))
  }

  func info(_ path: String) async throws -> MediaInfo {
    try JSONDecoder().decode(MediaInfo.self, from: await get("audio-info", ["path": path]))
  }

  func asset(
    _ entry: Entry, compatible: Bool, audio: Int, offset: Int = 0, channel: ChannelOutput = .auto
  ) -> AVURLAsset {
    var values = ["path": entry.path]
    if compatible { values["audio"] = String(audio) }
    if compatible && channel != .auto { values["channel"] = channel.rawValue }
    if compatible && offset != 0 { values["offset_ms"] = String(offset) }
    return AVURLAsset(
      url: url(compatible ? "play.m3u8" : "stream", values),
      options: [AVURLAssetHTTPCookiesKey: [cookie]])
  }

  func cover(_ entry: Entry) async throws -> Data {
    var params = ["path": entry.path]
    if let ms = entry.frame_ms { params["frame_ms"] = String(ms) }
    let key = url("thumb", params).absoluteString as NSString
    if let data = covers.object(forKey: key) { return data as Data }
    let data = try await get("thumb", params)
    covers.setObject(data as NSData, forKey: key, cost: data.count)
    return data
  }
}

extension Double {
  var clock: String {
    guard isFinite, self >= 0, self < 1e9 else { return "--:--" }
    let t = Int(self)
    return t >= 3600
      ? String(format: "%02d:%02d:%02d", t / 3600, t / 60 % 60, t % 60)
      : String(format: "%02d:%02d", t / 60, t % 60)
  }
}

enum AudioSync {
  static let limits = -2000...2000
  static func normalized(_ value: Int) -> Int {
    min(2000, max(-2000, value)) / 10 * 10
  }
  static func key(base: URL, path: String, track: Int) -> String {
    "audioSync.\(base.absoluteString).\(track).\(path)"
  }

  // One video and one audio track share a clock. Clip at the movie edges
  // instead of moving the video, playback position or subtitles.
  static func shifted(_ asset: AVAsset, track: Int, milliseconds: Int) async throws -> AVComposition
  {
    let video = try await asset.loadTracks(withMediaType: .video)
    let audio = try await asset.loadTracks(withMediaType: .audio)
    let duration = try await asset.load(.duration)
    guard let picture = video.first, audio.indices.contains(track), duration.isNumeric else {
      throw LibraryError.inaccessible
    }
    let result = AVMutableComposition()
    let offset = CMTime(value: Int64(milliseconds), timescale: 1000)
    for source in [picture, audio[track]] {
      let isVideo = source.mediaType == .video
      let shift = isVideo ? CMTime.zero : offset
      let range = try await source.load(.timeRange)
      let start = max(range.start, CMTime.zero - shift)
      let end = min(range.end, duration - shift)
      guard end > start,
        let target = result.addMutableTrack(
          withMediaType: source.mediaType, preferredTrackID: kCMPersistentTrackID_Invalid)
      else { throw LibraryError.inaccessible }
      try target.insertTimeRange(CMTimeRange(start: start, end: end), of: source, at: start + shift)
      if isVideo { target.preferredTransform = try await source.load(.preferredTransform) }
    }
    return result
  }
}
