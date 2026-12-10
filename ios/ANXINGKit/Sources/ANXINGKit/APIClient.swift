import Foundation

public struct APIError: Swift.Error, Sendable {
    public let code: String
    public let message: String
    public let requestID: UUID
    public let statusCode: Int
    public let details: [String: JSONValue]?
    public let retryAfter: String?

    init(response: ErrorResponse, statusCode: Int, retryAfter: String? = nil) {
        code = response.code
        message = response.message
        requestID = response.requestID
        self.statusCode = statusCode
        details = response.details
        self.retryAfter = retryAfter
    }

    public var requiresNavigationReload: Bool {
        ["ROUTING_STATE_CHANGED", "GRAPH_VERSION_MISMATCH", "EVENT_NOT_ACTIVE"].contains(code)
    }
}

public enum APIClientError: Swift.Error, Sendable, Equatable {
    case invalidURL
    case nonHTTPResponse
    case unexpectedHTTPStatus(Int)
    case retryableHTTPStatus(Int, retryAfter: String?)
    case signedOut
    case authenticationChanged
}

public enum AuthenticationState: Sendable, Equatable {
    case signedOut
    case signedIn(User)
}

/// 代表一次建路操作。重送時重用同一份資料及 key。
public struct RouteOperation: Sendable {
    public let idempotencyKey: UUID
    fileprivate let body: Data

    public init(_ input: RouteInput) throws {
        idempotencyKey = UUID()
        body = try ANXINGJSON.encoder().encode(input)
    }
}

/// 代表一次報到。重送時沿用原始資料與 key。
public struct CheckInOperation: Sendable {
    public let idempotencyKey: UUID
    fileprivate let body: Data

    public init(_ input: CheckInInput) throws {
        idempotencyKey = UUID()
        body = try ANXINGJSON.encoder().encode(input)
    }
}

/// 代表一次路況回報。重送時沿用相同的內容及 key。
public struct RoadReportOperation: Sendable {
    public let idempotencyKey: UUID
    fileprivate let body: Data

    public init(_ input: RoadReportInput) throws {
        idempotencyKey = UUID()
        body = try ANXINGJSON.encoder().encode(input)
    }
}

