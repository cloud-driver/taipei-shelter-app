import Foundation
import Testing
@testable import ANXINGKit

private actor TestSleep {
    private(set) var delays: [Duration] = []
    func record(_ delay: Duration) { delays.append(delay) }
}

private struct PollGate: Sendable {
    let pauses: AsyncStream<Duration>
    private let paused: AsyncStream<Duration>.Continuation
    private let permits: AsyncStream<Void>
    private let permit: AsyncStream<Void>.Continuation

    init() {
        (pauses, paused) = AsyncStream<Duration>.makeStream()
        (permits, permit) = AsyncStream<Void>.makeStream()
    }

    func sleep(_ delay: Duration) async throws {
        paused.yield(delay)
        var steps = permits.makeAsyncIterator()
        _ = await steps.next()
        try Task.checkCancellation()
    }

    func advance() { permit.yield(()) }
}

private struct TrackingScenario {
    let stub: StubClient
    let script: ReplySequence
    let tracker: RouteTracker
    let input: RouteInput

    init(
        _ replies: [StubReply], pollSeconds: Int = 15, autoOrigin: Bool = false,
        now: @escaping @Sendable () -> Date = { Date() },
        sleep: @escaping @Sendable (Duration) async throws -> Void
    ) throws {
        let input = try model(RouteInput.self, "route-input")
        self.input = input
        let script = ReplySequence(replies)
        self.script = script
        stub = try StubClient(store: InMemoryTokenStore(model(Session.self, "session"))) {
            await script.respond(to: $0)
        }
        tracker = RouteTracker(
            client: stub.client, eventID: input.eventID, routePollSeconds: pollSeconds,
            currentOrigin: { autoOrigin ? input.origin : nil }, now: now, sleep: sleep
        )
    }

    func start() async -> AsyncStream<RouteTracker.State>.Iterator {
        var states = await tracker.states().makeAsyncIterator()
        let initial = await states.next()
        #expect(initial?.route == nil)
        await tracker.start(origin: input.origin)
        return states
    }
}

private func state(
    _ states: inout AsyncStream<RouteTracker.State>.Iterator,
    matching condition: (RouteTracker.State) -> Bool
) async throws -> RouteTracker.State {
    while let state = await states.next() {
        if condition(state) { return state }
    }
    throw CancellationError()
}

private func routeReply(
    status: String = "active", reason: String? = nil, replacement: Bool = false
) throws -> StubReply {
    StubReply(200, try changedFixture("created-route") {
        $0["status"] = status
        $0["reroute_reason"] = reason.map { $0 as Any } ?? NSNull()
        if replacement {
            $0["route_id"] = UUID().uuidString.lowercased()
            $0["shelter_id"] = "other-test-shelter"
            $0["shelter_name"] = "測試場所 B"
        }
    })
}

private func apiReply(_ code: String, status: Int = 409, retryAfter: String? = nil) throws -> StubReply {
    StubReply(
        status, try changedFixture("unauthorized") { $0["code"] = code },
        headers: retryAfter.map { ["Retry-After": $0] } ?? [:]
    )
}

@Test func routeGeometryAndETA() throws {
    let route = try model(Route.self, "route")
    let raw = try #require(route.geometry.coordinates.last)
    #expect(try route.geometry.points.last == Coordinates(lat: raw[1], lon: raw[0]))
    #expect(route.estimatedArrival.timeIntervalSince(route.createdAt) == Double(route.durationSeconds))

    for point in [[0], [181, 0], [0, -91], [Double.nan, 0], [0, Double.infinity]] {
        let line = LineString(type: .known(.lineString), coordinates: [[0, 0], point])
        #expect(throws: RouteGeometryError.invalidPoint(1)) { _ = try line.points }
    }
}

@Test func loadsAllShelterPagesWithLastRevision() async throws {
    let first = try changedFixture("shelter-page") { $0["next_cursor"] = "page-2" }
    let second = try changedFixture("shelter-page") { $0["routing_revision"] = 77 }
    let script = ReplySequence([StubReply(200, first), StubReply(200, second)])
    let stub = try StubClient(store: InMemoryTokenStore(model(Session.self, "session"))) {
        await script.respond(to: $0)
    }
    defer { stub.close() }
    let eventID = try model(Event.self, "event").eventID
    let catalog = try await stub.client.allShelters(eventID: eventID)
    let page = try model(ShelterPage.self, "shelter-page")
    #expect(catalog.items.count == page.items.count * 2)
    #expect(catalog.routingRevision == 77)
    let requests = await script.requests
    let firstQuery = [
        URLQueryItem(name: "event_id", value: eventID.uuidString.lowercased()),
        URLQueryItem(name: "limit", value: "100"),
    ]
    #expect(requests.map(\.query) == [firstQuery, firstQuery + [.init(name: "cursor", value: "page-2")]])
}

