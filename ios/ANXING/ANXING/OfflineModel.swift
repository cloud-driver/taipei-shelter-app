import ANXINGKit
import Foundation
import Network
import Observation

@MainActor
@Observable
final class OfflineModel {
    private(set) var identity = UUID()
    private(set) var isReady = false
    private(set) var networkAvailable = true
    private(set) var networkFailure = false
    private(set) var needsSignIn = false
    private(set) var accountDisabled = false
    private(set) var bundleRefreshFailed = false
    private(set) var bundleRecord: OfflineStore.BundleRecord?
    private(set) var cards: [SavedEvacuationCard] = []
    private(set) var latestRoute: Route?

    private let store = OfflineStore()
    private static let serverKey = "anxing.offline.serverURL"
    private var account: OfflineStore.Account?
    private var latestRefresh: UUID?

    var bundle: OfflineBundle? { bundleRecord?.bundle }
    var hasLocalData: Bool { bundle != nil || !cards.isEmpty || latestRoute != nil }

    func observeNetwork() async {
        let monitor = NWPathMonitor()
        let updates = AsyncStream<Bool>(bufferingPolicy: .bufferingNewest(1)) { continuation in
            monitor.pathUpdateHandler = { path in
                continuation.yield(path.status == .satisfied)
            }
            monitor.start(queue: DispatchQueue(label: "anxing.connectivity"))
        }
        defer { monitor.cancel() }
        for await available in updates { networkAvailable = available }
    }

    func activate(user: User, server: URL) async {
        let selected = OfflineStore.Account(id: user.userID)
        guard account != selected || !isReady else { return }
        clearView()
        account = selected
        let expected = identity
        do {
            if let previousServer = UserDefaults.standard.string(forKey: Self.serverKey),
               previousServer != server.absoluteString,
               let previousAccount = await store.activeAccount {
                guard identity == expected, !Task.isCancelled else { return }
                try await store.wipe(account: previousAccount)
            }
            try await store.activate(account: selected)
            guard identity == expected, !Task.isCancelled else { return }
            UserDefaults.standard.set(server.absoluteString, forKey: Self.serverKey)
            try await load(account: selected, identity: expected)
            if identity == expected { isReady = true }
        } catch { return }
    }

    func restore(server: URL) async {
        guard account == nil,
              UserDefaults.standard.string(forKey: Self.serverKey) == server.absoluteString
        else { return }
        let expected = identity
        guard let previous = await store.activeAccount, identity == expected, !Task.isCancelled else { return }
        account = previous
        isReady = true
        do {
            try await load(account: previous, identity: expected)
        } catch { return }
    }

    private func load(account: OfflineStore.Account, identity expected: UUID) async throws {
        let record = try await store.loadBundle(account: account)
        let savedCards = try await store.listCards(account: account)
        let route = try? await store.loadLatestRoute(account: account)
        guard identity == expected, !Task.isCancelled else { return }
        bundleRecord = record
        cards = savedCards
        latestRoute = route
    }

    func refresh(using client: APIClient) async {
        guard let account, isReady, networkAvailable, !accountDisabled else { return }
        let expected = identity
        let attempt = UUID()
        let requestedETag = bundleRecord?.etag
        latestRefresh = attempt
        do {
            let result = try await client.offlineBundle(etag: requestedETag)
            guard identity == expected, latestRefresh == attempt, !Task.isCancelled else { return }
            var record = try await store.saveBundle(result, matching: requestedETag, account: account)
            guard identity == expected, latestRefresh == attempt, !Task.isCancelled else { return }
            if record == nil {
                // 快取檔案不符時，重新下載整份資料包。
                let download = try await client.offlineBundle()
                guard identity == expected, latestRefresh == attempt, !Task.isCancelled else { return }
                record = try await store.saveBundle(download, matching: nil, account: account)
                guard identity == expected, latestRefresh == attempt, !Task.isCancelled else { return }
            }
            if let record { bundleRecord = record }
            networkFailure = false
            bundleRefreshFailed = record == nil
            needsSignIn = false
        } catch {
            guard identity == expected, latestRefresh == attempt, !Task.isCancelled,
                  !(error is CancellationError), (error as? URLError)?.code != .cancelled,
                  (error as? APIClientError) != .authenticationChanged
            else { return }
            noteAuthenticationError(error)
            bundleRefreshFailed = true
            networkFailure = error is URLError
        }
    }

    func noteAuthenticationError(_ error: any Error) {
        guard let error = error as? APIError else { return }
        switch error.code {
        case "AUTH_REQUIRED", "REFRESH_INVALID", "SESSION_EXPIRED": needsSignIn = true
        case "ACCOUNT_DISABLED": accountDisabled = true
        default: break
        }
    }

    func signedIn() {
        needsSignIn = false
        networkFailure = false
        accountDisabled = false
    }

    func wipe() async throws {
        if let account { try await store.wipe(account: account) }
        UserDefaults.standard.removeObject(forKey: Self.serverKey)
        clearView()
    }

    func clearView() {
        identity = UUID()
        account = nil
        isReady = false
        bundleRecord = nil
        cards = []
        latestRoute = nil
        bundleRefreshFailed = false
        signedIn()
    }

    func saveLatestRoute(_ route: Route) async {
        guard let account, isReady, !accountDisabled, !Task.isCancelled else { return }
        let expected = identity
        do {
            try await store.saveLatestRoute(route, account: account)
            if identity == expected && !Task.isCancelled { latestRoute = route }
        } catch { return }
    }

    func createCard(
        at location: Coordinates, title: String, meetingPoint: String?, using client: APIClient
    ) async throws {
        guard let account, isReady else { throw OfflineStoreError.inactiveAccount }
        let expected = identity
        guard cards.count < OfflineStore.cardLimit else { throw OfflineStoreError.cardLimit }
        let card = try await client.createEvacuationCard(lat: location.lat, lon: location.lon)
        try Task.checkCancellation()
        guard identity == expected else { throw OfflineStoreError.inactiveAccount }
        try await store.addCard(card, title: title, meetingPoint: meetingPoint, account: account)
        try await reloadCards(account: account, identity: expected)
    }

    func editCard(_ id: UUID, title: String, meetingPoint: String?) async throws {
        guard let account else { throw OfflineStoreError.inactiveAccount }
        let expected = identity
        _ = try await store.updateCard(id, title: title, meetingPoint: meetingPoint, account: account)
        try await reloadCards(account: account, identity: expected)
    }

    func deleteCard(_ id: UUID) async throws {
        guard let account else { throw OfflineStoreError.inactiveAccount }
        let expected = identity
        try await store.deleteCard(id, account: account)
        try await reloadCards(account: account, identity: expected)
    }

    func roadReportIDs() async throws -> [UUID] {
        guard let account, isReady else { throw AppIssue.roadAccountUnavailable }
        let expected = identity
        let ids = try await store.roadReportIDs(account: account)
        guard identity == expected else { throw APIClientError.authenticationChanged }
        return ids
    }

    func submitRoadReport(_ operation: RoadReportOperation, using client: APIClient) async throws -> RoadReport {
        guard let account, isReady else { throw AppIssue.roadAccountUnavailable }
        let expected = identity
        let report = try await client.createRoadReport(operation)
        guard identity == expected else { throw APIClientError.authenticationChanged }
        try await store.saveRoadReportID(report.id, account: account)
        guard identity == expected else { throw APIClientError.authenticationChanged }
        return report
    }

    private func reloadCards(account: OfflineStore.Account, identity expected: UUID) async throws {
        let result = try await store.listCards(account: account)
        guard identity == expected else { return }
        cards = result
    }
}
