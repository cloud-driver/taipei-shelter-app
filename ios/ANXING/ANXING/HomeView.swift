import ANXINGKit
import SwiftUI

struct HomeView: View {
    fileprivate enum Destination: Hashable { case map }

    let model: AppModel
    @State private var user: User?
    @State private var isLoading = false
    @State private var roadSegments = RoadSegmentCache()
    @State private var rating: CheckIn?
    @State private var demo: (account: UUID, status: DemoStatus)?
    var body: some View {
        homeList
            .navigationDestination(for: Destination.self) { _ in
                HomeMapDestination(model: model, isAdmin: user?.role == .known(.admin) || model.isAdmin)
            }
            .sheet(item: $rating, content: ratingSheet)
            .safeAreaInset(edge: .top, spacing: 0) {
                if model.canUseOnlineFeatures, event?.activeEvent?.mode == .known(.real) {
                    Label("依使用者回報，未經官方查證", systemImage: "info.circle")
                        .font(.footnote.weight(.semibold))
                        .frame(maxWidth: .infinity)
                        .padding(Theme.Spacing.sm)
                        .background(.regularMaterial)
                }
            }
            .toolbar {
                if model.canUseOnlineFeatures, let client = model.client {
                    ToolbarItem(placement: .topBarTrailing) {
                        NavigationLink {
                            NotificationInboxView(client: client, inbox: model.notifications)
                        } label: {
                            Image(systemName: "bell")
                                .frame(minWidth: Theme.minTouchTarget, minHeight: Theme.minTouchTarget)
                                .overlay(alignment: .topTrailing) {
                                    let count = model.notifications.unread.count
                                    if count > 0 {
                                        Text(min(count, 99), format: .number)
                                            .font(.caption2.bold())
                                            .foregroundStyle(.white)
                                            .padding(3)
                                            .background(Theme.accent, in: Capsule())
                                            .accessibilityHidden(true)
                                    }
                                }
                        }
                        .accessibilityLabel(Text("通知"))
                        .accessibilityValue(Text("\(model.notifications.unread.count) 則未讀"))
                    }
                }
            }
            .task(id: model.canUseOnlineFeatures) { await load() }
            .refreshable { await refreshHome() }
    }

    private var homeList: some View {
        List {
            if model.canUseOnlineFeatures, let client = model.client {
                if event?.activeEvent?.mode == .known(.real) { RealEventGuidanceSection(model: model.offline) }
                TranslationDraftNotice()
                onlineContent(client: client)
            } else {
                TranslationDraftNotice()
                OfflineHomeSections(model: model)
                HomeOfflineEventSection()
            }
        }
        .listStyle(.insetGrouped)
    }

    @ViewBuilder
    private func onlineContent(client: APIClient) -> some View {
        HomeEventStatusSection(event: event, isLoading: isLoading)
        eventActions(active: event?.activeEvent, client: client)
        if let navigation = model.mapModel, let presence = navigation.presence {
            presenceRows(navigation, presence: presence)
        }
        Section {
            NavigationLink {
                EarthquakeListView(client: client)
            } label: { Label("地震報告", systemImage: "waveform.path") }
            NavigationLink {
                NotificationSettingsView(client: client)
            } label: { Label("通知設定", systemImage: "bell.badge") }
            if let event = event?.activeEvent {
                NavigationLink {
                    EventAnnouncementListView(client: client, eventID: event.eventID)
                } label: { Label("事件公告", systemImage: "megaphone") }
            }
        }
        if user?.role == .known(.admin) {
            Section {
                NavigationLink {
                    EventAdminView(client: client, current: event?.activeEvent) { updated in
                        await model.setNavigationEvent(updated, from: client)
                        await load()
                    }
                } label: { Label("事件管理", systemImage: "calendar.badge.clock") }
                NavigationLink {
                    UserAdminView(client: client)
                } label: { Label("帳號管理", systemImage: "person.2") }
            }
            if let demo, demo.account == model.offline.identity, demo.status.enabled {
                Section {
                    NavigationLink {
                        DemoControlsView(client: client, status: demo.status) { event in
                            await model.setNavigationEvent(event, from: client)
                        }
                    } label: { Label("展示控制", systemImage: "switch.2") }
                }
            }
        }
        OfflineHomeSections(model: model)
        if let shelters = model.mapModel?.shelters {
            HomeShelterSection(shelters: displayedShelters(shelters))
        }
        if let user {
            HomeAccountSection(user: user)
        }
    }

