import Foundation
import Testing
import ANXINGKit

private struct StubRequest: Sendable {
    let path: String
    let method: String?
    let authorization: String?
    let idempotencyKey: String?
    let body: Data?

    init(_ request: URLRequest) {
        path = request.url?.path ?? ""
        method = request.httpMethod
        authorization = request.value(forHTTPHeaderField: "Authorization")
        idempotencyKey = request.value(forHTTPHeaderField: "Idempotency-Key")
        if let body = request.httpBody {
            self.body = body
        } else if let stream = request.httpBodyStream {
            stream.open()
            defer { stream.close() }
            var data = Data()
            var buffer = [UInt8](repeating: 0, count: 4096)
            while true {
                let count = stream.read(&buffer, maxLength: buffer.count)
                if count <= 0 { break }
                data.append(contentsOf: buffer.prefix(count))
            }
            body = data
        } else {
            body = nil
        }
    }
}

private enum StubReply: Sendable {
    case http(status: Int, body: Data)
    case networkFailure(URLError.Code)

    init(_ status: Int, _ body: Data) {
        self = .http(status: status, body: body)
    }
}

private typealias StubHandler = @Sendable (StubRequest) async -> StubReply

private final class StubRegistrations: @unchecked Sendable {
    private let lock = NSLock()
    private var handlers: [String: StubHandler] = [:]

    func install(_ handler: @escaping StubHandler, host: String) {
        lock.withLock { handlers[host] = handler }
    }

    func remove(host: String) {
        lock.withLock { handlers[host] = nil }
    }

    func handler(host: String) -> StubHandler? {
        lock.withLock { handlers[host] }
    }
}

private final class StubURLProtocol: URLProtocol, @unchecked Sendable {
    static let registrations = StubRegistrations()
    private let lock = NSLock()
    private var pending: Task<Void, Never>?

    override class func canInit(with request: URLRequest) -> Bool {
        request.url?.host?.hasSuffix(".invalid") == true
    }

    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        guard let url = request.url, let host = url.host,
              let handler = Self.registrations.handler(host: host)
        else {
            client?.urlProtocol(self, didFailWithError: URLError(.unsupportedURL))
            return
        }
        let captured = StubRequest(request)
        lock.withLock {
            pending = Task { @Sendable [weak self] in
                let reply = await handler(captured)
                guard let self, !Task.isCancelled else { return }
                switch reply {
                case let .http(status, body):
                    guard let response = HTTPURLResponse(
                        url: url, statusCode: status, httpVersion: "HTTP/1.1",
                        headerFields: ["Content-Type": "application/json"]
                    ) else {
                        client?.urlProtocol(self, didFailWithError: URLError(.badServerResponse))
                        return
                    }
                    client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
                    client?.urlProtocol(self, didLoad: body)
                    client?.urlProtocolDidFinishLoading(self)
                case let .networkFailure(code):
                    client?.urlProtocol(self, didFailWithError: URLError(code))
                }
            }
        }
    }

    override func stopLoading() {
        lock.withLock {
            pending?.cancel()
            pending = nil
        }
    }
}

private struct StubClient {
    let client: APIClient
    private let urlSession: URLSession
    private let host: String

    init(store: any TokenStore, handler: @escaping StubHandler) throws {
        host = "\(UUID().uuidString.lowercased()).invalid"
        let url = try #require(URL(string: "https://\(host)/api/v1"))
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [StubURLProtocol.self]
        urlSession = URLSession(configuration: configuration)
        client = try APIClient(baseURL: url, urlSession: urlSession, tokenStore: store)
        StubURLProtocol.registrations.install(handler, host: host)
    }

    func close() {
        urlSession.invalidateAndCancel()
        StubURLProtocol.registrations.remove(host: host)
    }
}

private actor ReplySequence {
    private(set) var requests: [StubRequest] = []
    private var replies: [StubReply]

    init(_ replies: [StubReply]) { self.replies = replies }

    func respond(to request: StubRequest) -> StubReply {
        requests.append(request)
        guard !replies.isEmpty else { return StubReply(500, Data()) }
        return replies.removeFirst()
    }
}

