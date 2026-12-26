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
  func testTime() {
    XCTAssertEqual(Double.nan.clock, "--:--")
    XCTAssertEqual(3610.5.clock, "01:00:10")
  }
}
