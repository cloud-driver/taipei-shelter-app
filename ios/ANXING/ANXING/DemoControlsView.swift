import ANXINGKit
import MapKit
import SwiftUI

struct DemoControlsView: View {
    private enum Action: Equatable {
        case earthquake, realEvent, crowd(DemoCrowdInput), closure(DemoClosureInput)
        case clearClosures, resetActors

        var title: LocalizedStringKey {
            switch self {
            case .earthquake: "注入展示地震"
            case .realEvent: "開始真實事件（展示）"
            case .crowd: "送出展示擁擠評分"
            case .closure: "封閉路段"
            case .clearClosures: "解除展示封閉"
            case .resetActors: "展示帳號離場"
            }
        }
    }

    let client: APIClient
    let onEventStarted: (Event) async -> Void
    @State private var status: DemoStatus
    @State private var shelters: [Shelter] = []
    @State private var shelterID = ""
    @State private var count = 3
    @State private var level = 5
    @State private var closure: DemoClosureInput?
    @State private var mapPresented = false
    @State private var confirmationPresented = false
    @State private var action: Action?
    @State private var retry: (action: Action, key: UUID)?
    @State private var saving = false
    @State private var result: LocalizedStringKey?
    @State private var affectedRoads: [String] = []
    @State private var failure: DisplayError?

    init(client: APIClient, status: DemoStatus, onEventStarted: @escaping (Event) async -> Void) {
        self.client = client
        self.onEventStarted = onEventStarted
        _status = State(initialValue: status)
    }

    var body: some View {
        Form {
            ThemeBanner(tone: .notice, systemImage: "exclamationmark.triangle") {
                Text("只供展示演練，資料為模擬")
            }
            statusSection
            Section {
                Button(Action.earthquake.title) { confirm(.earthquake) }
                Button(Action.realEvent.title) { confirm(.realEvent) }
                    .disabled(status.realEventBlocker != nil)
            } footer: {
                if let blocker = status.realEventBlocker {
                    Text(realEventBlockerMessage(blocker))
                        .foregroundStyle(.secondary)
                }
            }
            if status.activeEvent != nil {
                crowdSection
                roadSection
                Section {
                    Button(Action.resetActors.title) { confirm(.resetActors) }
                } footer: {
                    Text("展示帳號離場後，既有評分在統計時間窗結束時失效。")
                }
            }
            if saving { ProgressView() }
            if let result {
                Section {
                    Text(result)
                    if !affectedRoads.isEmpty {
                        Text(affectedRoads.joined(separator: "、")).foregroundStyle(.secondary)
                    }
                }
            }
            if let failure { ErrorMessageView(failure: failure) }
        }
        .navigationTitle("展示控制")
        .navigationBarTitleDisplayMode(.inline)
        .disabled(saving)
        .refreshable { await reload() }
        .task { await reloadStatus() }
        .task(id: status.activeEvent?.eventID) { await loadShelters() }
        .sheet(isPresented: $mapPresented) {
            DemoClosureMap { closure = $0 }
        }
        .confirmationDialog("確認展示操作", isPresented: $confirmationPresented, titleVisibility: .visible, presenting: action) { action in
            Button(action.title) { Task { await perform(action) } }
            Button("取消", role: .cancel) {}
        } message: { _ in
            Text("只供展示演練，資料為模擬")
        }
    }

    private func realEventBlockerMessage(_ blocker: DemoRealEventBlocker) -> LocalizedStringKey {
        switch blocker {
        case .activeEvent: "目前已有進行中的事件。請先到首頁「事件管理」結束事件，再回來開始。"
        case .cwaFirstSyncPending: "氣象署首次同步尚未完成，完成後才能開始。下拉可重新整理。"
        case .noDemoEarthquake: "請先注入展示地震。"
        }
    }

    private var statusSection: some View {
        Section("展示狀態") {
            LabeledContent("氣象署首次同步") {
                if status.cwaFirstSyncComplete { Text("已完成") } else { Text("等待首次同步") }
            }
            LabeledContent("最近的展示地震") {
                if let quake = status.latestDemoEarthquake {
                    Text(quake.originTime, format: .dateTime)
                } else {
                    Text("尚未注入")
                }
            }
            LabeledContent("目前事件") {
                switch status.activeEvent?.mode {
                case .known(.real): Text("真實事件")
                case .known(.drill): Text("演練")
                case .unknown: Text("未確認")
                case nil: Text("無進行中事件")
                }
            }
            ForEach(status.actors) { actor in
                LabeledContent {
                    if let id = actor.checkedInShelterID {
                        Text(shelters.first { $0.shelterID == id }?.name ?? id)
                    } else {
                        Text("未報到")
                    }
                } label: { Text(verbatim: actor.label) }
            }
        }
    }

    private var crowdSection: some View {
        Section("擁擠評分") {
            if !shelters.isEmpty {
                Picker("場所", selection: $shelterID) {
                    ForEach(shelters, id: \.shelterID) { shelter in
                        Text(shelter.name).tag(shelter.shelterID)
                    }
                }
                Stepper("展示帳號數：\(count)", value: $count, in: 1...3)
                Stepper("擁擠等級：\(level)", value: $level, in: 1...5)
            }
            Button("送出展示擁擠評分") {
                confirm(.crowd(.init(shelterID: shelterID, level: level, count: count)))
            }
            .disabled(shelterID.isEmpty)
        }
    }