private func sessionError(_ code: String, status: Int = 401) throws -> StubReply {
    StubReply(status, try changedFixture("unauthorized") { $0["code"] = code })
}

@Test func decodesHTTPErrorWithRequestIDStatusAndDetails() async throws {
    let body = try changedFixture("not-found") { $0["details"] = ["reason": "retention_expired"] }
    let script = ReplySequence([StubReply(404, body)])
    let store = InMemoryTokenStore(try model(Session.self, "session"))
    let stub = try StubClient(store: store) { await script.respond(to: $0) }
    defer { stub.close() }

    let route = try model(Route.self, "route")
    do {
        _ = try await stub.client.route(route.routeID)
        Issue.record("預期收到 APIError")
    } catch let error as APIError {
        let expected = try model(ErrorResponse.self, "not-found")
        #expect(error.code == expected.code)
        #expect(error.message == expected.message)
        #expect(error.statusCode == 404)
        #expect(error.requestID == expected.requestID)
        #expect(error.details == ["reason": .string("retention_expired")])
    }
}

@Test func sendsBearerAndPersistsSignInAndSignOut() async throws {
    let script = ReplySequence([
        StubReply(200, try fixture("health")),
        StubReply(200, try fixture("session")),
        StubReply(200, try fixture("user")),
        StubReply(204, Data()),
    ])
    let store = InMemoryTokenStore()
    let stub = try StubClient(store: store) { await script.respond(to: $0) }
    defer { stub.close() }
    #expect(try await stub.client.health().status == .known(.ready))
    let login = try model(GoogleLogin.self, "google-login")
    let session = try await stub.client.signIn(login)
    #expect(store.load()?.refreshToken == session.refreshToken)
    #expect(await stub.client.authenticationState == .signedIn(session.user))
    #expect(try await stub.client.currentUser() == session.user)
    try await stub.client.signOut()
    #expect(await stub.client.authenticationState == .signedOut)
    #expect(store.load() == nil)

    let requests = await script.requests
    #expect(requests.map(\.path) == [
        "/api/v1/health", "/api/v1/auth/google", "/api/v1/me", "/api/v1/auth/logout",
    ])
    #expect(requests.map(\.method) == ["GET", "POST", "GET", "POST"])
    #expect(requests.map(\.authorization) == [
        nil, nil, "Bearer \(session.accessToken)", "Bearer \(session.accessToken)",
    ])
}

@Test func refreshesOnceAndRetriesRouteWithTheSameKeyAndBody() async throws {
    let script = ReplySequence([
        try sessionError("SESSION_EXPIRED"),
        StubReply(200, try fixture("refreshed-session")),
        StubReply(201, try fixture("created-route")),
        StubReply(201, try fixture("created-route")),
    ])
    let initial = try model(Session.self, "session")
    let renewed = try model(Session.self, "refreshed-session")
    let store = InMemoryTokenStore(initial)
    let stub = try StubClient(store: store) { await script.respond(to: $0) }
    defer { stub.close() }
    let operation = try RouteOperation(model(RouteInput.self, "route-input"))
    let route = try await stub.client.createRoute(operation)
    #expect(route.status == .known(.active))
    _ = try await stub.client.createRoute(operation)
    #expect(store.load()?.accessToken == renewed.accessToken)

    let requests = await script.requests
    #expect(requests.map(\.path) == [
        "/api/v1/routes", "/api/v1/auth/refresh", "/api/v1/routes", "/api/v1/routes",
    ])
    let first = try #require(requests.first)
    let refresh = try #require(requests.dropFirst().first)
    let retry = try #require(requests.dropFirst(2).first)
    let later = try #require(requests.last)
    let sentRefresh = try ANXINGJSON.decoder().decode(
        RefreshRequest.self, from: #require(refresh.body)
    )
    #expect(sentRefresh.refreshToken == initial.refreshToken)
    #expect(refresh.authorization == nil)
    #expect(first.authorization == "Bearer \(initial.accessToken)")
    #expect(retry.authorization == "Bearer \(renewed.accessToken)")
    #expect(first.idempotencyKey == operation.idempotencyKey.uuidString.lowercased())
    #expect(retry.idempotencyKey == first.idempotencyKey)
    #expect(later.idempotencyKey == first.idempotencyKey)
    let sentBody = try #require(first.body)
    #expect(sentBody == retry.body)
    #expect(sentBody == later.body)
    #expect(try RouteOperation(model(RouteInput.self, "route-input")).idempotencyKey != operation.idempotencyKey)
}