    @ViewBuilder
    private func eventActions(active: Event?, client: APIClient) -> some View {
        if let active {
            Section {
                navigationRow
                NavigationLink(value: Destination.map) {
                    HomePrimaryMapRow()
                }
                if model.offline.isReady { myReportsLink(client: client, activeEvent: active) }
                if user?.role == .known(.admin) {
                    NavigationLink {
                        AdminRoadReportsView(
                            client: client, eventID: active.eventID, segments: roadSegments
                        )
                    } label: {
                        Label("審核路況", systemImage: "checklist")
                    }
                }
            } header: {
                ThemeSectionHeader(title: active.mode == .known(.real) ? "分流與路線" : "演練與路線", systemImage: "map", tone: .accent)
            }
        } else if model.offline.isReady {
            Section {
                myReportsLink(client: client, activeEvent: nil)
            }
        }
    }

    @ViewBuilder
    private var navigationRow: some View {
        if let state = model.mapModel?.state, let route = state.route, route.status.isPollable {
            NavigationLink(value: Destination.map) {
                HomeActiveNavigationRow(
                    shelterName: route.shelterName,
                    status: routeStatusText(route, state: state),
                    statusTone: routeStatusTone(route),
                    statusSymbol: routeStatusSymbol(route)
                )
            }
        }
    }

    @ViewBuilder
    private func ratingSheet(_ checkIn: CheckIn) -> some View {
        if let presence = model.mapModel?.presence {
            CrowdRatingView(model: presence, checkIn: checkIn)
        }
    }

    private func refreshHome() async {
        if model.isSignedIn, let client = model.client { await model.offline.refresh(using: client) }
        await load()
    }

    private var event: HomeEvent? {
        if let navigation = model.mapModel {
            return .active(navigation.event)
        }
        return model.noActiveEvent ? .inactive : nil
    }

    private func displayedShelters(_ shelters: [Shelter]) -> [Shelter] {
        guard event?.activeEvent?.mode == .known(.real) else { return shelters }
        return shelters.filter { $0.kind == .known(.refuge) } + shelters.filter { $0.kind != .known(.refuge) }
    }

    @ViewBuilder
    private func presenceRows(_ navigation: EvacuationMapModel, presence: PresenceModel) -> some View {
        if presence.current != nil || presence.recentDeparture?.canRate() == true
            || presence.failure != nil {
            Section {
                PresenceCard(model: presence) { rating = $0 }
                    .listRowInsets(EdgeInsets(
                        top: Theme.Spacing.sm, leading: Theme.Spacing.md,
                        bottom: Theme.Spacing.sm, trailing: Theme.Spacing.md
                    ))
                    .listRowBackground(Color.clear)
                    .modifier(PresenceSampling(
                        location: navigation.location, presence: presence,
                        target: departureTarget(presence.current, shelters: navigation.shelters),
                        policy: navigation.event.policy
                    ) { target, fixes in
                        if let current = presence.current, current.id == target.id {
                            Task { await presence.depart(current, fixes: fixes) }
                        }
                    })
                if let failure = presence.failure {
                    ErrorMessageView(failure: failure)
                        .listRowInsets(EdgeInsets(
                            top: Theme.Spacing.xs, leading: Theme.Spacing.md,
                            bottom: Theme.Spacing.sm, trailing: Theme.Spacing.md
                        ))
                        .listRowBackground(Color.clear)
                }
            }
        }
    }