    private var roadSection: some View {
        Section("封閉路段") {
            Button("在地圖選擇封閉範圍") { mapPresented = true }
            if let closure {
                Text("已選擇封閉半徑 \(Int(closure.radiusMeters)) 公尺")
                    .foregroundStyle(.secondary)
                Button(Action.closure(closure).title, role: .destructive) { confirm(.closure(closure)) }
            }
            Button(Action.clearClosures.title) { confirm(.clearClosures) }
        }
    }

    private func confirm(_ action: Action) {
        self.action = action
        confirmationPresented = true
    }

    private func perform(_ action: Action) async {
        guard !saving else { return }
        saving = true
        defer { saving = false }
        failure = nil
        result = nil
        affectedRoads = []
        let key = retry?.action == action ? (retry?.key ?? UUID()) : UUID()
        retry = (action, key)
        do {
            switch action {
            case .earthquake:
                _ = try await client.injectDemoEarthquake(idempotencyKey: key)
                result = "已注入展示地震"
            case .realEvent:
                let event = try await client.startDemoRealEvent(idempotencyKey: key)
                result = "已開始真實事件（展示）"
                await onEventStarted(event)
            case .crowd(let input):
                let occupancy = try await client.submitDemoCrowd(input, idempotencyKey: key)
                result = occupancy.crowdStatus == .known(.paused) ? "場所已暫停推薦" : "已送出展示擁擠評分"
            case .closure(let input):
                let roads = try await client.closeDemoRoads(input, idempotencyKey: key)
                affectedRoads = Array(Set(roads.edges.map(\.name))).sorted()
                result = "展示封閉路段：\(roads.count)"
            case .clearClosures:
                let roads = try await client.clearDemoRoadClosures(idempotencyKey: key)
                result = "已解除展示封閉路段：\(roads.count)"
            case .resetActors:
                let actors = try await client.resetDemoActors(idempotencyKey: key)
                result = "已離場的展示帳號：\(actors.count)"
            }
            retry = nil
            await reloadStatus()
        } catch is CancellationError {
            return
        } catch {
            if !Task.isCancelled { failure = DisplayError(error, useServerMessage: true) }
        }
    }

    private func reload() async {
        failure = nil
        await reloadStatus()
        await loadShelters()
    }

    private func reloadStatus() async {
        do {
            let updated = try await client.demoStatus()
            guard !Task.isCancelled else { return }
            if updated.activeEvent?.eventID != status.activeEvent?.eventID {
                shelters = []
                shelterID = ""
                closure = nil
            }
            status = updated
        } catch {
            if !Task.isCancelled { failure = DisplayError(error, useServerMessage: true) }
        }
    }

    private func loadShelters() async {
        guard let eventID = status.activeEvent?.eventID else { return }
        do {
            let catalog = try await client.allShelters(eventID: eventID)
            guard !Task.isCancelled, status.activeEvent?.eventID == eventID else { return }
            shelters = catalog.items
            if !shelters.contains(where: { $0.shelterID == shelterID }) {
                shelterID = shelters.first { $0.shelterID == "SA104-0026" }?.shelterID
                    ?? shelters.first { $0.navigationEnabled }?.shelterID
                    ?? shelters.first?.shelterID ?? ""
            }
        } catch {
            if !Task.isCancelled, status.activeEvent?.eventID == eventID {
                failure = DisplayError(error, useServerMessage: true)
            }
        }
    }
}

private struct DemoClosureMap: View {
    @Environment(\.dismiss) private var dismiss
    let onSelect: (DemoClosureInput) -> Void
    @State private var point: CLLocationCoordinate2D?
    @State private var radius = 35.0
    // 三創至華山公園途中，取自拍攝腳本所列起點。
    @State private var camera: MapCameraPosition = .region(MKCoordinateRegion(
        center: CLLocationCoordinate2D(latitude: 25.04615, longitude: 121.53067),
        latitudinalMeters: 850, longitudinalMeters: 850
    ))

    var body: some View {
        NavigationStack {
            MapReader { reader in
                Map(position: $camera) {
                    if let point {
                        MapCircle(center: point, radius: radius)
                            .foregroundStyle(.red.opacity(0.3))
                        Marker("封閉範圍中心", coordinate: point).tint(.red)
                    }
                }
                .simultaneousGesture(
                    LongPressGesture().sequenced(before: DragGesture(minimumDistance: 0))
                        .onEnded { value in
                            guard case .second(true, let touch?) = value,
                                  let coordinate = reader.convert(touch.startLocation, from: .local)
                            else { return }
                            point = coordinate
                        }
                )
                .safeAreaInset(edge: .bottom) {
                    VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
                        Text("長按地圖以選擇封閉範圍")
                        Stepper("封閉半徑：\(Int(radius)) 公尺", value: $radius, in: 10...80, step: 5)
                        Button("使用這個封閉範圍") {
                            guard let point else { return }
                            onSelect(.init(point: Coordinates(lat: point.latitude, lon: point.longitude), radiusMeters: radius))
                            dismiss()
                        }
                        .buttonStyle(.borderedProminent)
                        .disabled(point == nil)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(Theme.Spacing.md)
                    .background(.regularMaterial)
                }
            }
            .navigationTitle("選擇封閉範圍")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("取消") { dismiss() } }
            }
        }
    }
}