@Test func secondExpiryDoesNotTriggerAnotherRefresh() async throws {
    let script = ReplySequence([
        try sessionError("SESSION_EXPIRED"),
        StubReply(200, try fixture("refreshed-session")),
        try sessionError("SESSION_EXPIRED"),
    ])
    let store = InMemoryTokenStore(try model(Session.self, "session"))
    let stub = try StubClient(store: store) { await script.respond(to: $0) }
    defer { stub.close() }
    do {
        _ = try await stub.client.currentUser()
        Issue.record("預期第二次 401 直接回傳")
    } catch let error as APIError {
        #expect(error.code == "SESSION_EXPIRED")
    }
    #expect(await script.requests.map(\.path) == [
        "/api/v1/me", "/api/v1/auth/refresh", "/api/v1/me",
    ])
}

@Test func rejectionOfRetriedTokenSignsOutWithoutAnotherRefresh() async throws {
    let script = ReplySequence([
        try sessionError("SESSION_EXPIRED"),
        StubReply(200, try fixture("refreshed-session")),
        try sessionError("AUTH_REQUIRED"),
    ])
    let store = InMemoryTokenStore(try model(Session.self, "session"))
    let stub = try StubClient(store: store) { await script.respond(to: $0) }
    defer { stub.close() }

    do {
        _ = try await stub.client.currentUser()
        Issue.record("預期重試使用的 token 被撤銷")
    } catch let error as APIError {
        #expect(error.statusCode == 401)
        #expect(error.code == "AUTH_REQUIRED")
    }
    #expect(await stub.client.authenticationState == .signedOut)
    #expect(store.load() == nil)
    #expect(await script.requests.map(\.path) == [
        "/api/v1/me", "/api/v1/auth/refresh", "/api/v1/me",
    ])
}

@Test(.timeLimit(.minutes(1))) func lateUnauthorizedRetriesWithTheRefreshedToken() async throws {
    let initial = try model(Session.self, "session")
    let renewed = try model(Session.self, "refreshed-session")
    let store = InMemoryTokenStore(initial)
    let script = ReplySequence([
        try sessionError("AUTH_REQUIRED"),
        try sessionError("SESSION_EXPIRED"),
        StubReply(200, try fixture("refreshed-session")),
        StubReply(200, try fixture("user")),
        StubReply(200, try fixture("event")),
    ])
    let eventPath = "/api/v1/events/active"
    let oldBearer = "Bearer \(initial.accessToken)"
    let newBearer = "Bearer \(renewed.accessToken)"
    let (oldEventArrivals, oldEventArrived) = AsyncStream<Void>.makeStream()
    let (eventReleaseSignals, releaseEvent) = AsyncStream<Void>.makeStream()
    let stub = try StubClient(store: store) { request in
        let reply = await script.respond(to: request)
        if request.path == eventPath && request.authorization == oldBearer {
            oldEventArrived.yield(())
            var signals = eventReleaseSignals.makeAsyncIterator()
            _ = await signals.next()
        }
        return reply
    }
    defer {
        oldEventArrived.finish()
        releaseEvent.finish()
        stub.close()
    }

    async let delayedEvent = stub.client.activeEvent()
    var arrivals = oldEventArrivals.makeAsyncIterator()
    let arrival = await arrivals.next()
    try #require(arrival != nil)
    do {
        defer { releaseEvent.finish() }
        #expect(try await stub.client.currentUser() == initial.user)
        #expect(store.load()?.accessToken == renewed.accessToken)
    }
    let event = try await delayedEvent
    let expectedEvent = try model(Event.self, "event")
    #expect(event.eventID == expectedEvent.eventID)

    let requests = await script.requests
    #expect(requests.map(\.path) == [
        eventPath, "/api/v1/me", "/api/v1/auth/refresh", "/api/v1/me", eventPath,
    ])
    #expect(requests.map(\.authorization) == [oldBearer, oldBearer, nil, newBearer, newBearer])
    #expect(await stub.client.authenticationState == .signedIn(initial.user))
}