    private func departureTarget(_ current: CheckIn?, shelters: [Shelter]?) -> PresenceSampling.Target? {
        guard rating == nil, let current,
              let center = shelters?.first(where: { $0.shelterID == current.shelterID })?.location
        else { return nil }
        return .init(id: current.id, center: center, isDeparture: true)
    }

    private func routeStatusText(_ route: Route, state: RouteTracker.State) -> String {
        if route.status == .known(.rerouteRequired) { return String(localized: "需要改道") }
        return state.completedRerouteReason != nil
            ? String(localized: "已改道") : String(localized: "路線有效")
    }

    private func routeStatusTone(_ route: Route) -> Theme.Tone {
        route.status == .known(.rerouteRequired) ? .notice : .accent
    }

    private func routeStatusSymbol(_ route: Route) -> String {
        route.status == .known(.rerouteRequired)
            ? "exclamationmark.triangle" : "arrow.triangle.turn.up.right.diamond"
    }

    private func myReportsLink(client: APIClient, activeEvent: Event?) -> some View {
        NavigationLink {
            MyRoadReportsView(
                client: client, offline: model.offline, segments: roadSegments, activeEvent: activeEvent
            )
        } label: {
            Label("我的回報", systemImage: "exclamationmark.bubble")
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
            if currentUser.role == .known(.admin) {
                let status = try? await client.demoStatus()
                guard isCurrent() else { return }
                demo = status.map { (account, $0) }
            } else {
                demo = nil
            }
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
            guard let active, let navigation = model.mapModel else { return }
            await navigation.presence?.reload()
            let page = try await client.allShelters(eventID: active.eventID)
            guard isCurrent(), model.mapModel === navigation else { return }
            navigation.updateCatalog(page)
            model.report(nil, from: client)
        } catch {
            if isCurrent() { model.report(error, from: client) }
        }
    }
}

private struct HomePrimaryMapRow: View {
    var body: some View {
        HStack(spacing: Theme.Spacing.md) {
            Image(systemName: "map.fill")
                .font(.headline)
                .foregroundStyle(.white)
                .frame(minWidth: 36, minHeight: 36)
                .background(Theme.accent, in: RoundedRectangle(cornerRadius: Theme.Radius.sm, style: .continuous))
                .accessibilityHidden(true)
            Text("開啟地圖")
                .font(.headline)
                .foregroundStyle(.primary)
        }
        .padding(.vertical, Theme.Spacing.xs)
        .frame(minHeight: Theme.minTouchTarget, alignment: .leading)
    }
}

private struct HomeActiveNavigationRow: View {
    let shelterName: String
    let status: String
    let statusTone: Theme.Tone
    let statusSymbol: String

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            Text("導航中：\(shelterName)")
                .font(.headline)
                .foregroundStyle(.primary)
            ThemeStatusChip(text: status, systemImage: statusSymbol, tone: statusTone)
        }
        .padding(.vertical, Theme.Spacing.xs)
        .frame(minHeight: Theme.minTouchTarget, alignment: .leading)
    }
}

private struct HomeOfflineEventSection: View {
    var body: some View {
        Section {
            LabeledContent("演練與路線", value: String(localized: "需要網路與登入"))
        } header: {
            ThemeSectionHeader(title: "事件", systemImage: "calendar.badge.clock", tone: .unknown)
        }
    }
}

private struct HomeMapDestination: View {
    @Environment(\.dismiss) private var dismiss
    let model: AppModel
    let isAdmin: Bool

