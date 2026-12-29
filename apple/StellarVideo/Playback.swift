import AVKit
import SwiftUI
import UniformTypeIdentifiers

#if os(iOS)
  final class PlayerSurface: UIView {
    override class var layerClass: AnyClass { AVPlayerLayer.self }
  }
  struct Picture: UIViewRepresentable {
    let model: PlayerModel
    func makeUIView(context: Context) -> PlayerSurface {
      let view = PlayerSurface()
      let layer = view.layer as! AVPlayerLayer
      layer.player = model.player
      if AVPictureInPictureController.isPictureInPictureSupported() {
        DispatchQueue.main.async { model.pip = AVPictureInPictureController(playerLayer: layer) }
      }
      return view
    }
    func updateUIView(_ view: PlayerSurface, context: Context) {}
  }
  struct OutputPicker: UIViewRepresentable {
    func makeUIView(context: Context) -> AVRoutePickerView {
      let picker = AVRoutePickerView()
      picker.tintColor = .white
      picker.prioritizesVideoDevices = true
      return picker
    }
    func updateUIView(_ view: AVRoutePickerView, context: Context) {}
  }
#else
  struct Picture: NSViewRepresentable {
    let model: PlayerModel
    func makeNSView(context: Context) -> NSView {
      let view = NSView()
      view.wantsLayer = true
      view.layer = AVPlayerLayer(player: model.player)
      return view
    }
    func updateNSView(_ view: NSView, context: Context) {}
  }
  struct OutputPicker: NSViewRepresentable {
    let player: AVPlayer
    func makeNSView(context: Context) -> AVRoutePickerView {
      let picker = AVRoutePickerView()
      picker.player = player
      return picker
    }
    func updateNSView(_ view: AVRoutePickerView, context: Context) {}
  }
#endif