private func expectProtectedRequestError(_ code: String, status: Int, signsOut: Bool) async throws {
    let script = ReplySequence([try sessionError(code, status: status)])
    let initial = try model(Session.self, "session")
    let store = InMemoryTokenStore(initial)
    let stub = try StubClient(store: store) { await script.respond(to: $0) }
    defer { stub.close() }

    do {
        _ = try await stub.client.currentUser()
        Issue.record("預期收到 \(code)")
    } catch let error as APIError {
        #expect(error.statusCode == status)
        #expect(error.code == code)
        let expected = try model(ErrorResponse.self, "unauthorized")
        #expect(error.requestID == expected.requestID)
    }
    let expectedState: AuthenticationState = signsOut ? .signedOut : .signedIn(initial.user)
    #expect(await stub.client.authenticationState == expectedState)
    #expect(store.load()?.accessToken == (signsOut ? nil : initial.accessToken))
    let requests = await script.requests
    #expect(requests.map(\.path) == ["/api/v1/me"])
    #expect(requests.map(\.authorization) == ["Bearer \(initial.accessToken)"])
}

@Test func revokedCurrentTokenSignsOutWithoutRefreshing() async throws {
    try await expectProtectedRequestError("AUTH_REQUIRED", status: 401, signsOut: true)
}

@Test func disabledAccountSignsOutWithoutRefreshing() async throws {
    try await expectProtectedRequestError("ACCOUNT_DISABLED", status: 403, signsOut: true)
}

@Test func forbiddenRequestKeepsTheSession() async throws {
    try await expectProtectedRequestError("FORBIDDEN", status: 403, signsOut: false)
}

private func expectLocalSignOut(after reply: StubReply) async throws {
    let script = ReplySequence([reply])
    let initial = try model(Session.self, "session")
    let store = InMemoryTokenStore(initial)
    let stub = try StubClient(store: store) { await script.respond(to: $0) }
    defer { stub.close() }

    try await stub.client.signOut()
    #expect(await stub.client.authenticationState == .signedOut)
    #expect(store.load() == nil)
    let requests = await script.requests
    #expect(requests.map(\.path) == ["/api/v1/auth/logout"])
    #expect(requests.map(\.method) == ["POST"])
    #expect(requests.map(\.authorization) == ["Bearer \(initial.accessToken)"])
}

@Test func serverErrorDuringLogoutStillClearsLocalSession() async throws {
    try await expectLocalSignOut(after: StubReply(500, Data()))
}

@Test func networkErrorDuringLogoutStillClearsLocalSession() async throws {
    try await expectLocalSignOut(after: .networkFailure(.notConnectedToInternet))
}

@Test func expiredTokenDuringLogoutDoesNotTriggerRefresh() async throws {
    try await expectLocalSignOut(after: sessionError("SESSION_EXPIRED"))
}

private enum TokenClearError: Swift.Error { case failed }

private struct ClearFailingTokenStore: TokenStore {
    let storage: InMemoryTokenStore

    func load() -> Session? { storage.load() }
    func save(_ session: Session) { storage.save(session) }
    func clear() throws { throw TokenClearError.failed }
}