public actor APIClient {
    private let baseURL: URL
    private let urlSession: URLSession
    private let tokenStore: any TokenStore
    private var session: Session?
    private var generation: UInt64 = 0
    private var refreshTask: Task<Session, any Swift.Error>?
    private var refreshFailure: (generation: UInt64, error: APIError)?
    private var authenticationObservers: [UUID: AsyncStream<AuthenticationState>.Continuation] = [:]

    /// baseURL 應包含 /api/v1。
    public init(baseURL: URL, urlSession: URLSession = .shared, tokenStore: any TokenStore) throws {
        self.baseURL = baseURL
        self.urlSession = urlSession
        self.tokenStore = tokenStore
        session = try tokenStore.load()
    }

    public var authenticationState: AuthenticationState {
        if let session { return .signedIn(session.user) }
        return .signedOut
    }

    /// 每次呼叫都建立獨立訂閱，先回傳訂閱當下的狀態。
    public func authenticationStates() -> AsyncStream<AuthenticationState> {
        let id = UUID()
        let (stream, continuation) = AsyncStream<AuthenticationState>.makeStream()
        continuation.onTermination = { [weak self] _ in
            Task { await self?.removeAuthenticationObserver(id) }
        }
        authenticationObservers[id] = continuation
        continuation.yield(authenticationState)
        return stream
    }

    deinit {
        for continuation in authenticationObservers.values { continuation.finish() }
    }

    public func health() async throws -> Health {
        try await decode(Health.self, execute(request(["health"])))
    }

    @discardableResult
    public func signIn(_ login: GoogleLogin) async throws -> Session {
        let initialGeneration = generation
        let request = try request(
            ["auth", "google"], method: "POST", body: ANXINGJSON.encoder().encode(login)
        )
        let signedIn = try await decode(Session.self, execute(request))
        guard generation == initialGeneration else { throw APIClientError.authenticationChanged }
        try tokenStore.save(signedIn)
        replaceSession(signedIn)
        return signedIn
    }

    public func signOut() async throws {
        let initialGeneration = generation
        let previous = session
        if let previous, let logout = try? request(["auth", "logout"], method: "POST") {
            // 伺服器端的工作階段會在 30 天後到期，或在同一裝置下次登入時撤銷。
            _ = try? await execute(logout, bearer: previous.accessToken)
        }
        // 等待遠端登出期間，可能已有新的登入。
        guard generation == initialGeneration || session == nil else { return }
        try clearSession()
    }

    public func currentUser() async throws -> User {
        try await decode(User.self, authorized(request(["me"])))
    }

    public func activeEvent() async throws -> Event {
        try await decode(Event.self, authorized(request(["events", "active"])))
    }

    public func shelters(
        eventID: UUID, district: District? = nil, limit: Int? = nil, cursor: String? = nil
    ) async throws -> ShelterPage {
        var query = [URLQueryItem(name: "event_id", value: eventID.uuidString.lowercased())]
        if let district { query.append(URLQueryItem(name: "district", value: district.rawValue)) }
        if let limit { query.append(URLQueryItem(name: "limit", value: String(limit))) }
        if let cursor { query.append(URLQueryItem(name: "cursor", value: cursor)) }
        return try await decode(ShelterPage.self, authorized(request(["shelters"], query: query)))
    }

    public func createRoute(_ input: RouteInput) async throws -> Route {
        try await createRoute(RouteOperation(input))
    }

    public func createRoute(_ operation: RouteOperation) async throws -> Route {
        var request = try request(["routes"], method: "POST", body: operation.body)
        request.setValue(operation.idempotencyKey.uuidString.lowercased(), forHTTPHeaderField: "Idempotency-Key")
        return try await decode(Route.self, authorized(request))
    }

    public func route(_ routeID: UUID) async throws -> Route {
        try await decode(
            Route.self, authorized(request(["routes", routeID.uuidString.lowercased()]))
        )
    }

    public func createCheckIn(_ input: CheckInInput) async throws -> CheckIn {
        try await createCheckIn(CheckInOperation(input))
    }

    public func createCheckIn(_ operation: CheckInOperation) async throws -> CheckIn {
        var request = try request(["check-ins"], method: "POST", body: operation.body)
        request.setValue(operation.idempotencyKey.uuidString.lowercased(), forHTTPHeaderField: "Idempotency-Key")
        return try await decode(CheckIn.self, authorized(request))
    }

    public func currentPresence(eventID: UUID) async throws -> CurrentPresence {
        let query = [URLQueryItem(name: "event_id", value: eventID.uuidString.lowercased())]
        return try await decode(CurrentPresence.self, authorized(request(["me", "presence"], query: query)))
    }

    public func checkIn(_ checkInID: UUID) async throws -> CheckIn {
        try await decode(CheckIn.self, authorized(request(["check-ins", checkInID.uuidString.lowercased()])))
    }

    public func depart(_ checkInID: UUID, _ input: DepartureInput) async throws -> CheckIn {
        let body = try ANXINGJSON.encoder().encode(input)
        let request = try request(["check-ins", checkInID.uuidString.lowercased(), "departure"], method: "PUT", body: body)
        return try await decode(CheckIn.self, authorized(request))
    }

    public func rateCrowd(_ checkInID: UUID, _ input: RatingInput) async throws -> CheckIn {
        let body = try ANXINGJSON.encoder().encode(input)
        let request = try request(["check-ins", checkInID.uuidString.lowercased(), "crowd-rating"], method: "PUT", body: body)
        return try await decode(CheckIn.self, authorized(request))
    }

    public func shelterOccupancy(shelterID: String, eventID: UUID) async throws -> ShelterOccupancy {
        let query = [URLQueryItem(name: "event_id", value: eventID.uuidString.lowercased())]
        let request = try request(["shelters", shelterID, "occupancy"], query: query)
        return try await decode(ShelterOccupancy.self, authorized(request))
    }

    public func overrideShelterCrowd(shelterID: String, _ input: CrowdOverrideInput) async throws -> CrowdOverride {
        let body = try ANXINGJSON.encoder().encode(input)
        let request = try request(["admin", "shelters", shelterID, "crowd-override"], method: "PATCH", body: body)
        return try await decode(CrowdOverride.self, authorized(request))
    }

    public func nearbyRoadSegments(
        eventID: UUID, graphVersion: String, location: Coordinates, limit: Int? = nil
    ) async throws -> RoadSegments {
        var query = roadQuery(eventID: eventID, graphVersion: graphVersion)
        query.append(URLQueryItem(name: "lat", value: String(location.lat)))
        query.append(URLQueryItem(name: "lon", value: String(location.lon)))
        if let limit { query.append(URLQueryItem(name: "limit", value: String(limit))) }
        let request = try request(["road-segments", "nearby"], query: query)
        return try await decode(RoadSegments.self, authorized(request))
    }

    public func roadSegment(
        edgeID: String, eventID: UUID, graphVersion: String
    ) async throws -> RoadSegmentDetail {
        let query = roadQuery(eventID: eventID, graphVersion: graphVersion)
        let request = try request(["road-segments", edgeID], query: query)
        return try await decode(RoadSegmentDetail.self, authorized(request))
    }

    public func createRoadReport(_ input: RoadReportInput) async throws -> RoadReport {
        try await createRoadReport(RoadReportOperation(input))
    }

    public func createRoadReport(_ operation: RoadReportOperation) async throws -> RoadReport {
        var request = try request(["road-reports"], method: "POST", body: operation.body)
        request.setValue(operation.idempotencyKey.uuidString.lowercased(), forHTTPHeaderField: "Idempotency-Key")
        return try await decode(RoadReport.self, authorized(request))
    }

    public func roadReport(_ reportID: UUID) async throws -> RoadReport {
        let request = try request(["road-reports", reportID.uuidString.lowercased()])
        return try await decode(RoadReport.self, authorized(request))
    }

    public func roadTraffic(
        eventID: UUID, graphVersion: String, edgeID: String
    ) async throws -> RoadTraffic {
        let query = roadQuery(eventID: eventID, graphVersion: graphVersion)
        let request = try request(["road-segments", edgeID, "traffic"], query: query)
        return try await decode(RoadTraffic.self, authorized(request))
    }

    public func adminRoadReports(
        eventID: UUID, status: RoadReportStatus? = nil, limit: Int? = nil, cursor: String? = nil
    ) async throws -> AdminRoadReportPage {
        var query = [URLQueryItem(name: "event_id", value: eventID.uuidString.lowercased())]
        if let status { query.append(URLQueryItem(name: "status", value: status.rawValue)) }
        if let limit { query.append(URLQueryItem(name: "limit", value: String(limit))) }
        if let cursor { query.append(URLQueryItem(name: "cursor", value: cursor)) }
        let request = try request(["admin", "road-reports"], query: query)
        return try await decode(AdminRoadReportPage.self, authorized(request))
    }

    public func reviewRoadReport(_ reportID: UUID, _ input: RoadReviewInput) async throws -> AdminRoadReport {
        let body = try ANXINGJSON.encoder().encode(input)
        let request = try request(
            ["admin", "road-reports", reportID.uuidString.lowercased()], method: "PATCH", body: body
        )
        return try await decode(AdminRoadReport.self, authorized(request))
    }

    private func roadQuery(eventID: UUID, graphVersion: String) -> [URLQueryItem] {
        [
            URLQueryItem(name: "event_id", value: eventID.uuidString.lowercased()),
            URLQueryItem(name: "graph_version", value: graphVersion),
        ]
    }

    public func offlineBundle(etag: String? = nil) async throws -> OfflineBundleResult {
        var request = try request(["offline-bundle"])
        // 資料包快取由 OfflineStore 管理，保留伺服器回傳的 304。
        request.cachePolicy = .reloadIgnoringLocalCacheData
        request.setValue(etag, forHTTPHeaderField: "If-None-Match")
        let (data, response) = try await authorizedResponse(request, acceptsNotModified: true)
        if response.statusCode == 304 { return .notModified }
        return .updated(
            try decode(OfflineBundle.self, data), response.value(forHTTPHeaderField: "ETag")
        )
    }

    public func createEvacuationCard(lat: Double, lon: Double) async throws -> EvacuationCard {
        let input = EvacuationCardInput(location: Coordinates(lat: lat, lon: lon))
        let body = try ANXINGJSON.encoder().encode(input)
        let request = try request(["evacuation-cards"], method: "POST", body: body)
        return try await decode(EvacuationCard.self, authorized(request))
    }

    private func replaceSession(_ session: Session?) {
        let previousState = authenticationState
        generation &+= 1
        self.session = session
        refreshTask?.cancel()
        refreshTask = nil
        refreshFailure = nil
        publishAuthenticationChange(from: previousState)
    }

    /// 清除本機工作階段，不發送登出請求。
    public func clearSession() throws {
        replaceSession(nil)
        try tokenStore.clear()
    }

    private func removeAuthenticationObserver(_ id: UUID) {
        authenticationObservers.removeValue(forKey: id)
    }

    private func publishAuthenticationChange(from previous: AuthenticationState) {
        let current = authenticationState
        guard previous != current else { return }
        for continuation in authenticationObservers.values { continuation.yield(current) }
    }

    private func request(
        _ path: [String], method: String = "GET", query: [URLQueryItem] = [], body: Data? = nil
    ) throws -> URLRequest {
        let target = path.reduce(baseURL) { $0.appendingPathComponent($1) }
        guard var components = URLComponents(url: target, resolvingAgainstBaseURL: false),
              components.host != nil, let scheme = components.scheme,
              ["http", "https"].contains(scheme.lowercased())
        else { throw APIClientError.invalidURL }
        if !query.isEmpty { components.queryItems = query }
        guard let url = components.url else { throw APIClientError.invalidURL }
        var request = URLRequest(url: url)
        request.httpMethod = method
        request.httpBody = body
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        if body != nil { request.setValue("application/json", forHTTPHeaderField: "Content-Type") }
        return request
    }

    private func execute(_ original: URLRequest, bearer accessToken: String? = nil) async throws -> Data {
        try await executeResponse(original, bearer: accessToken).0
    }

    private func executeResponse(
        _ original: URLRequest, bearer accessToken: String?, acceptsNotModified: Bool = false
    ) async throws -> (Data, HTTPURLResponse) {
        try Task.checkCancellation()
        var request = original
        if let accessToken {
            request.setValue("Bearer \(accessToken)", forHTTPHeaderField: "Authorization")
        }
        let (data, response) = try await urlSession.data(for: request)
        guard let http = response as? HTTPURLResponse else { throw APIClientError.nonHTTPResponse }
        guard (200..<300).contains(http.statusCode) || (acceptsNotModified && http.statusCode == 304) else {
            let retryAfter = http.value(forHTTPHeaderField: "Retry-After")
            if let error = try? ANXINGJSON.decoder().decode(ErrorResponse.self, from: data) {
                throw APIError(response: error, statusCode: http.statusCode, retryAfter: retryAfter)
            }
            if http.statusCode == 429 || http.statusCode == 503 {
                throw APIClientError.retryableHTTPStatus(http.statusCode, retryAfter: retryAfter)
            }
            throw APIClientError.unexpectedHTTPStatus(http.statusCode)
        }
        return (data, http)
    }

    private func executeAuthorized(
        _ request: URLRequest, bearer accessToken: String, generation expected: UInt64,
        acceptsNotModified: Bool
    ) async throws -> (Data, HTTPURLResponse) {
        do {
            return try await executeResponse(request, bearer: accessToken, acceptsNotModified: acceptsNotModified)
        } catch let error as APIError {
            let revoked = error.statusCode == 401 && error.code == "AUTH_REQUIRED"
                && session?.accessToken == accessToken
            let disabled = error.statusCode == 403 && error.code == "ACCOUNT_DISABLED"
            if generation == expected && (revoked || disabled) {
                // 無論持久儲存是否成功清除，都回傳伺服器原本的錯誤。
                try? clearSession()
            }
            throw error
        }
    }

    private func decode<T: Decodable>(_ type: T.Type, _ data: Data) throws -> T {
        try ANXINGJSON.decoder().decode(type, from: data)
    }

    private func authorized(_ original: URLRequest) async throws -> Data {
        try await authorizedResponse(original).0
    }

    private func authorizedResponse(
        _ original: URLRequest, acceptsNotModified: Bool = false
    ) async throws -> (Data, HTTPURLResponse) {
        guard let session else { throw APIClientError.signedOut }
        let initialGeneration = generation
        let accessToken = session.accessToken
        let response: (Data, HTTPURLResponse)
        do {
            response = try await executeAuthorized(
                original, bearer: accessToken, generation: initialGeneration, acceptsNotModified: acceptsNotModified
            )
        } catch let error as APIError where error.statusCode == 401
            && (error.code == "SESSION_EXPIRED" || error.code == "AUTH_REQUIRED") {
            if error.code == "AUTH_REQUIRED" {
                guard generation == initialGeneration, let current = self.session,
                      current.accessToken != accessToken else { throw error }
            }
            let refreshed = try await refreshedSession(after: accessToken, generation: initialGeneration)
            guard generation == initialGeneration else { throw APIClientError.authenticationChanged }
            response = try await executeAuthorized(
                original, bearer: refreshed.accessToken, generation: initialGeneration,
                acceptsNotModified: acceptsNotModified
            )
        }
        guard generation == initialGeneration else { throw APIClientError.authenticationChanged }
        return response
    }

    private func refreshedSession(after accessToken: String, generation expected: UInt64) async throws -> Session {
        // 晚到的 401 可能發生在另一個請求已經刷新完畢之後。
        if let failure = refreshFailure, failure.generation == expected { throw failure.error }
        guard generation == expected, let session else { throw APIClientError.authenticationChanged }
        if session.accessToken != accessToken { return session }
        if let refreshTask { return try await refreshTask.value }
        let task = Task { try await refresh(session, generation: expected) }
        refreshTask = task
        return try await task.value
    }

    private func refresh(_ previous: Session, generation expected: UInt64) async throws -> Session {
        defer {
            if generation == expected { refreshTask = nil }
        }
        let data = try ANXINGJSON.encoder().encode(RefreshRequest(refreshToken: previous.refreshToken))
        let request = try request(["auth", "refresh"], method: "POST", body: data)
        do {
            let renewed = try await decode(Session.self, execute(request))
            guard generation == expected else { throw APIClientError.authenticationChanged }
            try tokenStore.save(renewed)
            let previousState = authenticationState
            session = renewed
            publishAuthenticationChange(from: previousState)
            return renewed
        } catch let error as APIError where error.code == "REFRESH_INVALID" {
            guard generation == expected else { throw APIClientError.authenticationChanged }
            try? clearSession()
            refreshFailure = (expected, error)
            throw error
        }
    }
}