    var body: some View {
        Group {
            if model.canUseOnlineFeatures, let client = model.client, let navigation = model.mapModel {
                EvacuationMapView(model: navigation, client: client, offline: model.offline, isAdmin: isAdmin)
                    .id(ObjectIdentifier(navigation))
            } else if model.showsOfflineHome, let route = model.offline.latestRoute {
                RouteReferenceView(route: route, offline: true)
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
    case active(Event)

    var activeEvent: Event? {
        if case let .active(event) = self { return event }
        return nil
    }
}

private struct HomeEventStatusSection: View {
    @Environment(\.locale) private var locale
    let event: HomeEvent?
    let isLoading: Bool

    private var taipeiDate: Date.FormatStyle {
        Date.FormatStyle(
            date: .abbreviated, time: .shortened,
            locale: locale, timeZone: TimeZone(identifier: "Asia/Taipei")!
        )
    }

    var body: some View {
        switch event {
        case .inactive:
            Section {
                HStack(spacing: Theme.Spacing.sm) {
                    Image(systemName: "calendar")
                        .foregroundStyle(Theme.unknown)
                        .accessibilityHidden(true)
                    Text("目前沒有進行中的事件")
                        .foregroundStyle(.secondary)
                }
                .padding(.vertical, Theme.Spacing.xs)
            } header: {
                ThemeSectionHeader(title: "事件", systemImage: "bell.badge", tone: .unknown)
            }
        case let .active(activeEvent):
            Section {
                VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
                    ViewThatFits(in: .horizontal) {
                        HStack(alignment: .top, spacing: Theme.Spacing.sm) {
                            Text(activeEvent.title)
                                .font(.title3.bold())
                                .fixedSize(horizontal: false, vertical: true)
                            Spacer(minLength: Theme.Spacing.sm)
                            modeChip(activeEvent.mode)
                        }
                        VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
                            Text(activeEvent.title)
                                .font(.title3.bold())
                                .fixedSize(horizontal: false, vertical: true)
                            modeChip(activeEvent.mode)
                        }
                    }
                    if activeEvent.mode != .known(.real) {
                        ThemeBanner(tone: .notice, systemImage: "info.circle") {
                            Text(activeEvent.notice)
                                .font(.footnote)
                                .foregroundStyle(.primary)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                }
                .padding(.vertical, Theme.Spacing.xs)
                LabeledContent("模式", value: modeLabel(activeEvent.mode))
                LabeledContent(
                    "開始（臺北時間）", value: activeEvent.startsAt.formatted(taipeiDate)
                )
                LabeledContent(
                    "結束（臺北時間）",
                    value: activeEvent.endsAt?.formatted(taipeiDate) ?? String(localized: "未指定")
                )
            } header: {
                ThemeSectionHeader(
                    title: "事件",
                    systemImage: "bell.badge.fill",
                    tone: activeEvent.mode == .known(.real) ? .danger : .notice
                )
            }
        case nil:
            if isLoading {
                Section {
                    ProgressView("正在查詢演練")
                } header: {
                    ThemeSectionHeader(title: "事件", systemImage: "bell.badge", tone: .accent)
                }
            }
        }
    }

    private func modeChip(_ mode: OpenAPIValue<Event.Mode>) -> some View {
        let tone: Theme.Tone = switch mode {
        case .known(.drill): .notice
        case .known(.real): .danger
        case .unknown: .unknown
        }
        let symbol: String = switch mode {
        case .known(.drill): "flag"
        case .known(.real): "exclamationmark.triangle.fill"
        case .unknown: "questionmark.circle"
        }
        return ThemeStatusChip(text: modeLabel(mode), systemImage: symbol, tone: tone)
    }

    private func modeLabel(_ mode: OpenAPIValue<Event.Mode>) -> String {
        switch mode {
        case .known(.drill): String(localized: "演練")
        case .known(.real): String(localized: "真實事件")
        case .unknown: String(localized: "未知模式")
        }
    }
}

private struct HomeAccountSection: View {
    let user: User

    var body: some View {
        Section {
            LabeledContent("角色", value: roleLabel(user.role))
        } header: {
            ThemeSectionHeader(title: "帳號", systemImage: "person.crop.circle", tone: .unknown)
        }
    }

    private func roleLabel(_ role: OpenAPIValue<User.Role>) -> String {
        switch role {
        case .known(.member): String(localized: "一般使用者")
        case .known(.admin): String(localized: "管理員")
        case .unknown: String(localized: "未知角色")
        }
    }
}

private struct HomeShelterSection: View {
    let shelters: [Shelter]

    var body: some View {
        Section {
            if shelters.isEmpty {
                Text("目前沒有場所")
                    .foregroundStyle(.secondary)
            }
            ForEach(shelters, id: \.shelterID) { shelter in
                ShelterRow(shelter: shelter)
            }
        } header: {
            ThemeSectionHeader(title: "場所", systemImage: "mappin.and.ellipse", tone: .shelter)
        }
    }
}

private struct ShelterRow: View {
    let shelter: Shelter

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            Text(shelter.name)
                .font(.headline)
                .foregroundStyle(.primary)
            Text(shelter.district.rawValue)
                .font(.subheadline)
                .foregroundStyle(.secondary)
            ViewThatFits(in: .horizontal) {
                HStack(spacing: Theme.Spacing.sm) {
                    ThemeStatusChip(
                        text: shelter.kindLabel,
                        systemImage: shelter.kindSymbol,
                        tone: shelter.kindTone
                    )
                    ThemeStatusChip(
                        text: shelter.navigationLabel,
                        systemImage: shelter.navigationSymbol,
                        tone: shelter.navigationTone
                    )
                }
                VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
                    ThemeStatusChip(
                        text: shelter.kindLabel,
                        systemImage: shelter.kindSymbol,
                        tone: shelter.kindTone
                    )
                    ThemeStatusChip(
                        text: shelter.navigationLabel,
                        systemImage: shelter.navigationSymbol,
                        tone: shelter.navigationTone
                    )
                }
            }
            Label {
                Text(shelter.entranceLabel)
            } icon: {
                Image(systemName: "door.left.hand.open")
                    .foregroundStyle(shelter.entranceTone.foreground)
                    .accessibilityHidden(true)
            }
            .font(.footnote)
            .foregroundStyle(.secondary)
            LabeledContent("擁擠狀態") {
                ThemeStatusChip(
                    text: shelter.crowdLabel,
                    systemImage: shelter.crowdSymbol,
                    tone: shelter.crowdTone
                )
            }
            .font(.subheadline)
        }
        .padding(.vertical, Theme.Spacing.xs)
    }
}

