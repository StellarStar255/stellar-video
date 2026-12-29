import AVFoundation
import XCTest

@testable import StellarVideo

final class LibraryTests: XCTestCase {
  func testOriginAndQuery() throws {
    for value in [
      "file:///tmp/a", "http://name@nas.local", "http://nas.local/sub", "http://nas.local/#secret",
      "https://bad.local?x=1", "http://nas.local:99999",
    ] {
      XCTAssertThrowsError(try Library.address(value))
    }
    let base = try Library.address(" https://media.example.invalid:8443/ ")
    let api = try Library(base: base, token: "synthetic")
    let url = api.url("stream", ["path": "Clips/天 & 绿+蓝 #%?.mp4"])
    XCTAssertTrue(url.absoluteString.contains("%2B"))
    XCTAssertEqual(
      URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems?.first?.value,
      "Clips/天 & 绿+蓝 #%?.mp4")
    XCTAssertFalse(url.absoluteString.contains(api.cookie.value))
  }
  func testCues() {
    let data = Data(
      "WEBVTT\r\n\r\n00:00:02.123 --> 00:00:04.500 align:center\r\n<b>Lake</b>\r\n蓝色\r\n".utf8)
    let cues = Cue.parse(data, offset: 90)
    XCTAssertEqual(cues, [Cue(begin: 92.123, end: 94.5, text: "Lake\n蓝色")])
    XCTAssertEqual(
      Cue.parse(Data("1\n00:00:02,000 --> 00:00:05,000\nRiver".utf8)).first?.text, "River")
    XCTAssertEqual(
      Cue.parse(Data(#"Dialogue: 0,0:00:01.00,0:00:03.20,Default,,0,0,0,,{\i1}One\NTwo"#.utf8))
        .first?.text, "One\nTwo")
    XCTAssertTrue(Cue.parse(Data("invalid".utf8)).isEmpty)
  }
  func testChannelOutput() throws {
    let base = try Library.address("https://media.example.invalid")
    let api = try Library(base: base, token: "synthetic")
    let source = Entry(path: "Lake/Dawn.mp4", name: "Dawn.mp4")
    for mode in ChannelOutput.allCases {
      let asset = api.asset(source, compatible: true, audio: 1, offset: -30, channel: mode)
      let items = URLComponents(url: asset.url, resolvingAgainstBaseURL: false)?.queryItems
      XCTAssertEqual(
        items?.first { $0.name == "channel" }?.value, mode == .auto ? nil : mode.rawValue)
      XCTAssertEqual(items?.first { $0.name == "audio" }?.value, "1")
      XCTAssertEqual(items?.first { $0.name == "offset_ms" }?.value, "-30")
    }
  }
  func testAudioOffset() throws {
    let base = try Library.address("https://media.example.invalid")
    let other = try Library.address("https://other.example.invalid")
    let key = AudioSync.key(base: base, path: "Clips/Sea", track: 0)
    XCTAssertNotEqual(key, AudioSync.key(base: other, path: "Clips/Sea", track: 0))
    XCTAssertNotEqual(key, AudioSync.key(base: base, path: "Clips/Sky", track: 0))
    XCTAssertNotEqual(key, AudioSync.key(base: base, path: "Clips/Sea", track: 1))
    for ms in stride(from: -2000, through: 2000, by: 10) {
      XCTAssertEqual(AudioSync.normalized(ms), ms)
    }
    XCTAssertEqual(AudioSync.normalized(-2010), -2000)
    XCTAssertEqual(AudioSync.normalized(3000), 2000)
  }
  func testTime() {
    XCTAssertEqual(Double.nan.clock, "--:--")
    XCTAssertEqual(3610.5.clock, "01:00:10")
  }

  @MainActor
  func testIndependentAudioTracks() async throws {
    let url = FileManager.default.temporaryDirectory.appendingPathComponent(
      UUID().uuidString + ".caf")
    defer { try? FileManager.default.removeItem(at: url) }
    let format = try XCTUnwrap(AVAudioFormat(standardFormatWithSampleRate: 48000, channels: 1))
    do {
      let file = try AVAudioFile(forWriting: url, settings: format.settings)
      let buffer = try XCTUnwrap(AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 48000))
      buffer.frameLength = 48000
      try file.write(from: buffer)
    }
    let asset = AVURLAsset(url: url)
    let sources = try await asset.loadTracks(withMediaType: .audio)
    let source = try XCTUnwrap(sources.first)
    let mix = AVMutableComposition()
    for _ in 0..<2 {
      let t = try XCTUnwrap(
        mix.addMutableTrack(withMediaType: .audio, preferredTrackID: kCMPersistentTrackID_Invalid))
      try t.insertTimeRange(
        CMTimeRange(start: .zero, duration: CMTime(value: 1, timescale: 1)), of: source, at: .zero)
    }
    let item = AVPlayerItem(asset: mix)
    let player = AVPlayer(playerItem: item)
    defer { player.replaceCurrentItem(with: nil) }
    for _ in 0..<100 where item.status == .unknown {
      try await Task.sleep(for: .milliseconds(50))
    }
    XCTAssertEqual(item.status, .readyToPlay)
    XCTAssertEqual(item.tracks.count, 2)
    for track in item.tracks { track.isEnabled = true }
    XCTAssertTrue(item.tracks.allSatisfy { $0.isEnabled })
    XCTAssertTrue(PlayerModel.isolateFirstAudio(item, expected: 2))
    XCTAssertEqual(item.tracks.map { $0.isEnabled }, [true, false])
    XCTAssertFalse(PlayerModel.isolateFirstAudio(item, expected: 3))
    item.tracks.first?.isEnabled = false
    XCTAssertFalse(PlayerModel.isolateFirstAudio(item, expected: 2))
  }
}