extension APIClient {
    private func pageParameters(limit: Int?, cursor: String?) -> [URLQueryItem] {
        var query: [URLQueryItem] = []
        if let limit { query.append(.init(name: "limit", value: String(limit))) }
        if let cursor { query.append(.init(name: "cursor", value: cursor)) }
        return query
    }

    private func writeRequest<Input: Encodable>(
        _ path: [String], method: String, input: Input, key: UUID? = nil
    ) throws -> URLRequest {
        var request = try request(path, method: method, body: ANXINGJSON.encoder().encode(input))
        if let key { request.setValue(key.uuidString.lowercased(), forHTTPHeaderField: "Idempotency-Key") }
        return request
    }

    public func notifications(
        unreadOnly: Bool = false, limit: Int? = nil, cursor: String? = nil
    ) async throws -> NotificationPage {
        var query = pageParameters(limit: limit, cursor: cursor)
        if unreadOnly { query.append(.init(name: "unread_only", value: "true")) }
        return try await decode(NotificationPage.self, authorized(request(["me", "notifications"], query: query)))
    }

    public func markNotificationsRead(_ ids: [UUID]) async throws {
        let request = try writeRequest(["me", "notifications", "read"], method: "POST", input: NotificationRead(notificationIDs: ids))
        _ = try await authorized(request)
    }