@Test func capsShelterPaginationAtTwentyPages() async throws {
    let loopingPage = try changedFixture("shelter-page") { $0["next_cursor"] = "loop" }
    let script = ReplySequence(Array(repeating: StubReply(200, loopingPage), count: 20))
    let stub = try StubClient(store: InMemoryTokenStore(model(Session.self, "session"))) {
        await script.respond(to: $0)
    }
    defer { stub.close() }
    let eventID = try model(Event.self, "event").eventID
    await #expect(throws: ShelterCatalog.LoadError.pageLimitExceeded) {
        _ = try await stub.client.allShelters(eventID: eventID)
    }
    #expect(await script.requests.count == 20)
}

@Test(.timeLimit(.minutes(1))) func transportRetriesReuseTheRouteOperation() async throws {
    let clock = TestSleep()
    let test = try TrackingScenario([
        .networkFailure(.timedOut), .networkFailure(.networkConnectionLost),
        routeReply(status: "completed"),
    ], sleep: { await clock.record($0) })
    defer { test.stub.close() }
    var states = await test.start()
    _ = try await state(&states) { $0.route != nil }
    let requests = await test.script.requests
    #expect(requests.map(\.method) == ["POST", "POST", "POST"])
    let key = try #require(requests.first?.idempotencyKey)
    #expect(requests.map(\.idempotencyKey) == [key, key, key])
    #expect(requests.allSatisfy { $0.body == requests.first?.body })
    #expect(await clock.delays == [.seconds(1), .seconds(2)])
    await test.tracker.stop()
}

@Test(.timeLimit(.minutes(1))) func rateLimitHonorsRetryAfterAndReusesKey() async throws {
    let clock = TestSleep()
    let test = try TrackingScenario([
        apiReply("RATE_LIMITED", status: 429, retryAfter: "7"),
        apiReply("SERVICE_UNAVAILABLE", status: 503, retryAfter: "Thu, 01 Jan 1970 00:00:19 GMT"),
        routeReply(status: "completed"),
    ], now: { Date(timeIntervalSince1970: 10) }, sleep: { await clock.record($0) })
    defer { test.stub.close() }
    var states = await test.start()
    _ = try await state(&states) { $0.route != nil }
    let requests = await test.script.requests
    let key = try #require(requests.first?.idempotencyKey)
    #expect(requests.map(\.idempotencyKey) == [key, key, key])
    #expect(await clock.delays == [.seconds(7), .seconds(9)])
    await test.tracker.stop()
}

@Test(.timeLimit(.minutes(1)), arguments: [
    "ROUTING_STATE_CHANGED", "GRAPH_VERSION_MISMATCH", "EVENT_NOT_ACTIVE",
])
func staleNavigationWaitsForAnotherUserAction(code: String) async throws {
    let clock = TestSleep()
    let test = try TrackingScenario([apiReply(code), routeReply(status: "completed")],
                                    sleep: { await clock.record($0) })
    defer { test.stub.close() }
    var states = await test.start()
    _ = try await state(&states) { ($0.error as? APIError)?.code == code }
    #expect(await test.script.requests.count == 1)
    #expect(await clock.delays.isEmpty)
    await test.tracker.start(origin: test.input.origin)
    _ = try await state(&states) { $0.route != nil }
    let requests = await test.script.requests
    #expect(requests.count == 2)
    #expect(requests.first?.idempotencyKey != requests.last?.idempotencyKey)
    await test.tracker.stop()
}

@Test(.timeLimit(.minutes(1)), arguments: ["superseded", "completed", "expired", "future_status"])
func terminalStopsPolling(status: String) async throws {
    let gate = PollGate()
    let test = try TrackingScenario([routeReply(), routeReply(status: status)],
                                    pollSeconds: 0, sleep: gate.sleep)
    defer { test.stub.close() }
    var states = await test.start()
    var pauses = gate.pauses.makeAsyncIterator()
    #expect(await pauses.next() == .seconds(15))
    gate.advance()
    let terminal = try await state(&states) { $0.route?.status.isTerminal == true }
    #expect(terminal.route?.status.rawValue == status)
    await test.tracker.refreshNow()
    #expect(await test.script.requests.map(\.method) == ["POST", "GET"])
    await test.tracker.stop()
}

@Test(.timeLimit(.minutes(1))) func offlineKeepsRouteAndTimestampUntilRecovery() async throws {
    let gate = PollGate()
    let timestamp = Date(timeIntervalSince1970: 10)
    let test = try TrackingScenario([routeReply(), .networkFailure(.notConnectedToInternet), routeReply()],
                                    now: { timestamp }, sleep: gate.sleep)
    defer { test.stub.close() }
    var states = await test.start()
    var pauses = gate.pauses.makeAsyncIterator()
    let active = try await state(&states) { $0.route != nil }
    #expect(await pauses.next() == .seconds(15))
    gate.advance()
    let offline = try await state(&states) {
        if case .offline = $0.connection { return true }
        return false
    }
    guard case let .offline(lastRoute, lastUpdated) = offline.connection else {
        Issue.record("預期保留離線路線")
        return
    }
    #expect(lastRoute.routeID == active.route?.routeID)
    #expect(lastUpdated == timestamp)
    #expect(await pauses.next() == .seconds(15))
    gate.advance()
    let recovered = try await state(&states) {
        if case .online = $0.connection { return true }
        return false
    }
    #expect(recovered.route?.routeID == active.route?.routeID)
    await test.tracker.stop()
}