struct PlaybackScreen: View {
  @StateObject private var model: PlayerModel
  let close: (String) -> Void
  @State private var controls = true
  @State private var settings = false
  @State private var closing = false
  @State private var drag: Double?
  @State private var sliding = false
  @State private var hideTask: Task<Void, Never>?
  @State private var oldSpeed: Float?
  @Environment(\.scenePhase) private var phase
  init(library: Library, entry: Entry, close: @escaping (String) -> Void) {
    self.close = close
    _model = StateObject(wrappedValue: PlayerModel(library: library, entry: entry))
  }
  var body: some View {
    GeometryReader { geo in
      ZStack {
        Color.black.ignoresSafeArea()
        Picture(model: model).allowsHitTesting(false)
        if controls {
          LinearGradient(
            colors: [.black.opacity(0.85), .clear, .clear, .black.opacity(0.9)], startPoint: .top,
            endPoint: .bottom
          )
          .ignoresSafeArea().allowsHitTesting(false)
        }
        gestureArea
        subtitles(size: geo.size)
        if controls || !model.failure.isEmpty || closing {
          VStack(spacing: 0) {
            HStack(spacing: 12) {
              Button(action: leave) {
                Image(systemName: "chevron.left").frame(width: 36, height: 44).contentShape(
                  Rectangle())
              }.accessibilityLabel("返回视频库")
              Text(model.entry.title).font(.headline).lineLimit(1)
              Spacer()
              if let url = model.link {
                ShareLink(item: url) {
                  Image(systemName: "square.and.arrow.up").frame(width: 34, height: 44)
                    .contentShape(Rectangle())
                }.accessibilityLabel("分享链接")
              }
              Button {
                settings = true
              } label: {
                Image(systemName: "slider.horizontal.3").frame(width: 40, height: 44).contentShape(
                  Rectangle())
              }
              .accessibilityLabel("音轨与字幕").accessibilityIdentifier("tracks")
            }
            Spacer()
            if !model.warning.isEmpty {
              Button {
                model.warning = ""
              } label: {
                Text(model.warning).font(.caption).padding(6).background(
                  .black.opacity(0.7), in: Capsule())
              }
            }
            timeline
            bottom
          }.padding(.horizontal, 16).padding(.vertical, 6)
        }
        if !model.failure.isEmpty {
          VStack(spacing: 12) {
            Text(model.failure).font(.callout)
            HStack {
              if model.offset != 0 { Button("恢复同步默认值") { model.adjust(0) } }
              Button("重试") { model.retry() }
              Button(model.channel != .auto ? "自动声道" : (model.compatible ? "原画直放" : "兼容转码")) {
                model.switchMode()
              }
            }.buttonStyle(.bordered)
          }.padding().background(Color.panel, in: RoundedRectangle(cornerRadius: 16))
        } else if model.loading || closing {
          ProgressView().tint(.white).allowsHitTesting(false)
        } else if controls {
          HStack(spacing: 32) {
            Button {
              skip(-10)
            } label: {
              Image(systemName: "gobackward.10").font(.title).frame(width: 48, height: 48)
                .contentShape(Rectangle())
            }.accessibilityLabel("后退十秒")
            Button {
              model.toggle()
              show()
            } label: {
              Image(
                systemName: model.finished
                  ? "arrow.counterclockwise" : model.playing ? "pause.fill" : "play.fill"
              )
              .font(.title).frame(width: 62, height: 62).contentShape(Rectangle()).background(
                .black.opacity(0.5), in: Circle())
            }.accessibilityLabel(model.playing ? "暂停" : "播放").accessibilityIdentifier("playPause")
              .keyboardShortcut(.space, modifiers: [])
            Button {
              skip(15)
            } label: {
              Image(systemName: "goforward.15").font(.title).frame(width: 48, height: 48)
                .contentShape(Rectangle())
            }.accessibilityLabel("前进十五秒")
          }.shadow(radius: 5)
        }
        if oldSpeed != nil { Text("2×").padding(10).background(.black.opacity(0.6), in: Capsule()) }
      }
      .foregroundStyle(.white).buttonStyle(.plain)
    }
    .sheet(isPresented: $settings) { TrackSheet(model: model).preferredColorScheme(.dark) }
    .onChange(of: settings) { _, open in if !open { show() } }
    .onChange(of: model.choice) { _, _ in model.saveChoice() }
    .onChange(of: model.loading) { _, loading in if !loading { show() } }
    .onChange(of: model.playing) { _, _ in show() }
    .onChange(of: phase) { _, p in
      if p != .active { model.persist() }
      #if os(iOS)
        UIApplication.shared.isIdleTimerDisabled = p == .active
      #endif
    }
    .task { await model.run() }
    .onDisappear {
      hideTask?.cancel()
      model.stop()
      #if os(iOS)
        UIApplication.shared.isIdleTimerDisabled = false
      #endif
    }
    #if os(iOS)
      .statusBarHidden(!controls)
      .persistentSystemOverlays(controls ? .automatic : .hidden)
      .onAppear { UIApplication.shared.isIdleTimerDisabled = true }
    #else
      .onHover { if $0 { show() } }
      .onExitCommand { leave() }
      .onMoveCommand { direction in
        if direction == .right { skip(15) }
        if direction == .left { skip(-10) }
      }
    #endif
  }