    public func notificationSettings() async throws -> NotificationSettings {
        try await decode(NotificationSettings.self, authorized(request(["me", "notification-settings"])))
    }

    public func updateNotificationSettings(_ input: NotificationSettingsInput) async throws -> NotificationSettings {
        let request = try writeRequest(["me", "notification-settings"], method: "PUT", input: input)
        return try await decode(NotificationSettings.self, authorized(request))
    }

    public func earthquakes(
        taipeiOnly: Bool = false, limit: Int? = nil, cursor: String? = nil
    ) async throws -> EarthquakePage {
        var query = pageParameters(limit: limit, cursor: cursor)
        if taipeiOnly { query.append(.init(name: "taipei_only", value: "true")) }
        return try await decode(EarthquakePage.self, authorized(request(["earthquakes"], query: query)))
    }

    public func earthquake(_ id: UUID) async throws -> Earthquake {
        try await decode(Earthquake.self, authorized(request(["earthquakes", id.uuidString.lowercased()])))
    }

    public func startEvent(_ input: EventStartInput, idempotencyKey: UUID = UUID()) async throws -> Event {
        let request = try writeRequest(["admin", "events"], method: "POST", input: input, key: idempotencyKey)
        return try await decode(Event.self, authorized(request))
    }

    public func endEvent(_ eventID: UUID, _ input: EventEndInput) async throws -> Event {
        let request = try writeRequest(["admin", "events", eventID.uuidString.lowercased(), "end"], method: "POST", input: input)
        return try await decode(Event.self, authorized(request))
    }

