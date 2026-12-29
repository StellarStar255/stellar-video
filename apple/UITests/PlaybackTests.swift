import XCTest

final class PlaybackTests: XCTestCase {
  func testLibraryAndPlayback() throws {
    let app = XCUIApplication()
    app.launchArguments.append("-FixtureLibrary")
    app.launch()
    continueAfterFailure = false
    let address = app.textFields["address"]
    let code = app.secureTextFields["code"]
    XCTAssertTrue(address.waitForExistence(timeout: 8))
    address.tap()
    address.typeText("http://127.0.0.1:18979")
    code.tap()
    code.typeText("fixture-only")
    app.buttons["connect"].tap()
    let folder = app.buttons["Atlas"]
    if folder.waitForExistence(timeout: 3) { folder.tap() }
    let video = app.buttons["播放 Alpine Echo"]
    XCTAssertTrue(video.waitForExistence(timeout: 10))
    capture("Library")
    video.tap()
    let pause = app.buttons["playPause"]
    XCTAssertTrue(pause.waitForExistence(timeout: 20))
    sleep(1)
    pause.tap()
    capture("Paused")
    app.buttons["前进十五秒"].tap()
    sleep(1)
    app.buttons["tracks"].tap()
    sleep(1)

    XCTAssertTrue(app.buttons["done"].waitForExistence(timeout: 4))
    let offset = app.staticTexts["syncValue"].firstMatch
    let reset = app.buttons["syncReset"]
    XCTAssertTrue(reset.waitForExistence(timeout: 3))
    if reset.isEnabled { reset.tap() }
    app.buttons["syncLater"].tap()
    XCTAssertEqual(offset.label, "延后 10 毫秒")
    sleep(1)
    let channel = app.buttons["channelChoice"]
    XCTAssertTrue(channel.exists)
    channel.tap()
    let left = app.buttons["仅左声道（双耳）"].firstMatch
    XCTAssertTrue(left.waitForExistence(timeout: 4))
    left.tap()
    sleep(1)
    capture("Channels")
    channel.tap()
    app.buttons["自动"].firstMatch.tap()
    sleep(1)
    capture("Tracks")
    let sound = app.buttons["soundChoice"]
    XCTAssertTrue(sound.exists)
    do {
      sound.tap()
      let alternate = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "2 ·"))
        .firstMatch
      XCTAssertTrue(alternate.waitForExistence(timeout: 4))
      alternate.tap()
    }
    if reset.isEnabled { reset.tap() }
    app.buttons["syncEarlier"].tap()
    XCTAssertEqual(offset.label, "提前 10 毫秒")
    sleep(1)
    reset.tap()
    XCTAssertEqual(offset.label, "0 毫秒")
    let secondary = app.buttons["secondChoice"]
    XCTAssertTrue(secondary.exists)
    do {
      secondary.tap()
      let chinese = app.buttons.matching(NSPredicate(format: "label CONTAINS %@", ".zh.srt"))
        .firstMatch
      XCTAssertTrue(chinese.waitForExistence(timeout: 4))
      chinese.tap()
    }
    app.buttons["done"].tap()
    XCTAssertTrue(pause.waitForExistence(timeout: 15))
    capture("SecondAudio")
    app.buttons["mode"].tap()
    XCTAssertTrue(pause.waitForExistence(timeout: 20))
    sleep(2)
    capture("Direct")
    pause.tap()
    sleep(2)
    XCTAssertTrue(app.buttons["返回视频库"].waitForExistence(timeout: 3))
    app.buttons["返回视频库"].tap()
    XCTAssertTrue(video.waitForExistence(timeout: 10))
    video.tap()
    XCTAssertTrue(pause.waitForExistence(timeout: 18))
    pause.tap()
    let time = app.staticTexts["position"].firstMatch.label
    XCTAssertGreaterThanOrEqual(Int(time.split(separator: ":").last ?? "") ?? 0, 14)
    capture("Resume")
    app.buttons["tracks"].tap()
    XCTAssertTrue(offset.waitForExistence(timeout: 4))
    XCTAssertEqual(offset.label, "延后 10 毫秒")
    reset.tap()
    app.buttons["done"].tap()
    app.buttons["返回视频库"].tap()
  }
  func capture(_ name: String) {
    let attachment = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
    attachment.name = name
    attachment.lifetime = .keepAlways
    add(attachment)
  }
}
