import ANXINGKit
import Foundation
import Testing

@Test func decodesRoadContractFixtures() throws {
    let segments = try model(RoadSegments.self, "road-segments")
    let segment = try #require(segments.items.first)
    #expect(segments.graphVersion == "osm-demo-20270111")
    #expect(segment.name == "演練步道")
    #expect(segment.distanceM == 0)
    #expect(segment.matchedLocation == Coordinates(lat: 25.0422, lon: 121.5354))
    #expect(try segment.geometry.points.first == segment.matchedLocation)

    let input = try model(RoadReportInput.self, "road-report-input")
    let report = try model(RoadReport.self, "road-report")
    #expect(input.kind == .closure)
    #expect(input.note == "演練設定的路障")
    #expect(input.observedAt == report.observedAt)
    #expect(report.kind == .known(.closure))
    #expect(report.status == .known(.pending))
    #expect(report.version == 1)
    #expect(report.expiresAt == nil)
    #expect(report.congestionLevel == nil)

    let page = try model(AdminRoadReportPage.self, "admin-road-report-page")
    #expect(page.nextCursor == nil)
    #expect(page.items.first?.id == report.reportID)
    #expect(page.items.first?.note == input.note)
    #expect(page.items.first?.reviewReason == nil)
    let review = try model(RoadReviewInput.self, "road-review-input")
    let reviewed = try model(AdminRoadReport.self, "admin-road-report")
    #expect(review.status == .confirmed)
    #expect(reviewed.report.status == .known(.confirmed))
    #expect(reviewed.report.version == review.expectedVersion + 1)
    #expect(reviewed.reviewReason == review.reason)
    let encodedReview = try ANXINGJSON.encoder().encode(reviewed)
    let roundTrip = try ANXINGJSON.decoder().decode(AdminRoadReport.self, from: encodedReview)
    #expect(roundTrip.report.id == reviewed.report.id)
    #expect(roundTrip.reviewReason == reviewed.reviewReason)

    let traffic = try model(RoadTraffic.self, "road-traffic")
    #expect(traffic.status == .known(.congested))
    #expect(traffic.congestionCounts.level4 == 1)
    #expect(traffic.congestionCounts.level5 == 1)
    #expect(traffic.effectiveCongestionLevel == 5)
    #expect(traffic.weightMultiplier == 2.5)
    #expect(traffic.routingRevision == 13)
}

@Test func decodesAndRequestsRoadSegmentDetail() async throws {
    let expected = try model(RoadSegmentDetail.self, "road-segment-detail")
    let nearby = try model(RoadSegments.self, "road-segments")
    let candidate = try #require(nearby.items.first)
    #expect(expected.graphVersion == nearby.graphVersion)
    #expect(expected.edgeID == candidate.edgeID)
    #expect(expected.name == candidate.name)
    #expect(expected.lengthM == 75)
    #expect(expected.geometry.type == .known(.lineString))
    #expect(expected.geometry.coordinates == candidate.geometry.coordinates)

    let report = try model(RoadReport.self, "road-report")
    let session = try model(Session.self, "session")
    let script = ReplySequence([StubReply(200, try fixture("road-segment-detail"))])
    let stub = try StubClient(store: InMemoryTokenStore(session)) { await script.respond(to: $0) }
    defer { stub.close() }

    let detail = try await stub.client.roadSegment(
        edgeID: expected.edgeID, eventID: report.eventID, graphVersion: expected.graphVersion
    )
    #expect(detail.edgeID == expected.edgeID)
    #expect(detail.name == expected.name)
    #expect(detail.geometry.coordinates == expected.geometry.coordinates)
    let requests = await script.requests
    #expect(requests.count == 1)
    let request = try #require(requests.first)
    #expect(request.method == "GET")
    #expect(request.path == "/api/v1/road-segments/\(expected.edgeID)")
    #expect(request.authorization == "Bearer \(session.accessToken)")
    #expect(request.query == [
        URLQueryItem(name: "event_id", value: report.eventID.uuidString.lowercased()),
        URLQueryItem(name: "graph_version", value: expected.graphVersion),
    ])
}

