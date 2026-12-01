import ANXINGKit
import SwiftUI

struct HomeView: View {
    private enum Destination: Hashable { case map }

    let model: AppModel
    @State private var user: User?
    @State private var shelterPage: (eventID: UUID, items: [Shelter])?
    @State private var isLoading = false
    @State private var roadSegments = RoadSegmentCache()

    var body: some View {
        List {
            TranslationDraftNotice()
            OfflineHomeSections(model: model)
            if model.canUseOnlineFeatures, let client = model.client {
                HomeSections(user: user, event: event) { active in
                    if let active {
                        Section {
                            if let state = model.mapModel?.state, let route = state.route, route.status.isPollable {
                                NavigationLink(value: Destination.map) {
                                    VStack(alignment: .leading, spacing: 4) {
                                        Text("導航中：\(route.shelterName)").font(.headline)
                                        Text(routeStatus(route, state: state))
                                            .font(.subheadline)
                                            .foregroundStyle(.secondary)
                                    }
                                }
                            }
                            NavigationLink("開啟地圖", value: Destination.map)
                            if model.offline.isReady { myReportsLink(client: client, activeEvent: active) }
                            if user?.role == .known(.admin) {
                                NavigationLink("審核路況") {
                                    AdminRoadReportsView(
                                        client: client, eventID: active.eventID, segments: roadSegments
                                    )
                                }
                            }
                        }
                    } else if model.offline.isReady {
                        Section { myReportsLink(client: client, activeEvent: nil) }
                    }
                }
                if isLoading && event == nil {
                    ProgressView("正在查詢演練")
                }
            } else {
                Section("事件") {
                    LabeledContent("演練與路線", value: String(localized: "需要網路與登入"))
                }
            }
        }
        .navigationDestination(for: Destination.self) { _ in
            HomeMapDestination(model: model)
        }
        .task(id: model.canUseOnlineFeatures) { await load() }
        .refreshable {
            if model.isSignedIn, let client = model.client { await model.offline.refresh(using: client) }
            await load()
        }
    }

    private var event: HomeEvent? {
        if let active = model.mapModel?.event {
            let shelters = shelterPage?.eventID == active.eventID ? shelterPage?.items : nil
            return .active(active, shelters: shelters)
        }
        return model.noActiveEvent ? .inactive : nil
    }

    private func routeStatus(_ route: Route, state: RouteTracker.State) -> LocalizedStringKey {
        if route.status == .known(.rerouteRequired) { return "需要改道" }
        return state.completedRerouteReason != nil ? "已改道" : "路線有效"
    }

    private func myReportsLink(client: APIClient, activeEvent: Event?) -> some View {
        NavigationLink("我的回報") {
            MyRoadReportsView(
                client: client, offline: model.offline, segments: roadSegments, activeEvent: activeEvent
            )
        }
    }

    private func load() async {
        guard model.canUseOnlineFeatures, let client = model.client, !isLoading else { return }
        let account = model.offline.identity
        func isCurrent() -> Bool {
            model.offline.identity == account && !Task.isCancelled && model.canUseOnlineFeatures
        }

        isLoading = true
        defer { isLoading = false }
        do {
            let currentUser = try await client.currentUser()
            guard isCurrent() else { return }
            user = currentUser
            let previous = model.mapModel
            let active: Event?
            do {
                active = try await client.activeEvent()
            } catch let error as APIError where error.code == "NO_ACTIVE_EVENT" {
                active = nil
            }
            guard isCurrent(), model.mapModel === previous else { return }
            await model.setNavigationEvent(active, from: client)
            guard isCurrent(), model.mapModel?.event.eventID == active?.eventID else { return }
            guard let active else {
                shelterPage = nil
                return
            }
            let page = try await client.shelters(eventID: active.eventID)
            guard isCurrent(), model.mapModel?.event.eventID == active.eventID else { return }
            shelterPage = (active.eventID, page.items)
            model.report(nil, from: client)
        } catch {
            if isCurrent() { model.report(error, from: client) }
        }
    }
}