    public func announcements(
        eventID: UUID, announcementID: UUID? = nil, limit: Int? = nil, cursor: String? = nil
    ) async throws -> AnnouncementPage {
        var query = pageParameters(limit: limit, cursor: cursor)
        if let announcementID { query.append(.init(name: "announcement_id", value: announcementID.uuidString.lowercased())) }
        let request = try request(["events", eventID.uuidString.lowercased(), "announcements"], query: query)
        return try await decode(AnnouncementPage.self, authorized(request))
    }

    public func publishAnnouncement(
        eventID: UUID, _ input: AnnouncementInput, idempotencyKey: UUID = UUID()
    ) async throws -> EventAnnouncement {
        let request = try writeRequest(
            ["admin", "events", eventID.uuidString.lowercased(), "announcements"], method: "POST",
            input: input, key: idempotencyKey
        )
        return try await decode(EventAnnouncement.self, authorized(request))
    }

    public func setShelterOpening(_ shelterID: String, _ input: ShelterOpeningInput) async throws -> ShelterOpeningUpdate {
        let request = try writeRequest(["admin", "shelters", shelterID, "opening"], method: "PUT", input: input)
        return try await decode(ShelterOpeningUpdate.self, authorized(request))
    }

    public func adminUsers(
        userID: UUID? = nil, role: User.Role? = nil, status: AdminUser.Status? = nil,
        limit: Int? = nil, cursor: String? = nil
    ) async throws -> AdminUserPage {
        var query = pageParameters(limit: limit, cursor: cursor)
        if let userID { query.append(.init(name: "user_id", value: userID.uuidString.lowercased())) }
        if let role { query.append(.init(name: "role", value: role.rawValue)) }
        if let status { query.append(.init(name: "status", value: status.rawValue)) }
        return try await decode(AdminUserPage.self, authorized(request(["admin", "users"], query: query)))
    }

