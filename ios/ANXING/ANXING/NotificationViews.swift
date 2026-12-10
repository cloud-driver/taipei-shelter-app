import ANXINGKit
import Observation
import SwiftUI

@MainActor
@Observable
final class NotificationInboxModel {
    private(set) var unread: Set<UUID> = []
    private(set) var banner: InboxNotification?
    private var account: UUID?
    private var seen: Set<UUID> = []
    private var acknowledged: Set<UUID> = []
    private var hasReceivedSnapshot = false

    func selectAccount(_ identity: UUID) {
        guard account != identity else { return }
        account = identity
        unread = []
        banner = nil
        seen = []
        acknowledged = []
        hasReceivedSnapshot = false
    }

    func dismissBanner(_ id: UUID) {
        if banner?.id == id { banner = nil }
    }

    func markRead(_ id: UUID, using client: APIClient) async throws {
        let identity = account
        try await client.markNotificationsRead([id])
        guard identity == account, !Task.isCancelled else { return }
        seen.insert(id)
        acknowledged.insert(id)
        unread.remove(id)
        if banner?.id == id { banner = nil }
    }

    func observe(using client: APIClient, identity: UUID) async {
        guard !Task.isCancelled else { return }
        selectAccount(identity)
        while !Task.isCancelled && account == identity {
            do {
                var cursor: String?
                var observedCursors: Set<String> = []
                var items: [InboxNotification] = []
                repeat {
                    let page = try await client.notifications(unreadOnly: true, limit: 100, cursor: cursor)
                    items += page.items
                    cursor = page.nextCursor
                } while cursor.map({ observedCursors.insert($0).inserted }) == true
                guard !Task.isCancelled, account == identity else { return }
                let ids = Set(items.map(\.id)).subtracting(acknowledged)
                if hasReceivedSnapshot, let newest = items.first(where: { ids.contains($0.id) && !seen.contains($0.id) }) {
                    banner = newest
                }
                hasReceivedSnapshot = true
                seen.formUnion(ids)
                unread = ids
            } catch {
                if Task.isCancelled { return }
            }
            do { try await Task.sleep(for: .seconds(60)) } catch { return }
        }
    }
}

extension InboxNotification {
    var localizedTitle: String {
        switch data.type {
        case .known(.crowdRatingRequested): String(localized: "填寫擁擠評分")
        case .known(.routeChanged): data.reason == .known(.shelterPaused)
            ? String(localized: "管理員暫停推薦此場所") : String(localized: "路線更新")
        case .known(.eventAnnouncement): String(localized: "事件公告")
        case .known(.earthquakeReport): summary?.title == nil
            ? String(localized: "氣象署地震報告") : String(localized: "【展示】氣象署地震報告")
        case .unknown: String(localized: "通知")
        }
    }

    var localizedRowTitle: String {
        if data.type == .known(.routeChanged) { return String(localized: "路線更新") }
        return localizedTitle
    }

    var localizedSummary: String? {
        switch data.type {
        case .known(.earthquakeReport):
            guard let value = summary?.magnitude else { return nil }
            let magnitude = value.formatted(.number)
            if let intensity = summary?.taipeiIntensity {
                return String(localized: "規模 \(magnitude)・臺北市 \(intensity)級")
            }
            return String(localized: "規模 \(magnitude)")
        case .known(.routeChanged):
            switch data.reason {
            case .known(.roadClosed): return String(localized: "道路封閉")
            case .known(.roadCongested): return String(localized: "道路擁擠")
            case .known(.shelterCrowded): return String(localized: "場所擁擠暫停推薦")
            case .known(.shelterPaused): return String(localized: "管理員暫停推薦此場所")
            case .known(.shelterUnavailable): return String(localized: "場所暫停")
            case .unknown, nil: return String(localized: "原因未確認")
            }
        case .known(.eventAnnouncement): return summary?.announcementLine
        case .known(.crowdRatingRequested): return summary?.shelterName
        case .unknown: return nil
        }
    }
}

struct NotificationInboxView: View {
    let client: APIClient
    let inbox: NotificationInboxModel
    @State private var items: [InboxNotification] = []
    @State private var nextCursor: String?
    @State private var isLoading = false
    @State private var hasLoaded = false
    @State private var failure: DisplayError?

