import AVKit
import SwiftUI

@MainActor final class PlayerModel: ObservableObject {
  let library: Library
  let entry: Entry
  let player = AVPlayer()
  let session = UUID().uuidString
  @Published var aspect: CGFloat = 16 / 9
  @Published var position = 0.0
  @Published var duration = 0.0
  @Published var rate: Float = 1
  @Published var playing = true
  @Published var loading = true
  @Published var finished = false
  @Published var compatible = false
  @Published var choice = Choice()
  @Published private(set) var offset = 0
  @Published private(set) var channel: ChannelOutput = .auto
  private var preferredHLS = false
  private var channelKey: String { offsetKey + ".channel" }

  func setChannel(_ output: ChannelOutput) {
    guard !stopped, info?.channelOutput == true, output != channel else { return }
    if output == .auto {
      UserDefaults.standard.removeObject(forKey: channelKey)
    } else {
      UserDefaults.standard.set(output.rawValue, forKey: channelKey)
    }
    load(hls: preferredHLS)
  }

  func switchMode() {
    if channel != .auto {
      setChannel(.auto)
      return
    }
    if compatible { choice.audio = 0 }
    load(hls: !compatible)
  }

  private var appliedOffset = 0
  private var adjustment: Task<Void, Never>?
  private var preparation: Task<Void, Never>?
  private var offsetKey: String {
    AudioSync.key(base: library.base, path: info?.localKey ?? entry.path, track: choice.audio)
  }

  func adjust(_ value: Int) {
    guard !stopped else { return }
    offset = AudioSync.normalized(value)
    if offset == 0 {
      UserDefaults.standard.removeObject(forKey: offsetKey)
    } else {
      UserDefaults.standard.set(offset, forKey: offsetKey)
    }
    adjustment?.cancel()
    guard offset != appliedOffset else { return }
    adjustment = Task { [weak self] in
      do { try await Task.sleep(for: .milliseconds(350)) } catch { return }
      guard let self, !self.stopped else { return }
      self.load(hls: self.preferredHLS)
    }
  }
  @Published var info: MediaInfo?
  @Published var captions = [Caption]()
  @Published var lines = ["", ""]
  @Published var failure = ""
  @Published var warning = ""
  @Published var link: URL?
  @Published var pip: AVPictureInPictureController?
  private var revision = 0
  private var ready = false
  private var stopped = false
  private var didPlay = false
  private var fallbackTried = false
  private var startTime = Date()
  private var lastSave = Date()
  private var lastHeartbeat = Date.distantPast
  private var saveTask: Task<Void, Never>?
  private var leaseTask: Task<Void, Never>?
  private var subtitleTask: Task<Void, Never>?
  private var cueCache = [String: [Cue]]()
  private var windowKey = ""
  private var previousChoice: Choice?
  private var saveFailed = false
  private var localIDs = Set<String>()

  init(library: Library, entry: Entry) {
    self.library = library
    self.entry = entry
    position = entry.pos ?? 0
    duration = entry.duration ?? 0
  }

  func run() async {
    #if os(iOS)
      let audio = AVAudioSession.sharedInstance()
      try? audio.setCategory(.playback, mode: .moviePlayback)
      try? audio.setActive(true)
    #endif
    do {
      let metadata = try await library.info(entry.path)
      guard !stopped else { return }
      info = metadata
      captions = Caption.tracks(metadata)
      choice = metadata.choice ?? Choice()
      if !metadata.audio.indices.contains(choice.audio) { choice.audio = 0 }
      if metadata.choice == nil { choice.main = captions.first?.id ?? "" }
      if !captions.contains(where: { $0.id == choice.main }) { choice.main = "" }
      if !captions.contains(where: { $0.id == choice.second }) { choice.second = "" }
      previousChoice = choice
    } catch { warning = "无法读取音轨信息，尝试直接播放。" }
    guard !stopped else { return }
    let ext = (entry.name as NSString).pathExtension.lowercased()
    let codec = info?.audio.first?.codec ?? ""
    load(
      hls: choice.audio != 0 || !["mp4", "mov", "m4v"].contains(ext)
        || ["dts", "truehd", "vorbis", "opus"].contains(codec))
    while !Task.isCancelled && !stopped {
      tick()
      do { try await Task.sleep(for: .milliseconds(160)) } catch { break }
    }
  }

  func retry() { load(hls: preferredHLS) }