@Test func signOutThrowsTokenStoreClearError() async throws {
    let script = ReplySequence([StubReply(500, Data())])
    let initial = try model(Session.self, "session")
    let store = ClearFailingTokenStore(storage: InMemoryTokenStore(initial))
    let stub = try StubClient(store: store) { await script.respond(to: $0) }
    defer { stub.close() }

    await #expect(throws: TokenClearError.failed) { try await stub.client.signOut() }
    #expect(await stub.client.authenticationState == .signedOut)
    #expect(await script.requests.map(\.path) == ["/api/v1/auth/logout"])
}

private actor ConcurrentRefreshReplies {
    private let oldAuthorization: String
    private let expired: StubReply
    private let renewed: StubReply
    private let user: StubReply
    private var oldRequests = 0
    private var waiting: [CheckedContinuation<Void, Never>] = []
    private(set) var refreshCount = 0

    init(oldAuthorization: String, rejectsRefresh: Bool = false) throws {
        self.oldAuthorization = oldAuthorization
        expired = try sessionError("SESSION_EXPIRED")
        renewed = rejectsRefresh
            ? try sessionError("REFRESH_INVALID") : StubReply(200, try fixture("refreshed-session"))
        user = StubReply(200, try fixture("user"))
    }

    func respond(to request: StubRequest) async -> StubReply {
        if request.path == "/api/v1/auth/refresh" {
            refreshCount += 1
            if oldRequests < 2 {
                await withCheckedContinuation { waiting.append($0) }
            }
            return renewed
        }
        if request.authorization == oldAuthorization {
            oldRequests += 1
            if oldRequests == 2 {
                for continuation in waiting { continuation.resume() }
                waiting.removeAll()
            }
            return expired
        }
        return user
    }
}

@Test(.timeLimit(.minutes(1))) func concurrentExpirySharesOneRefresh() async throws {
    let initial = try model(Session.self, "session")
    let store = InMemoryTokenStore(initial)
    let script = try ConcurrentRefreshReplies(oldAuthorization: "Bearer \(initial.accessToken)")
    let stub = try StubClient(store: store) { await script.respond(to: $0) }
    defer { stub.close() }
    async let first = stub.client.currentUser()
    async let second = stub.client.currentUser()
    let users = try await [first, second]
    #expect(users == [initial.user, initial.user])
    #expect(await script.refreshCount == 1)
}

@Test func invalidRefreshSignsOutAndClearsStoredTokens() async throws {
    let script = ReplySequence([
        try sessionError("SESSION_EXPIRED"),
        try sessionError("REFRESH_INVALID"),
    ])
    let store = InMemoryTokenStore(try model(Session.self, "session"))
    let stub = try StubClient(store: store) { await script.respond(to: $0) }
    defer { stub.close() }
    do {
        _ = try await stub.client.currentUser()
        Issue.record("預期收到 REFRESH_INVALID")
    } catch let error as APIError {
        #expect(error.code == "REFRESH_INVALID")
        #expect(error.statusCode == 401)
    }
    #expect(await stub.client.authenticationState == .signedOut)
    #expect(store.load() == nil)
    await #expect(throws: APIClientError.signedOut) { try await stub.client.currentUser() }
    #expect(await script.requests.map(\.path) == ["/api/v1/me", "/api/v1/auth/refresh"])
}

@Test(.timeLimit(.minutes(1))) func concurrentExpirySharesInvalidRefreshResult() async throws {
    let initial = try model(Session.self, "session")
    let store = InMemoryTokenStore(initial)
    let script = try ConcurrentRefreshReplies(
        oldAuthorization: "Bearer \(initial.accessToken)", rejectsRefresh: true
    )
    let stub = try StubClient(store: store) { await script.respond(to: $0) }
    defer { stub.close() }

    @Sendable func errorCode() async throws -> String? {
        do {
            _ = try await stub.client.currentUser()
            return nil
        } catch let error as APIError {
            return error.code
        }
    }

    async let first = errorCode()
    async let second = errorCode()
    let results = try await [first, second]
    #expect(results == ["REFRESH_INVALID", "REFRESH_INVALID"])
    #expect(await script.refreshCount == 1)
    #expect(store.load() == nil)
}