@Test func sendsRoadQueriesBearerAndOptimisticReviewInput() async throws {
    let script = ReplySequence([
        StubReply(200, try fixture("road-segments")),
        StubReply(200, try fixture("road-report")),
        StubReply(200, try fixture("road-traffic")),
        StubReply(200, try fixture("admin-road-report-page")),
        StubReply(200, try fixture("admin-road-report")),
    ])
    let session = try model(Session.self, "session")
    let stub = try StubClient(store: InMemoryTokenStore(session)) { await script.respond(to: $0) }
    defer { stub.close() }

    let expected = try model(RoadReport.self, "road-report")
    let input = try model(RoadReviewInput.self, "road-review-input")
    let point = Coordinates(lat: 25.0422, lon: 121.5354)
    let cursor = "page+2 /="
    let client = stub.client
    _ = try await client.nearbyRoadSegments(
        eventID: expected.eventID, graphVersion: expected.graphVersion, location: point, limit: 4
    )
    _ = try await client.roadReport(expected.reportID)
    _ = try await client.roadTraffic(
        eventID: expected.eventID, graphVersion: expected.graphVersion, edgeID: expected.edgeID
    )
    _ = try await client.adminRoadReports(eventID: expected.eventID, status: .pending, limit: 12, cursor: cursor)
    _ = try await client.reviewRoadReport(expected.reportID, input)

    let requests = await script.requests
    #expect(requests.map(\.path) == [
        "/api/v1/road-segments/nearby",
        "/api/v1/road-reports/\(expected.id.uuidString.lowercased())",
        "/api/v1/road-segments/\(expected.edgeID)/traffic",
        "/api/v1/admin/road-reports",
        "/api/v1/admin/road-reports/\(expected.id.uuidString.lowercased())",
    ])
    #expect(requests.map(\.method) == ["GET", "GET", "GET", "GET", "PATCH"])
    #expect(requests.allSatisfy { $0.authorization == "Bearer \(session.accessToken)" })
    let event = URLQueryItem(name: "event_id", value: expected.eventID.uuidString.lowercased())
    let graph = URLQueryItem(name: "graph_version", value: expected.graphVersion)
    #expect(requests[0].query == [
        event, graph, URLQueryItem(name: "lat", value: "25.0422"),
        URLQueryItem(name: "lon", value: "121.5354"), URLQueryItem(name: "limit", value: "4"),
    ])
    #expect(requests[2].query == [event, graph])
    #expect(requests[3].query == [
        event, URLQueryItem(name: "status", value: "pending"), URLQueryItem(name: "limit", value: "12"),
        URLQueryItem(name: "cursor", value: cursor),
    ])
    let patch = requests[4]
    #expect(patch.contentType == "application/json")
    let sent = try ANXINGJSON.decoder().decode(RoadReviewInput.self, from: #require(patch.body))
    #expect(sent.reason == input.reason)
    #expect(sent.status == input.status)
    #expect(sent.expectedVersion == input.expectedVersion)
}

@Test func replaysIdenticalClosureAfterSessionRefreshAndDedupeResponse() async throws {
    let expired = try changedFixture("unauthorized") { $0["code"] = "SESSION_EXPIRED" }
    let script = ReplySequence([
        StubReply(401, expired),
        StubReply(200, try fixture("refreshed-session")),
        StubReply(201, try fixture("road-report")),
        StubReply(200, try fixture("road-report")),
    ])
    let session = try model(Session.self, "session")
    let stub = try StubClient(store: InMemoryTokenStore(session)) { await script.respond(to: $0) }
    defer { stub.close() }

    let input = try model(RoadReportInput.self, "road-report-input")
    let operation = try RoadReportOperation(RoadReportInput(
        eventID: input.eventID, graphVersion: input.graphVersion, edgeID: input.edgeID,
        kind: .closure, congestionLevel: 4, observedAt: input.observedAt, note: input.note
    ))
    let created = try await stub.client.createRoadReport(operation)
    let deduped = try await stub.client.createRoadReport(operation)
    #expect(deduped.id == created.id)
    let submissions = await script.requests.filter { $0.path == "/api/v1/road-reports" }
    #expect(submissions.count == 3)
    let first = try #require(submissions.first)
    #expect(submissions.allSatisfy {
        $0.method == "POST" && $0.contentType == "application/json"
            && $0.idempotencyKey == operation.idempotencyKey.uuidString.lowercased()
            && $0.body == first.body
    })
    let body = try #require(first.body)
    let fields = try #require(JSONSerialization.jsonObject(with: body) as? [String: Any])
    #expect(Set(fields.keys) == ["event_id", "graph_version", "edge_id", "kind", "observed_at", "note"])
    #expect(fields["kind"] as? String == "closure")
}

@Test func encodesCongestionWithGPSAndValidLevel() throws {
    let input = try model(RoadReportInput.self, "road-report-input")
    let location = Coordinates(lat: 25.0422, lon: 121.5354)
    let gps = GPSFix(location: location, accuracyM: 12, observedAt: input.observedAt)
    let congestion = RoadReportInput(
        eventID: input.eventID, graphVersion: input.graphVersion, edgeID: input.edgeID,
        kind: .congestion, congestionLevel: 5, gpsFix: gps, observedAt: input.observedAt
    )
    let data = try ANXINGJSON.encoder().encode(congestion)
    let fields = try #require(JSONSerialization.jsonObject(with: data) as? [String: Any])
    #expect(fields["congestion_level"] as? Int == 5)
    let decoded = try ANXINGJSON.decoder().decode(RoadReportInput.self, from: data)
    #expect(decoded.gpsFix?.location == location)
    #expect(decoded.gpsFix?.accuracyM == 12)
    #expect(decoded.gpsFix?.observedAt == input.observedAt)
}

@Test func reportIDsAreDedupedAndClearedOnAccountSwitchAndSignOut() async throws {
    let directory = URL.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    let key = "anxing.road.test.\(UUID().uuidString)"
    defer {
        try? FileManager.default.removeItem(at: directory)
        UserDefaults.standard.removeObject(forKey: key)
    }
    let store = OfflineStore(applicationSupport: directory, defaultsKey: key)
    let first = OfflineStore.Account(id: UUID())
    let second = OfflineStore.Account(id: UUID())
    let id = UUID()
    try await store.activate(account: first)
    try await store.saveRoadReportID(id, account: first)
    try await store.saveRoadReportID(id, account: first)
    let reopened = OfflineStore(applicationSupport: directory, defaultsKey: key)
    #expect(try await reopened.roadReportIDs(account: first) == [id])
    try await store.activate(account: second)
    #expect(try await store.roadReportIDs(account: first).isEmpty)
    #expect(try await store.roadReportIDs(account: second).isEmpty)
    try await store.saveRoadReportID(id, account: second)
    try await store.wipe(account: second)
    try await store.activate(account: second)
    #expect(try await store.roadReportIDs(account: second).isEmpty)
}