    var body: some View {
        List {
            if let failure { ErrorMessageView(failure: failure) }
            ForEach(items) { item in
                NavigationLink {
                    NotificationDetailView(item: item, client: client, inbox: inbox) {
                        await load(reset: true)
                    }
                } label: {
                    HStack(alignment: .top, spacing: Theme.Spacing.sm) {
                        VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
                            Text(item.localizedRowTitle).font(.headline)
                            if let summary = item.localizedSummary {
                                Text(summary)
                                    .font(.subheadline)
                                    .foregroundStyle(.secondary)
                                    .lineLimit(1)
                            }
                            Text(item.createdAt, format: .dateTime.month().day().hour().minute())
                                .font(.subheadline).foregroundStyle(.secondary)
                        }
                        Spacer(minLength: Theme.Spacing.xs)
                        if item.readAt == nil {
                            Circle().fill(Theme.accent).frame(width: 8, height: 8)
                                .accessibilityLabel(Text("未讀"))
                                .padding(.top, Theme.Spacing.sm)
                        }
                    }
                    .frame(minHeight: Theme.minTouchTarget)
                    .accessibilityElement(children: .combine)
                }
                .swipeActions {
                    if item.readAt == nil {
                        Button {
                            Task { await markRead(item) }
                        } label: { Label("標為已讀", systemImage: "envelope.open") }
                    }
                }
            }
            if nextCursor != nil && !isLoading { Button("載入更多") { Task { await load(reset: false) } } }
            if isLoading { ProgressView() }
            if hasLoaded && items.isEmpty { Text("目前沒有通知").foregroundStyle(.secondary) }
        }
        .navigationTitle("通知")
        .task { await load(reset: true) }
        .refreshable { await load(reset: true) }
    }

    private func load(reset: Bool) async {
        guard !isLoading else { return }
        isLoading = true
        defer { isLoading = false }
        do {
            let page = try await client.notifications(cursor: reset ? nil : nextCursor)
            guard !Task.isCancelled else { return }
            if reset { items = [] }
            var ids = Set(items.map(\.id))
            items += page.items.filter { ids.insert($0.id).inserted }
            nextCursor = page.nextCursor
            hasLoaded = true
            failure = nil
        } catch {
            if !Task.isCancelled { failure = DisplayError(error) }
        }
    }

    private func markRead(_ item: InboxNotification) async {
        do {
            try await inbox.markRead(item.id, using: client)
            await load(reset: true)
        } catch { failure = DisplayError(error) }
    }
}

private struct NotificationDetailView: View {
    enum Destination {
        case earthquake(Earthquake)
        case route(Route)
        case rating(CheckIn)
        case announcement(EventAnnouncement)
    }

    let item: InboxNotification
    let client: APIClient
    let inbox: NotificationInboxModel
    let onRead: () async -> Void
    @State private var destination: Destination?
    @State private var rating: CheckIn?
    @State private var ratingModel: PresenceModel?
    @State private var loading = true
    @State private var failure: DisplayError?

    var body: some View {
        Group {
            if let destination {
                switch destination {
                case .earthquake(let quake): EarthquakeDetailView(earthquake: quake)
                case .route(let route): RouteReferenceView(route: route, offline: false)
                case .rating(let checkIn):
                    List {
                        Text(checkIn.shelterName).font(.headline)
                        Button("開啟評分") { rating = checkIn }
                        if let failure { ErrorMessageView(failure: failure) }
                    }
                case .announcement(let announcement):
                    List {
                        Text(announcement.title).font(.headline)
                        Text(announcement.body)
                        Text(announcement.publishedAt, format: .dateTime).foregroundStyle(.secondary)
                    }
                }
            } else if loading {
                ProgressView()
            } else {
                List {
                    if let failure { ErrorMessageView(failure: failure) }
                    else { Text("這則通知的內容已無法開啟") }
                }
            }
        }
        .navigationTitle(item.localizedTitle)
        .navigationBarTitleDisplayMode(.inline)
        .sheet(item: $rating) { checkIn in
            if let ratingModel { CrowdRatingView(model: ratingModel, checkIn: checkIn) }
        }
        .task(id: item.id) { await open() }
    }

    private func open() async {
        defer { loading = false }
        do {
            if item.readAt == nil {
                if (try? await inbox.markRead(item.id, using: client)) != nil { await onRead() }
            }
            let data = item.data
            switch data.type {
            case .known(.earthquakeReport):
                if let id = data.earthquakeID { destination = .earthquake(try await client.earthquake(id)) }
            case .known(.routeChanged):
                if let id = data.routeID { destination = .route(try await client.route(id)) }
            case .known(.crowdRatingRequested):
                if let id = data.checkInID {
                    let checkIn = try await client.checkIn(id)
                    guard !Task.isCancelled else { return }
                    ratingModel = PresenceModel(client: client, eventID: checkIn.eventID)
                    destination = .rating(checkIn)
                    rating = checkIn
                }
            case .known(.eventAnnouncement):
                if let eventID = data.eventID, let id = data.announcementID,
                   let notice = try await client.announcements(eventID: eventID, announcementID: id).items.first {
                    destination = .announcement(notice)
                }
            case .unknown: break
            }
        } catch { if !Task.isCancelled { failure = DisplayError(error) } }
    }
}

