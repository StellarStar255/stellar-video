import SwiftUI

extension Color {
  static let sea = Color(red: 0.36, green: 0.89, blue: 0.77)
  static let ink = Color(red: 0.046, green: 0.066, blue: 0.09)
  static let panel = Color(red: 0.09, green: 0.123, blue: 0.16)
}

@main struct StellarVideoApp: App {
  var body: some Scene {
    WindowGroup {
      Root().preferredColorScheme(.dark).tint(.sea)
        #if os(macOS)
          .frame(minWidth: 680, minHeight: 500)
        #endif
    }
    #if os(macOS)
      .defaultSize(width: 1080, height: 740)
      .commands { CommandGroup(replacing: .newItem) {} }
    #endif
  }
}

struct Mark: View {
  var body: some View {
    Image(systemName: "play.fill").font(.system(size: 29, weight: .bold))
      .foregroundStyle(Color.ink).padding(.leading, 3).frame(width: 62, height: 62)
      .background(
        LinearGradient(colors: [.sea, .cyan], startPoint: .topLeading, endPoint: .bottomTrailing),
        in: RoundedRectangle(cornerRadius: 19))
  }
}

struct Root: View {
  @State private var library: Library?
  @State private var error = ""
  @State private var restoring = true
  @State private var server = ""
  private var testing: Bool {
    #if DEBUG
      ProcessInfo.processInfo.arguments.contains("-FixtureLibrary")
    #else
      false
    #endif
  }
  @State private var code = ""
  @State private var remember = true
  @State private var busy = false
  @FocusState private var focus: Int?

  var body: some View {
    ZStack {
      Color.ink.ignoresSafeArea()
      if let library {
        Browser(library: library) { message in
          if !testing { Vault.clear() }
          self.library = nil
          error = message
        }
      } else if restoring {
        ProgressView()
      } else {
        RadialGradient(
          colors: [.sea.opacity(0.14), .clear], center: .topLeading, startRadius: 0, endRadius: 530
        ).ignoresSafeArea()
        ScrollView {
          VStack(alignment: .leading, spacing: 22) {
            Mark().padding(.bottom, 6)
            VStack(alignment: .leading, spacing: 6) {
              Text("Stellar Video").font(.system(size: 36, weight: .bold, design: .rounded))
              Text("连接私人视频库").foregroundStyle(.secondary).font(.title3)
            }
            Group {
              VStack(alignment: .leading, spacing: 8) {
                Text("服务器地址").font(.headline)
                TextField("http://nas.local:18770", text: $server)
                  #if os(iOS)
                    .textInputAutocapitalization(.never).keyboardType(.URL)
                  #endif
                  .autocorrectionDisabled().focused($focus, equals: 1)
                  .onSubmit { focus = 2 }.accessibilityIdentifier("address").field()
              }
              VStack(alignment: .leading, spacing: 8) {
                Text("播放器访问码").font(.headline)
                SecureField("输入访问码", text: $code).textContentType(.password)
                  .focused($focus, equals: 2).onSubmit { connect() }
                  .accessibilityIdentifier("code").field()
              }
              Toggle("记住登录", isOn: $remember).tint(Color.sea)
              if !error.isEmpty { Text(error).foregroundStyle(.orange).font(.callout) }
              Button(action: connect) {
                HStack {
                  if busy { ProgressView().controlSize(.small) }
                  Text(busy ? "连接中…" : "进入视频库").font(.headline)
                  if !busy { Image(systemName: "arrow.right") }
                }.frame(maxWidth: .infinity).frame(height: 50)
                  .background(Color.sea, in: RoundedRectangle(cornerRadius: 15)).foregroundStyle(
                    Color.ink)
              }.buttonStyle(.plain).accessibilityIdentifier("connect").disabled(
                busy || server.isEmpty || code.isEmpty)
            }.disabled(busy)
            Text("仅连接可信的私人网络或 HTTPS 服务。访问码由视频库管理员设置。").font(.footnote).foregroundStyle(.secondary)
          }.padding(28).frame(maxWidth: 460).frame(maxWidth: .infinity).padding(.top, 50)
        }
      }
    }.task {
      defer { restoring = false }
      if testing {
        remember = false
        return
      }
      server = UserDefaults.standard.string(forKey: "server") ?? ""
      if let saved = Vault.load() {
        do {
          _ = try await saved.list()
          library = saved
        } catch LibraryError.auth {
          Vault.clear()
          self.error = "登录已过期，请重新连接。"
        } catch let error as LibraryError {
          self.error = error.localizedDescription
        } catch { self.error = LibraryError.inaccessible.localizedDescription }
      }
    }
  }

  func connect() {
    guard !busy, !code.isEmpty else { return }
    busy = true
    focus = nil
    error = ""
    Task {
      defer {
        busy = false
        code = ""
      }
      do {
        let client = try await Library.login(address: server, code: code)
        _ = try await client.list()
        if !testing {
          if remember { try Vault.store(client) } else { Vault.clear() }
          UserDefaults.standard.set(client.base.absoluteString, forKey: "server")
        }
        server = client.base.absoluteString
        library = client
      } catch let e as LibraryError { self.error = e.localizedDescription } catch {
        self.error = LibraryError.inaccessible.localizedDescription
      }
    }
  }
}