  var gestureArea: some View {
    Color.clear.contentShape(Rectangle())
      .onTapGesture(count: 2) {
        model.toggle()
        show()
      }
      .onTapGesture { if controls { controls = false } else { show() } }
      .gesture(
        DragGesture(minimumDistance: 24).onChanged { v in
          guard abs(v.translation.width) > abs(v.translation.height), model.duration > 0 else {
            return
          }
          sliding = true
          drag = min(model.duration, max(0, model.position + Double(v.translation.width) / 5))
          show()
        }.onEnded { _ in finishScrub() }
      )
      .onLongPressGesture(
        minimumDuration: 0.45,
        perform: {
          guard model.playing, !sliding else { return }
          oldSpeed = model.rate
          model.speed(2)
        },
        onPressingChanged: { pressing in
          if !pressing, let oldSpeed {
            model.speed(oldSpeed)
            self.oldSpeed = nil
          }
        })
  }
  func subtitles(size: CGSize) -> some View {
    let aspect = model.aspect
    let width = size.width
    let gap = max(0, (size.height - width / aspect) / 2)
    return VStack(spacing: 3) {
      Spacer()
      ForEach(0..<2, id: \.self) { i in
        if !model.lines[i].isEmpty {
          Text(model.lines[i]).multilineTextAlignment(.center)
            .font(
              .system(
                size: CGFloat(model.choice.font) * (width < 600 ? 0.72 : 1) * (i == 0 ? 1 : 0.88),
                weight: .medium)
            )
            .foregroundStyle(i == 0 ? Color.white : Color.yellow)
            .shadow(color: .black, radius: 2, y: 1)
            .padding(.horizontal, 5).background(
              .black.opacity(0.48), in: RoundedRectangle(cornerRadius: 4))
        }
      }
    }.padding(.bottom, max(controls ? 104 : 18, gap > 100 ? gap - 86 : gap + 12)).padding(
      .horizontal, 14
    ).allowsHitTesting(false)
  }
  var timeline: some View {
    HStack(spacing: 8) {
      Text((drag ?? model.position).clock).accessibilityIdentifier("position")
      Slider(
        value: Binding(
          get: { min(drag ?? model.position, max(1, model.duration)) }, set: { drag = $0 }),
        in: 0...max(1, model.duration),
        onEditingChanged: { editing in
          sliding = editing
          if editing { show() } else { finishScrub() }
        }
      ).tint(.sea).accessibilityLabel("播放进度")
      Text(model.duration.clock)
    }.font(.caption.monospacedDigit()).frame(height: 34)
  }
  var bottom: some View {
    HStack(spacing: 16) {
      Button {
        model.switchMode()
        show()
      } label: {
        Text(model.channel != .auto ? "恢复自动声道" : (model.compatible ? "兼容转码" : "原画直放")).font(
          .caption.bold()
        ).foregroundStyle(Color.sea)
      }.accessibilityIdentifier("mode")
      Spacer()
      Menu {
        ForEach([0.5, 0.75, 1, 1.25, 1.5, 1.75, 2] as [Float], id: \.self) { speed in
          Button(String(format: "%g×", speed)) {
            model.speed(speed)
            show()
          }
        }
      } label: {
        Text(String(format: "%g×", model.rate)).font(.callout.bold())
      }
      .menuStyle(.borderlessButton).fixedSize().accessibilityLabel("播放速度")
      #if os(iOS)
        OutputPicker().frame(width: 36, height: 36).contentShape(Rectangle())
        if let pip = model.pip {
          Button {
            if pip.isPictureInPictureActive {
              pip.stopPictureInPicture()
            } else if pip.isPictureInPicturePossible {
              pip.startPictureInPicture()
            } else {
              model.warning = "当前视频暂时无法开启画中画。"
            }
          } label: {
            Image(systemName: "pip.enter").frame(width: 36, height: 40).contentShape(Rectangle())
          }.accessibilityLabel("画中画")
        }
      #else
        OutputPicker(player: model.player).frame(width: 34, height: 34).contentShape(Rectangle())
        Button {
          NSApp.keyWindow?.toggleFullScreen(nil)
        } label: {
          Image(systemName: "arrow.up.left.and.arrow.down.right")
        }.accessibilityLabel("全屏")
      #endif
    }.frame(height: 40)
  }

  func show() {
    controls = true
    hideTask?.cancel()
    hideTask = Task {
      try? await Task.sleep(for: .seconds(4))
      if !Task.isCancelled && model.playing && !settings && !sliding && model.failure.isEmpty
        && !model.loading
      {
        controls = false
      }
    }
  }
  func skip(_ delta: Double) {
    model.seek(model.position + delta)
    show()
  }
  func finishScrub() {
    if let drag { model.seek(drag) }
    drag = nil
    sliding = false
    show()
  }
  func leave() {
    guard !closing else { return }
    closing = true
    Task { close(await model.finish()) }
  }
}