    public func updateUserAccess(_ userID: UUID, _ input: AccountAccessInput) async throws -> AdminUser {
        let request = try writeRequest(["admin", "users", userID.uuidString.lowercased(), "access"], method: "PATCH", input: input)
        return try await decode(AdminUser.self, authorized(request))
    }
}

extension APIClient {
    private struct EmptyDemoInput: Encodable {}

    public func demoStatus() async throws -> DemoStatus {
        try await decode(DemoStatus.self, authorized(request(["demo", "status"])))
    }

    public func injectDemoEarthquake(idempotencyKey: UUID = UUID()) async throws -> DemoEarthquakeResult {
        try await demoWrite(["earthquake"], EmptyDemoInput(), key: idempotencyKey)
    }

    public func startDemoRealEvent(
        _ input: DemoRealEventInput = .init(), idempotencyKey: UUID = UUID()
    ) async throws -> Event {
        try await demoWrite(["real-event"], input, key: idempotencyKey)
    }

    public func submitDemoCrowd(
        _ input: DemoCrowdInput, idempotencyKey: UUID = UUID()
    ) async throws -> ShelterOccupancy {
        try await demoWrite(["crowd"], input, key: idempotencyKey)
    }

    public func closeDemoRoads(
        _ input: DemoClosureInput, idempotencyKey: UUID = UUID()
    ) async throws -> DemoClosureResult {
        try await demoWrite(["road-closure"], input, key: idempotencyKey)
    }

    public func clearDemoRoadClosures(idempotencyKey: UUID = UUID()) async throws -> DemoClearClosuresResult {
        try await demoWrite(["road-closure", "clear"], EmptyDemoInput(), key: idempotencyKey)
    }

    public func resetDemoActors(idempotencyKey: UUID = UUID()) async throws -> DemoResetActorsResult {
        try await demoWrite(["reset-actors"], EmptyDemoInput(), key: idempotencyKey)
    }

    private func demoWrite<Result: Decodable>(
        _ path: [String], _ input: some Encodable, key: UUID
    ) async throws -> Result {
        let request = try writeRequest(["demo"] + path, method: "POST", input: input, key: key)
        return try await decode(Result.self, authorized(request))
    }
}