extension View {
  func field() -> some View {
    textFieldStyle(.plain).padding(15).background(
      Color.panel, in: RoundedRectangle(cornerRadius: 14)
    )
    .overlay(RoundedRectangle(cornerRadius: 14).stroke(.white.opacity(0.12)))
  }
}

enum SectionMode: String, CaseIterable {
  case library = ""
  case recent = "recent"
  case favorites = "star"
  var title: String {
    switch self {
    case .library: "视频库"
    case .recent: "最近播放"
    case .favorites: "收藏"
    }
  }
  var icon: String {
    switch self {
    case .library: "rectangle.stack.fill"
    case .recent: "clock.fill"
    case .favorites: "star.fill"
    }
  }
}

struct Browser: View {
  let library: Library
  var logout: (String) -> Void
  @State private var mode = SectionMode.library
  @State private var folders = [Entry]()
  @State private var items = [Entry]()
  @State private var query = ""
  @State private var searching = false
  @State private var error = ""
  @State private var loading = false
  @State private var opening = false
  @State private var player: Entry?
  @State private var requestID = UUID()
  @State private var confirm = false
  @State private var updating = Set<String>()
  @Environment(\.scenePhase) private var phase
  var path: String { folders.last?.path ?? "" }
  var filtered: [Entry] {
    items.filter { query.isEmpty || $0.name.localizedCaseInsensitiveContains(query) }
  }

  var body: some View {
    ZStack {
      if let player {
        PlaybackScreen(library: library, entry: player) { warning in
          self.player = nil
          Task {
            await refresh()
            if !warning.isEmpty { self.error = warning }
          }
        }.id(player.id)
      } else {
        VStack(spacing: 0) {
          header
          if searching {
            TextField("筛选当前列表", text: $query).field().padding(.horizontal).padding(.bottom, 10)
          }
          if !error.isEmpty {
            HStack {
              Text(error).font(.callout)
              Button("重试") { Task { await refresh() } }
            }.padding().foregroundStyle(.orange)
          }
          ScrollView {
            if !loading && filtered.isEmpty && error.isEmpty {
              ContentUnavailableView(query.isEmpty ? "这里还没有视频" : "未找到匹配项", systemImage: mode.icon)
                .frame(minHeight: 280)
            }
            LazyVGrid(
              columns: [GridItem(.adaptive(minimum: 160, maximum: 310), spacing: 14)],
              alignment: .leading, spacing: 18
            ) {
              ForEach(filtered) { file in
                if file.folder == true {
                  Button {
                    folders.append(file)
                    query = ""
                  } label: {
                    HStack {
                      Image(systemName: "folder.fill").foregroundStyle(Color.sea)
                      Text(file.name).font(.headline).lineLimit(1)
                      Spacer()
                      Image(systemName: "chevron.right").font(.caption).foregroundStyle(.secondary)
                    }.padding(14).frame(maxWidth: .infinity).background(
                      Color.panel, in: RoundedRectangle(cornerRadius: 14))
                  }.buttonStyle(.plain)
                } else {
                  Card(
                    entry: file, library: library, open: { open(file) }, favorite: { toggle(file) })
                }
              }
            }.padding(.horizontal, 16).padding(.vertical, 12)
          }.refreshable { await refresh() }.id(path + mode.rawValue)
          Divider()
          HStack(spacing: 0) {
            ForEach(SectionMode.allCases, id: \.self) { tab in
              Button {
                mode = tab
                folders = []
                query = ""
                searching = false
              } label: {
                VStack(spacing: 4) {
                  Image(systemName: tab.icon).font(.title3)
                  Text(tab.title).font(.caption.weight(.medium))
                }
                .foregroundStyle(mode == tab ? Color.sea : Color.secondary)
                .frame(maxWidth: .infinity).padding(.vertical, 10).contentShape(Rectangle())
              }.buttonStyle(.plain)
            }
          }.background(Color.panel.ignoresSafeArea(edges: .bottom))
        }
        if loading || opening {
          ProgressView().padding(20).background(
            .thinMaterial, in: RoundedRectangle(cornerRadius: 14))
        }
      }
    }.task(id: mode.rawValue + "|" + path) {
      items = []
      await refresh()
    }.onChange(of: phase) { _, p in
      if p == .active && player == nil { Task { await refresh() } }
    }
  }
  var header: some View {
    HStack(spacing: 14) {
      if !folders.isEmpty {
        Button {
          folders.removeLast()
          query = ""
        } label: {
          Image(systemName: "chevron.left").frame(width: 30, height: 40)
        }.accessibilityLabel("上一级")
      } else {
        Image(systemName: "play.fill").font(.caption.bold()).foregroundStyle(Color.ink)
          .frame(width: 28, height: 28).background(Color.sea, in: RoundedRectangle(cornerRadius: 9))
      }
      Text(folders.last?.name ?? mode.title).font(.title2.bold()).lineLimit(1)
      Spacer()
      Button {
        searching.toggle()
        query = ""
      } label: {
        Image(systemName: searching ? "xmark" : "magnifyingglass").frame(width: 32, height: 40)
      }.accessibilityLabel("搜索")
      Menu {
        Text(library.base.absoluteString)
        Button("刷新") { Task { await refresh() } }
        Button("退出登录", role: .destructive) { confirm = true }
      } label: {
        Image(systemName: "ellipsis.circle").frame(width: 30, height: 40)
      }.menuStyle(.borderlessButton).fixedSize()
    }.font(.title3).buttonStyle(.plain).padding(.horizontal, 16).padding(.vertical, 8)
      .confirmationDialog("退出当前视频库？", isPresented: $confirm) {
        Button("退出登录", role: .destructive) { logout("") }
      }
  }