  private func load(hls requested: Bool) {
    guard !stopped else { return }
    adjustment?.cancel()
    preparation?.cancel()
    if ready { persist() }
    didPlay = false
    revision += 1
    seeking = false
    ready = false
    loading = true
    finished = false
    failure = ""
    preferredHLS = requested
    channel =
      info?.channelOutput == true
      ? ChannelOutput(rawValue: UserDefaults.standard.string(forKey: channelKey) ?? "") ?? .auto
      : .auto
    let hls = requested || channel != .auto
    compatible = hls
    startTime = Date()
    player.pause()
    offset = AudioSync.normalized(UserDefaults.standard.integer(forKey: offsetKey))
    appliedOffset = offset
    player.replaceCurrentItem(with: nil)
    if hls && offset != 0 && info?.audioOffset != true {
      loading = false
      failure = "服务器尚未支持音画同步，请更新服务或将声音恢复为 0 毫秒。"
      return
    }
    let asset = library.asset(
      entry, compatible: hls, audio: choice.audio, offset: offset, channel: channel)
    if !hls && offset != 0 {
      let id = revision
      let track = choice.audio
      let value = offset
      preparation = Task { [weak self] in
        do {
          let shifted = try await AudioSync.shifted(asset, track: track, milliseconds: value)
          guard let self, self.revision == id, !Task.isCancelled else { return }
          self.player.replaceCurrentItem(with: AVPlayerItem(asset: shifted))
        } catch {
          guard let self, self.revision == id, !Task.isCancelled else { return }
          self.failed()
        }
      }
      return
    }
    let item = AVPlayerItem(asset: asset)
    item.preferredForwardBufferDuration = hls ? 12 : 0
    player.replaceCurrentItem(with: item)
  }

  private func failed() {
    if !compatible && !fallbackTried {
      fallbackTried = true
      load(hls: true)
    } else {
      loading = false
      failure = "播放失败，请检查连接或切换播放方式。"
      player.pause()
    }
  }

  // MP4 can expose independent sound tracks with no audible selection
  // group. AVPlayer mixes all enabled tracks in that case. Direct mode
  // uses the first stream. Other selections are mapped individually by HLS.
  static func isolateFirstAudio(_ item: AVPlayerItem, expected: Int?) -> Bool {
    let tracks = item.tracks.filter { $0.assetTrack?.mediaType == .audio }
    guard let first = tracks.first else { return (expected ?? 0) == 0 }
    guard first.isEnabled, tracks.count >= (expected ?? 0) else { return false }
    for track in tracks.dropFirst() where track.isEnabled {
      track.isEnabled = false
    }
    return first.isEnabled && !tracks.dropFirst().contains(where: { $0.isEnabled })
  }

  private func checkAudio(_ item: AVPlayerItem) -> Bool {
    if compatible { return true }
    guard Self.isolateFirstAudio(item, expected: appliedOffset == 0 ? info?.audio.count : 1) else {
      load(hls: true)
      return false
    }
    return true
  }

  private func tick() {
    guard failure.isEmpty else { return }
    guard let item = player.currentItem else {
      if loading && Date().timeIntervalSince(startTime) > 35 { failed() }
      return
    }
    if Date().timeIntervalSince(lastHeartbeat) > 20 { heartbeat() }
    if item.status == .failed || player.status == .failed {
      failed()
      return
    }
    if !ready {
      if Date().timeIntervalSince(startTime) > 35 {
        failed()
        return
      }
      guard item.status == .readyToPlay else { return }
      let seconds = item.duration.seconds
      guard seconds.isFinite && seconds > 0 else { return }
      guard checkAudio(item) else { return }
      duration = seconds
      ready = true
      if position >= duration { position = 0 }
      seek(position)
      return
    }
    guard !seeking, checkAudio(item) else { return }
    let dimensions = item.presentationSize
    if dimensions.height > 0, dimensions.width > 0 {
      let ratio = dimensions.width / dimensions.height
      if aspect != ratio { aspect = ratio }
    }
    let t = player.currentTime().seconds
    guard t.isFinite, t >= 0 else { return }
    if position != t { position = t }
    if player.timeControlStatus == .playing { didPlay = true }
    let buffering = playing && player.timeControlStatus == .waitingToPlayAtSpecifiedRate
    if loading != buffering {
      loading = buffering
      startTime = Date()
    }
    if buffering && Date().timeIntervalSince(startTime) > 35 {
      failed()
      return
    }
    if playing && t > 0 && t >= duration - 0.08 && player.rate == 0 && !loading {
      playing = false
      finished = true
      persist()
    } else if playing && didPlay && player.timeControlStatus == .paused && t > 0 && !loading {
      // System media controls and audio interruptions can pause AVPlayer.
      playing = false
      persist()
    } else if !playing && player.timeControlStatus == .playing {
      playing = true
      finished = false
    }
    if playing && Date().timeIntervalSince(lastSave) > 8 { persist() }
    updateCaptions()
  }

  private var seeking = false
  func seek(_ time: Double) {
    guard ready, !stopped else { return }
    revision += 1
    let id = revision
    let target = min(max(0, time), max(duration - 0.04, 0))
    position = target
    seeking = true
    finished = false
    let tolerance = CMTime(seconds: 0.05, preferredTimescale: 600)
    player.seek(
      to: CMTime(seconds: target, preferredTimescale: 600), toleranceBefore: tolerance,
      toleranceAfter: tolerance
    ) { [weak self] ok in
      Task { @MainActor in
        guard let self, self.revision == id, !self.stopped else { return }
        self.seeking = false
        self.loading = false
        guard ok else {
          self.failed()
          return
        }
        guard let item = self.player.currentItem, self.checkAudio(item) else { return }
        if self.playing { self.player.playImmediately(atRate: self.rate) } else { self.persist() }
      }
    }
  }
  func toggle() {
    guard failure.isEmpty else { return }
    playing.toggle()
    if playing {
      if finished { seek(0) } else if ready && !seeking { player.playImmediately(atRate: rate) }
    } else {
      player.pause()
      persist()
    }
  }
  func speed(_ speed: Float) {
    rate = speed
    if playing && ready && !seeking { player.rate = speed }
  }