#if DEBUG
#Preview("演練首頁") {
    NavigationStack {
        List {
            if let user = previewFixture(User.self, "user"),
               let event = previewFixture(Event.self, "event"),
               let shelters = previewFixture(ShelterPage.self, "shelter-page") {
                HomeEventStatusSection(event: .active(event), isLoading: false)
                HomeShelterSection(shelters: shelters.items)
                HomeAccountSection(user: user)
            } else {
                Text("無法讀取 OpenAPI 預覽範例")
            }
        }
        .listStyle(.insetGrouped)
        .navigationTitle("安行")
    }
    .tint(Theme.accent)
}

func previewFixture<T: Decodable>(_ type: T.Type, _ name: String) -> T? {
    guard let url = Bundle.main.url(forResource: name, withExtension: "json", subdirectory: "Fixtures"),
          let data = try? Data(contentsOf: url)
    else { return nil }
    return try? ANXINGJSON.decoder().decode(type, from: data)
}
#endif

private struct RealEventGuidanceSection: View {
    let model: OfflineModel

    var body: some View {
        Section {
            NavigationLink {
                OfflineGuidanceView(model: model)
            } label: { Label("官方避難指引", systemImage: "list.bullet.clipboard") }
            Link(destination: URL(string: "tel:119")!) {
                Label("緊急電話 119", systemImage: "phone.fill")
                    .frame(minHeight: Theme.minTouchTarget)
            }
            Text("搖晃時先趴下、掩護、穩住。搖晃停止後，優先前往室外空曠處並遵循官方指引。")
                .font(.subheadline)
        } header: {
            ThemeSectionHeader(title: "官方避難指引", systemImage: "info.circle", tone: .notice)
        }
    }
}