private struct HomeMapDestination: View {
    @Environment(\.dismiss) private var dismiss
    let model: AppModel

    var body: some View {
        Group {
            if model.canUseOnlineFeatures, let client = model.client, let navigation = model.mapModel {
                EvacuationMapView(model: navigation, client: client, offline: model.offline)
                    .id(ObjectIdentifier(navigation))
            } else {
                Text("需要網路與登入").padding()
            }
        }
        .onChange(of: model.noActiveEvent, initial: true) { _, inactive in
            if inactive { dismiss() }
        }
    }
}

private enum HomeEvent {
    case inactive
    case active(Event, shelters: [Shelter]?)

    var activeEvent: Event? {
        if case let .active(event, _) = self { return event }
        return nil
    }
}

private struct HomeSections<Actions: View>: View {
    @Environment(\.locale) private var locale
    let user: User?
    let event: HomeEvent?
    @ViewBuilder let actions: (Event?) -> Actions

    private var taipeiDate: Date.FormatStyle {
        Date.FormatStyle(
            date: .abbreviated, time: .shortened,
            locale: locale, timeZone: TimeZone(identifier: "Asia/Taipei")!
        )
    }

    var body: some View {
        if let user {
            Section("帳號") {
                LabeledContent("角色", value: roleLabel(user.role))
            }
        }
        switch event {
        case .inactive:
            Section("事件") {
                Text("目前沒有進行中的演練")
            }
        case let .active(event, _):
            Section("事件") {
                Text(event.title).font(.headline)
                LabeledContent("模式", value: modeLabel(event.mode))
                LabeledContent(
                    "開始（臺北時間）", value: event.startsAt.formatted(taipeiDate)
                )
                LabeledContent(
                    "結束（臺北時間）",
                    value: event.endsAt?.formatted(taipeiDate) ?? String(localized: "未指定")
                )
                Text(event.notice)
            }
        case nil:
            EmptyView()
        }
        actions(event?.activeEvent)
        if case let .active(_, shelters)? = event, let shelters {
            Section("場所") {
                if shelters.isEmpty { Text("目前沒有場所") }
                ForEach(shelters, id: \.shelterID) { ShelterRow(shelter: $0) }
            }
        }
    }

    private func roleLabel(_ role: OpenAPIValue<User.Role>) -> String {
        switch role {
        case .known(.member): String(localized: "一般使用者")
        case .known(.admin): String(localized: "管理員")
        case .unknown: String(localized: "未知角色")
        }
    }

    private func modeLabel(_ mode: OpenAPIValue<Event.Mode>) -> String {
        switch mode {
        case .known(.drill): String(localized: "演練")
        case .known(.real): String(localized: "真實事件")
        case .unknown: String(localized: "未知模式")
        }
    }
}

private struct ShelterRow: View {
    let shelter: Shelter

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(shelter.name).font(.headline).foregroundStyle(.primary)
            Text("\(shelter.district.rawValue) · \(shelter.kindLabel)")
            Text(shelter.navigationLabel)
            Text(shelter.entranceLabel)
        }
        .foregroundStyle(.secondary)
        .font(.subheadline)
        .padding(.vertical, 4)
    }
}

#if DEBUG
#Preview("演練首頁") {
    NavigationStack {
        List {
            if let user = previewFixture(User.self, "user"),
               let event = previewFixture(Event.self, "event"),
               let shelters = previewFixture(ShelterPage.self, "shelter-page") {
                HomeSections(user: user, event: .active(event, shelters: shelters.items)) { _ in
                    EmptyView()
                }
            } else {
                Text("無法讀取 OpenAPI 預覽範例")
            }
        }
        .navigationTitle("安行")
    }
}

func previewFixture<T: Decodable>(_ type: T.Type, _ name: String) -> T? {
    guard let url = Bundle.main.url(forResource: name, withExtension: "json", subdirectory: "Fixtures"),
          let data = try? Data(contentsOf: url)
    else { return nil }
    return try? ANXINGJSON.decoder().decode(type, from: data)
}
#endif