  func audio(_ index: Int) {
    guard index != choice.audio else { return }
    choice.audio = index
    load(hls: index != 0 || preferredHLS)
  }

  private func enqueue(_ route: String, _ body: [String: Any]) {
    let previous = saveTask
    saveTask = Task {
      await previous?.value
      do {
        try await library.post(route, body)
        if route == "save" { saveFailed = false }
      } catch {
        if route == "save" { saveFailed = true }
        warning = route == "save" ? "观看进度未保存，请检查连接。" : "音轨或字幕选择未保存。"
      }
    }
  }
  func persist() {
    guard ready, !seeking, didPlay, !stopped, duration > 0, position.isFinite else { return }
    lastSave = Date()
    enqueue(
      "save",
      [
        "path": entry.path, "pos": finished ? 0 : position, "duration": duration,
        "frame_ms": min(
          604_800_000, Int((max(0, finished ? duration - 0.04 : position) * 1000).rounded())),
      ])
  }
  func saveChoice() {
    guard previousChoice != nil, previousChoice != choice else { return }
    previousChoice = choice
    enqueue(
      "choice",
      [
        "path": entry.path, "audio": choice.audio,
        "main": localIDs.contains(choice.main) ? "" : choice.main,
        "second": localIDs.contains(choice.second) ? "" : choice.second,
        "delay": choice.delay, "font": choice.font,
      ])
  }

  private func heartbeat(release: Bool = false) {
    lastHeartbeat = Date()
    let previous = leaseTask
    leaseTask = Task {
      await previous?.value
      do {
        let data = try await library.post(
          "playing", ["path": entry.path, "session": session, "release": release])
        if !release, let result = try JSONSerialization.jsonObject(with: data) as? [String: String],
          let id = result["movie_id"],
          var parts = URLComponents(url: library.base, resolvingAgainstBaseURL: false)
        {
          parts.path = "/"
          parts.fragment = "watch/\(id)/\(entry.name)"
          link = parts.url
        }
      } catch { if !release { link = nil } }
    }
  }
  func stop() {
    guard !stopped else { return }
    persist()
    saveChoice()
    stopped = true
    adjustment?.cancel()
    preparation?.cancel()
    revision += 1
    subtitleTask?.cancel()
    heartbeat(release: true)
    pip?.stopPictureInPicture()
    player.pause()
    player.replaceCurrentItem(with: nil)
    #if os(iOS)
      try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
    #endif
  }
  func finish() async -> String {
    stop()
    await saveTask?.value
    return saveFailed ? "本次观看进度保存失败。" : ""
  }

  func importFile(_ url: URL) {
    let access = url.startAccessingSecurityScopedResource()
    defer { if access { url.stopAccessingSecurityScopedResource() } }
    do {
      let values = try url.resourceValues(forKeys: [.fileSizeKey])
      guard let size = values.fileSize, size <= 5_000_000 else {
        warning = "字幕不能超过 5 MB。"
        return
      }
      let cues = Cue.parse(try Data(contentsOf: url))
      guard !cues.isEmpty else {
        warning = "请选择有效的 SRT、VTT 或 ASS 字幕。"
        return
      }
      let key = "local:" + UUID().uuidString
      localIDs.insert(key)
      captions.append(Caption(key, "本次 · " + url.lastPathComponent))
      cueCache[key] = cues
      if choice.main.isEmpty { choice.main = key } else { choice.second = key }
    } catch { warning = "字幕读取失败。" }
  }

  private func updateCaptions() {
    let time = position - choice.delay
    let window = max(0, Int(time) / 120 * 120)
    let selected = [choice.main, choice.second]
    let needed = selected.compactMap { key in captions.first(where: { $0.id == key }) }
    func cacheID(_ c: Caption) -> String { c.embedded == nil ? c.id : "\(c.id)/\(window)" }
    let cacheKeys = needed.map(cacheID)
    let key = cacheKeys.joined(separator: "|")
    if key != windowKey {
      windowKey = key
      subtitleTask?.cancel()
      cueCache = cueCache.filter { localIDs.contains($0.key) || cacheKeys.contains($0.key) }
      subtitleTask = Task {
        for (track, cache) in zip(needed, cacheKeys) where cueCache[cache] == nil {
          do {
            let cues = try await track.fetch(library, video: entry.path, window: window)
            guard !Task.isCancelled else { return }
            cueCache[cache] = cues
          } catch { if !Task.isCancelled { warning = "字幕读取失败，请重新选择。" } }
        }
      }
    }
    let result = selected.map { id -> String in
      guard let track = needed.first(where: { $0.id == id }), let cues = cueCache[cacheID(track)]
      else { return "" }
      return cues.filter { $0.begin <= time && time < $0.end }.map(\.text).joined(separator: "\n")
    }
    if lines != result { lines = result }
  }
}