@Test(.timeLimit(.minutes(1)), arguments: ["shelter_crowded", "shelter_unavailable", "road_closed"])
func rerouteChoosesDestinationByReason(reason: String) async throws {
    let gate = PollGate()
    let road = reason == "road_closed"
    var replies = [try routeReply(), try routeReply(status: "reroute_required", reason: reason)]
    if road { replies.append(try apiReply("NO_ROUTE")) }
    replies.append(try routeReply(replacement: true))
    let test = try TrackingScenario(replies, autoOrigin: true, sleep: gate.sleep)
    defer { test.stub.close() }
    var states = await test.start()
    let first = try await state(&states) { $0.route != nil }
    gate.advance()
    let replacement = try await state(&states) { $0.newShelterName != nil }
    #expect(replacement.newShelterName == replacement.route?.shelterName)
    let requests = await test.script.requests
    let replans = Array(requests.dropFirst(2))
    #expect(replans.count == (road ? 2 : 1))
    let inputs = try replans.map {
        try ANXINGJSON.decoder().decode(RouteInput.self, from: #require($0.body))
    }
    #expect(inputs.allSatisfy { $0.previousRouteID == first.route?.routeID })
    #expect(inputs.map(\.destinationShelterID) == (road ? [first.route?.shelterID, nil] : [nil]))
    #expect(Set(requests.compactMap(\.idempotencyKey)).count == replans.count + 1)
    await test.tracker.stop()
}

@Test(.timeLimit(.minutes(1)), arguments: ["road_closed", "road_congested"])
func successfulRoadRerouteRecordsReasonEvenWhenTheDestinationStaysTheSame(reason: String) async throws {
    let gate = PollGate()
    let replacement = StubReply(201, try changedFixture("created-route") {
        $0["route_id"] = UUID().uuidString.lowercased()
    })
    let test = try TrackingScenario([
        try routeReply(), try routeReply(status: "reroute_required", reason: reason), replacement,
    ], autoOrigin: true, sleep: gate.sleep)
    defer { test.stub.close() }
    var states = await test.start()
    let original = try await state(&states) { $0.route != nil }
    gate.advance()
    let completed = try await state(&states) { $0.completedRerouteReason != nil }
    #expect(completed.completedRerouteReason?.rawValue == reason)
    #expect(completed.route?.routeID != original.route?.routeID)
    #expect(completed.route?.shelterID == original.route?.shelterID)
    #expect(completed.newShelterName == nil)
    await test.tracker.stop()
}

@Test(.timeLimit(.minutes(1))) func routeNotActiveRereadsOldRouteWithoutReplanningAgain() async throws {
    let gate = PollGate()
    let reroute = try routeReply(status: "reroute_required", reason: "road_closed")
    let test = try TrackingScenario([
        routeReply(), reroute, apiReply("ROUTE_NOT_ACTIVE"), reroute, routeReply(status: "superseded"),
    ], autoOrigin: true, sleep: gate.sleep)
    defer { test.stub.close() }
    var states = await test.start()
    gate.advance()
    _ = try await state(&states) { ($0.error as? APIError)?.code == "ROUTE_NOT_ACTIVE" }
    gate.advance()
    _ = try await state(&states) { $0.route?.status == .known(.superseded) }
    let requests = await test.script.requests
    #expect(requests.map(\.method) == ["POST", "GET", "POST", "GET", "GET"])
    #expect(Set(requests.filter { $0.method == "GET" }.map(\.path)).count == 1)
    await test.tracker.stop()
}

@Test(.timeLimit(.minutes(1))) func stopFinishesEachStreamAndPreventsScheduledPoll() async throws {
    let gate = PollGate()
    let test = try TrackingScenario([routeReply(), routeReply(status: "completed")], sleep: gate.sleep)
    defer { test.stub.close() }
    var states = await test.start()
    let first = try await state(&states) { $0.route != nil }
    var pauses = gate.pauses.makeAsyncIterator()
    #expect(await pauses.next() == .seconds(15))
    var second = await test.tracker.states().makeAsyncIterator()
    #expect(await second.next()?.route?.routeID == first.route?.routeID)
    await test.tracker.stop()
    #expect(await states.next() == nil)
    #expect(await second.next() == nil)
    #expect(await test.script.requests.map(\.method) == ["POST"])

    var resumed = await test.tracker.states().makeAsyncIterator()
    #expect(await resumed.next()?.route?.status == .known(.active))
    await test.tracker.refreshNow()
    #expect(try await state(&resumed) { $0.route?.status == .known(.completed) }.route != nil)
    #expect(await test.script.requests.map(\.method) == ["POST", "GET"])
    await test.tracker.stop()
}