  @MainActor func refresh() async {
    let id = UUID()
    requestID = id
    loading = true
    self.error = ""
    defer { if requestID == id { loading = false } }
    do {
      let result = try await library.list(path, mode: mode.rawValue)
      guard requestID == id, !Task.isCancelled else { return }
      items =
        mode == .library
        ? result.sorted {
          if ($0.folder == true) != ($1.folder == true) { return $0.folder == true }
          return $0.name.localizedStandardCompare($1.name) == .orderedAscending
        } : result
    } catch LibraryError.auth { logout(LibraryError.auth.localizedDescription) } catch {
      if requestID == id && !Task.isCancelled { self.error = "无法读取视频库，请检查连接。" }
    }
  }

  func open(_ file: Entry) {
    guard !opening else { return }
    opening = true
    Task {
      defer { opening = false }
      do {
        guard
          let current = try await library.list(file.parent).first(where: { $0.path == file.path })
        else {
          self.error = "影片已移动，请刷新列表。"
          return
        }
        player = current
      } catch LibraryError.auth { logout(LibraryError.auth.localizedDescription) } catch {
        self.error = "无法打开影片，请检查网络。"
      }
    }
  }
  func toggle(_ file: Entry) {
    guard updating.insert(file.id).inserted else { return }
    Task {
      defer { updating.remove(file.id) }
      do {
        try await library.post("save", ["path": file.path, "star": !file.favorite])
        if let i = items.firstIndex(where: { $0.id == file.id }) {
          if mode == .favorites && file.favorite {
            items.remove(at: i)
          } else {
            items[i].star = file.favorite ? 0 : 1
          }
        }
      } catch { self.error = "未能保存收藏。" }
    }
  }
}

struct Card: View {
  let entry: Entry
  let library: Library
  let open: () -> Void
  let favorite: () -> Void
  @State private var cover: Image?
  var body: some View {
    VStack(alignment: .leading, spacing: 0) {
      Button(action: open) {
        Color.black.aspectRatio(16 / 9, contentMode: .fit)
          .overlay {
            if let cover {
              cover.resizable().scaledToFill()
            } else {
              Image(systemName: "film").foregroundStyle(.secondary)
            }
          }.clipped()
          .overlay(alignment: .bottomTrailing) {
            Text(
              (entry.duration ?? 0) > 0
                ? entry.duration!.clock : (entry.name as NSString).pathExtension.uppercased()
            )
            .font(.caption2.monospacedDigit()).padding(5).background(
              .black.opacity(0.68), in: RoundedRectangle(cornerRadius: 6)
            ).padding(7)
          }.overlay(alignment: .bottomLeading) {
            GeometryReader { g in Color.sea.frame(width: g.size.width * entry.progress, height: 3) }
              .frame(height: 3)
          }
      }.buttonStyle(.plain).accessibilityLabel("播放 " + entry.title)
      HStack(spacing: 3) {
        Button(action: open) {
          VStack(alignment: .leading, spacing: 4) {
            Text(entry.title).font(.subheadline.bold()).lineLimit(1)
            Text(
              (entry.pos ?? 0) > 0
                ? "续播 " + entry.pos!.clock
                : entry.size.map { ByteCountFormatter.string(fromByteCount: $0, countStyle: .file) }
                  ?? entry.parent
            )
            .font(.caption).foregroundStyle(.secondary).lineLimit(1)
          }.frame(maxWidth: .infinity, alignment: .leading).padding(.leading, 10).padding(
            .vertical, 10)
        }.buttonStyle(.plain)
        Button(action: favorite) {
          Image(systemName: entry.favorite ? "star.fill" : "star").foregroundStyle(
            entry.favorite ? Color.yellow : .secondary
          )
          .frame(width: 38, height: 44)
        }.buttonStyle(.plain).accessibilityLabel(entry.favorite ? "取消收藏" : "收藏影片")
      }
    }.background(Color.panel, in: RoundedRectangle(cornerRadius: 14)).clipShape(
      RoundedRectangle(cornerRadius: 14)
    )
    .task(id: entry) {
      cover = nil
      guard let data = try? await library.cover(entry), !Task.isCancelled else { return }
      #if os(iOS)
        if let image = UIImage(data: data) { cover = Image(uiImage: image) }
      #else
        if let image = NSImage(data: data) { cover = Image(nsImage: image) }
      #endif
    }
  }
}