struct TrackSheet: View {
  @ObservedObject var model: PlayerModel
  @Environment(\.dismiss) var dismiss
  @State private var choosing = false
  @State private var previewOffset: Double?
  private var value: Int { previewOffset.map { Int($0.rounded()) } ?? model.offset }
  private var offsetLabel: String {
    if value == 0 { return "0 毫秒" }
    return (value > 0 ? "延后 " : "提前 ") + String(abs(value)) + " 毫秒"
  }
  private var syncControls: some View {
    Section {
      HStack {
        Text("音画同步")
        Spacer()
        Text(offsetLabel).monospacedDigit().foregroundStyle(Color.sea)
          .accessibilityIdentifier("syncValue")
      }
      Slider(
        value: Binding(get: { Double(value) }, set: { previewOffset = $0 }),
        in: -2000...2000, step: 10,
        onEditingChanged: { editing in
          if !editing, let ms = previewOffset {
            model.adjust(Int(ms.rounded()))
            previewOffset = nil
          }
        }
      ).tint(.sea).accessibilityLabel("声音偏移").accessibilityValue(offsetLabel)
      HStack {
        Button("提前 10") { model.adjust(model.offset - 10) }
          .disabled(model.offset <= -2000).accessibilityIdentifier("syncEarlier")
        Spacer()
        Button("恢复默认") { model.adjust(0) }
          .disabled(model.offset == 0).accessibilityIdentifier("syncReset")
        Spacer()
        Button("延后 10") { model.adjust(model.offset + 10) }
          .disabled(model.offset >= 2000).accessibilityIdentifier("syncLater")
      }.buttonStyle(.borderless).font(.subheadline)
    } footer: {
      Text("声音比画面快时选「延后」。本机为每部影片的每条音轨单独记忆，范围 ±2 秒。")
    }
  }
  var body: some View {
    NavigationStack {
      Form {
        if let info = model.info, !info.audio.isEmpty {
          Section("音轨") {
            Picker("声音", selection: Binding(get: { model.choice.audio }, set: { model.audio($0) }))
            {
              ForEach(info.audio) { t in Text(t.label).tag(t.index) }
            }.accessibilityIdentifier("soundChoice")
            if info.channelOutput == true {
              Picker(
                "声道输出", selection: Binding(get: { model.channel }, set: { model.setChannel($0) })
              ) {
                ForEach(ChannelOutput.allCases, id: \.self) { option in
                  Text(option.label).tag(option)
                }
              }.accessibilityIdentifier("channelChoice")
              Text("手动选声道或切换音轨会使用 NAS 兼容转码，最高 720p。仅左或仅右会让双耳播放同一侧。")
                .font(.footnote).foregroundStyle(.secondary)
            } else {
              Text("更新 NAS 服务后可选择声道输出。").font(.footnote).foregroundStyle(.secondary)
            }
          }
        }
        if model.info?.audio.isEmpty == false { syncControls }
        Section("字幕") {
          Picker("主字幕", selection: $model.choice.main) {
            Text("关闭").tag("")
            ForEach(model.captions) { Text($0.label).tag($0.id) }
          }.onChange(of: model.choice.main) { _, value in
            if model.choice.second == value { model.choice.second = "" }
          }
          Picker("副字幕", selection: $model.choice.second) {
            Text("关闭").tag("")
            ForEach(model.captions.filter { $0.id != model.choice.main }) {
              Text($0.label).tag($0.id)
            }
          }.accessibilityIdentifier("secondChoice")
          Stepper("字号 \(model.choice.font)", value: $model.choice.font, in: 12...60, step: 2)
          Stepper(
            String(format: "字幕延迟 %+.1f 秒", model.choice.delay), value: $model.choice.delay,
            in: -120...120, step: 0.1)
          Button("加载本地字幕") { choosing = true }
          Text("本地 SRT、VTT、ASS 文件仅用于本次播放。图片字幕暂不支持。").font(.footnote).foregroundStyle(.secondary)
        }
        if !model.warning.isEmpty { Text(model.warning).foregroundStyle(.orange) }
      }.formStyle(.grouped)
        .navigationTitle("音轨与字幕")
        .toolbar {
          ToolbarItem(placement: .confirmationAction) {
            Button("完成") { dismiss() }.accessibilityIdentifier("done")
          }
        }
    }
    #if os(macOS)
      .frame(width: 510, height: 620).contentShape(Rectangle())
    #endif
    .fileImporter(isPresented: $choosing, allowedContentTypes: [.data]) { result in
      if let url = try? result.get() { model.importFile(url) }
    }
  }
}