struct NotificationSettingsView: View {
    let client: APIClient
    @State private var settings: NotificationSettings?
    @State private var isSaving = false
    @State private var isLoading = false
    @State private var failure: DisplayError?

    var body: some View {
        Form {
            if let settings {
                let canSendEmail = settings.email != nil && settings.emailVerified
                Section {
                    if settings.email == nil {
                        Text("請登出後重新以 Google 登入，App 才能取得 Email。Google 帳號必須提供已驗證的 Email。")
                            .foregroundStyle(.secondary)
                    } else if let email = settings.email, settings.emailVerified {
                        LabeledContent("Google Email", value: email)
                    } else {
                        Text("Google 帳號未提供已驗證 Email").foregroundStyle(.secondary)
                    }
                    Toggle("地震報告 Email", isOn: Binding(
                        get: { settings.emailEarthquake },
                        set: { enabled in Task { await save(earthquake: enabled, route: settings.emailRouteChanged) } }
                    ))
                    .disabled(isSaving || !canSendEmail)
                    Toggle("改道 Email", isOn: Binding(
                        get: { settings.emailRouteChanged },
                        set: { enabled in Task { await save(earthquake: settings.emailEarthquake, route: enabled) } }
                    ))
                    .disabled(isSaving || !canSendEmail)
                } footer: {
                    Text("Email 只用於你開啟的通知。兩個選項預設關閉，App 內收件匣仍可查看通知。")
                }
            } else if isLoading {
                ProgressView()
            }
            if let failure {
                ErrorMessageView(failure: failure)
                if settings == nil { Button("重新載入") { Task { await load() } } }
            }
        }
        .navigationTitle("通知設定")
        .task { await load() }
    }

    private func load() async {
        isLoading = true
        defer { isLoading = false }
        do {
            settings = try await client.notificationSettings()
            failure = nil
        } catch { if !Task.isCancelled { failure = DisplayError(error) } }
    }

    private func save(earthquake: Bool, route: Bool) async {
        guard !isSaving else { return }
        isSaving = true
        defer { isSaving = false }
        do {
            settings = try await client.updateNotificationSettings(.init(emailEarthquake: earthquake, emailRouteChanged: route))
            failure = nil
        } catch let error as APIError where error.code == "EMAIL_UNAVAILABLE" {
            if let current = try? await client.notificationSettings() { settings = current }
            failure = DisplayError(error)
        } catch { if !Task.isCancelled { failure = DisplayError(error) } }
    }
}

struct EventAnnouncementListView: View {
    let client: APIClient
    let eventID: UUID
    @State private var items: [EventAnnouncement] = []
    @State private var cursor: String?
    @State private var failure: DisplayError?
    @State private var loading = false
    @State private var loaded = false

    var body: some View {
        List {
            if let failure { ErrorMessageView(failure: failure) }
            ForEach(items) { announcement in
                VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
                    Text(announcement.title).font(.headline)
                    Text(announcement.body)
                    Text(announcement.publishedAt, format: .dateTime).foregroundStyle(.secondary)
                }
                .padding(.vertical, Theme.Spacing.xs)
            }
            if loading { ProgressView() }
            if loaded && items.isEmpty { Text("目前沒有公告").foregroundStyle(.secondary) }
            if cursor != nil && !loading { Button("載入更多") { Task { await load(reset: false) } } }
        }
        .navigationTitle("事件公告")
        .task { await load(reset: true) }
        .refreshable { await load(reset: true) }
    }

    private func load(reset: Bool) async {
        guard !loading else { return }
        loading = true
        defer { loading = false }
        do {
            let result = try await client.announcements(eventID: eventID, cursor: reset ? nil : cursor)
            guard !Task.isCancelled else { return }
            if reset { items = [] }
            let known = Set(items.map(\.id))
            items += result.items.filter { !known.contains($0.id) }
            cursor = result.nextCursor
            failure = nil
            loaded = true
        } catch { if !Task.isCancelled { failure = DisplayError(error) } }
    }
}
