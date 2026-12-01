import Foundation

public protocol RouteTrackingClient: Sendable {
    func createRoute(_ operation: RouteOperation) async throws -> Route
    func route(_ routeID: UUID) async throws -> Route
}

extension APIClient: RouteTrackingClient {}

public actor RouteTracker {
    public struct State: Sendable {
        public enum Activity: Sendable, Equatable { case idle, planning, rerouting }
        public enum Connection: Sendable {
            case online
            case offline(lastRoute: Route, lastUpdated: Date)
        }

        public fileprivate(set) var route: Route?
        public fileprivate(set) var origin: Coordinates?
        public fileprivate(set) var lastUpdated: Date?
        public fileprivate(set) var activity: Activity = .idle
        public fileprivate(set) var error: (any Error)?
        public fileprivate(set) var newShelterName: String?
        public fileprivate(set) var completedRerouteReason: OpenAPIValue<Route.RerouteReason>?
        fileprivate var hasTransportFailure = false

        public var connection: Connection {
            if hasTransportFailure, let route, let lastUpdated {
                return .offline(lastRoute: route, lastUpdated: lastUpdated)
            }
            return .online
        }

        public init(route: Route? = nil, origin: Coordinates? = nil, lastUpdated: Date? = nil) {
            self.route = route
            self.origin = origin
            self.lastUpdated = lastUpdated
        }
    }

    public private(set) var state = State()
    private let client: any RouteTrackingClient
    private let eventID: UUID
    private var pollInterval: Duration
    private let currentOrigin: @Sendable () async -> Coordinates?
    private let now: @Sendable () -> Date
    private let sleep: @Sendable (Duration) async throws -> Void
    private var work: Task<Void, Never>?
    private var generation = UUID()
    private var autoAttemptedRouteID: UUID?
    private var observers: [UUID: AsyncStream<State>.Continuation] = [:]

    public init(
        client: any RouteTrackingClient, eventID: UUID, routePollSeconds: Int,
        currentOrigin: @escaping @Sendable () async -> Coordinates? = { nil },
        now: @escaping @Sendable () -> Date = { Date() },
        sleep: @escaping @Sendable (Duration) async throws -> Void = { try await Task.sleep(for: $0) }
    ) {
        self.client = client
        self.eventID = eventID
        pollInterval = .seconds(routePollSeconds > 0 ? routePollSeconds : 15)
        self.currentOrigin = currentOrigin
        self.now = now
        self.sleep = sleep
    }

    deinit {
        work?.cancel()
        for observer in observers.values { observer.finish() }
    }

    public func states() -> AsyncStream<State> {
        let id = UUID()
        let (stream, continuation) = AsyncStream<State>.makeStream()
        continuation.onTermination = { [weak self] _ in
            Task { await self?.removeObserver(id) }
        }
        observers[id] = continuation
        continuation.yield(state)
        return stream
    }

    public func updatePollInterval(seconds: Int) {
        pollInterval = .seconds(seconds > 0 ? seconds : 15)
    }

    public func start(origin: Coordinates, destinationShelterID: String? = nil) {
        let previous = state.route.flatMap { $0.status.isPollable ? $0 : nil }
        begin(origin: origin, destination: destinationShelterID, previous: previous)
    }

    /// 由使用者按下重新規劃時，依目前路線狀態決定是否沿用舊線。
    public func replan(origin: Coordinates) {
        let previous = state.route.flatMap { $0.status.isPollable ? $0 : nil }
        begin(origin: origin, destination: nil, previous: previous, followRerouteReason: true)
    }

    public func refreshNow() {
        guard state.activity == .idle, canPoll else { return }
        let id = cancelWork()
        work = Task { [weak self] in
            guard let self else { return }
            await poll(generation: id, immediately: true)
        }
    }

    /// 暫停工作並結束目前訂閱。回到前景時可重新訂閱及查詢。
    public func stop() {
        cancelWork()
        state.activity = .idle
        for observer in observers.values { observer.finish() }
        observers.removeAll()
    }

    private func begin(
        origin: Coordinates, destination: String?, previous: Route?, followRerouteReason: Bool = false
    ) {
        guard state.activity == .idle else { return }
        let id = cancelWork()
        if let previous, previous.status == .known(.rerouteRequired) {
            autoAttemptedRouteID = previous.routeID
        }
        state.activity = .planning
        state.error = nil
        state.newShelterName = nil
        state.completedRerouteReason = nil
        publish()
        work = Task { [weak self] in
            await self?.plan(
                origin: origin, destination: destination, previous: previous,
                followRerouteReason: followRerouteReason, generation: id
            )
        }
    }

    private func plan(
        origin: Coordinates, destination: String?, previous: Route?,
        followRerouteReason: Bool, generation id: UUID
    ) async {
        if followRerouteReason, let previous {
            await reroute(previous, origin: origin, generation: id)
        } else {
            await replaceRoute(previous, origin: origin, generation: id) {
                try await self.create(origin: origin, destination: destination, previous: previous)
            }
        }
        guard isCurrent(id) else { return }
        await poll(generation: id, immediately: false)
    }

    private var canPoll: Bool {
        state.route?.status.isPollable == true
            && (state.error as? APIError)?.requiresNavigationReload != true
    }

    private func poll(generation id: UUID, immediately: Bool) async {
        defer { if generation == id { work = nil } }
        var delay = immediately ? Duration.zero : pollInterval
        while isCurrent(id), canPoll, let displayedRoute = state.route {
            do {
                if delay > .zero { try await sleep(delay) }
                guard isCurrent(id) else { return }
                let current = try await client.route(displayedRoute.routeID)
                guard isCurrent(id) else { return }
                state.route = current
                state.lastUpdated = now()
                state.hasTransportFailure = false
                if current.status != .known(.rerouteRequired) {
                    state.error = nil
                }
                publish()
                if current.status == .known(.rerouteRequired),
                   autoAttemptedRouteID != current.routeID,
                   let origin = await currentOrigin(), isCurrent(id) {
                    autoAttemptedRouteID = current.routeID
                    state.activity = .rerouting
                    state.error = nil
                    publish()
                    await reroute(current, origin: origin, generation: id)
                }
                delay = pollInterval
            } catch {
                guard isCurrent(id), !Self.isCancellation(error) else { return }
                if error is URLError {
                    state.hasTransportFailure = true
                } else {
                    state.error = error
                }
                publish()
                if (error as? APIError)?.statusCode == 404 { return }
                delay = serviceRetryDelay(error, fallback: pollInterval) ?? pollInterval
            }
        }
    }

    private func reroute(_ previous: Route, origin: Coordinates, generation id: UUID) async {
        let destination: String? = switch previous.rerouteReason {
        case .known(.shelterCrowded), .known(.shelterPaused), .known(.shelterUnavailable): nil
        default: previous.shelterID
        }
        await replaceRoute(previous, origin: origin, generation: id) {
            do {
                return try await self.create(origin: origin, destination: destination, previous: previous)
            } catch let error as APIError where destination != nil
                && ["NO_ROUTE", "DESTINATION_UNAVAILABLE"].contains(error.code) {
                try Task.checkCancellation()
                return try await self.create(origin: origin, destination: nil, previous: previous)
            }
        }
    }

    private func replaceRoute(
        _ previous: Route?, origin: Coordinates, generation id: UUID,
        makeRoute: () async throws -> Route
    ) async {
        guard isCurrent(id) else { return }
        do {
            let route = try await makeRoute()
            guard isCurrent(id) else { return }
            state = State(route: route, origin: origin, lastUpdated: now())
            if previous?.status == .known(.rerouteRequired) {
                state.completedRerouteReason = previous?.rerouteReason
            }
            if let previous, previous.shelterID != route.shelterID {
                state.newShelterName = route.shelterName
            }
        } catch let error as APIError where error.code == "ROUTE_NOT_ACTIVE" && previous != nil {
            guard let previous, isCurrent(id) else { return }
            // 查詢原路線一次。舊線仍需改道時也不會再次觸發自動重算。
            autoAttemptedRouteID = previous.routeID
            do {
                let route = try await client.route(previous.routeID)
                guard isCurrent(id) else { return }
                state.route = route
                state.lastUpdated = now()
                state.hasTransportFailure = false
                state.error = route.status.isPollable ? error : nil
            } catch {
                guard isCurrent(id) else { return }
                state.error = error
                state.hasTransportFailure = error is URLError && !Self.isCancellation(error)
            }
        } catch {
            guard isCurrent(id) else { return }
            state.error = error
            state.hasTransportFailure = error is URLError && !Self.isCancellation(error)
        }
        state.activity = .idle
        publish()
    }

    private func create(
        origin: Coordinates, destination: String?, previous: Route?
    ) async throws -> Route {
        let operation = try RouteOperation(RouteInput(
            eventID: eventID, origin: origin, destinationShelterID: destination,
            previousRouteID: previous?.routeID
        ))
        for retry in 0..<2 {
            do {
                try Task.checkCancellation()
                return try await client.createRoute(operation)
            } catch {
                try Task.checkCancellation()
                if Self.isCancellation(error) { throw error }
                let backoff = Duration.seconds(retry + 1)
                guard let delay = error is URLError ? backoff : serviceRetryDelay(error, fallback: backoff)
                else { throw error }
                try await sleep(delay)
            }
        }
        try Task.checkCancellation()
        return try await client.createRoute(operation)
    }

    private func serviceRetryDelay(_ error: any Error, fallback: Duration) -> Duration? {
        let header: String?
        if let error = error as? APIError, [429, 503].contains(error.statusCode) {
            header = error.retryAfter
        } else if case APIClientError.retryableHTTPStatus(_, let retryAfter) = error {
            header = retryAfter
        } else {
            return nil
        }
        guard let value = header?.trimmingCharacters(in: .whitespaces) else { return fallback }
        if let seconds = Int(value), seconds >= 0 { return .seconds(seconds) }
        let date = DateFormatter()
        date.locale = Locale(identifier: "en_US_POSIX")
        date.timeZone = TimeZone(secondsFromGMT: 0)
        date.dateFormat = "EEE, dd MMM yyyy HH:mm:ss zzz"
        return date.date(from: value).map { .seconds(max(0, $0.timeIntervalSince(now()))) } ?? fallback
    }

    private static func isCancellation(_ error: any Error) -> Bool {
        error is CancellationError || (error as? URLError)?.code == .cancelled
    }

    @discardableResult
    private func cancelWork() -> UUID {
        work?.cancel()
        work = nil
        generation = UUID()
        return generation
    }

    private func isCurrent(_ id: UUID) -> Bool { generation == id && !Task.isCancelled }

    private func publish() {
        for observer in observers.values { observer.yield(state) }
    }

    private func removeObserver(_ id: UUID) { observers.removeValue(forKey: id) }
}
