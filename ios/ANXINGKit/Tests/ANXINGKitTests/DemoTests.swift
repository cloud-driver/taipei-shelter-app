import ANXINGKit
import Foundation
import Testing

@Test func decodesDemoStatusAndNotificationLabel() throws {
    let status = try model(DemoStatus.self, "demo-status")
    #expect(status.enabled && status.cwaFirstSyncComplete)
    #expect(status.actors.count == 3)
    #expect(status.actors.first?.checkedInShelterID == "SA104-0026")
    #expect(status.actors.last?.checkedInShelterID == nil)
    #expect(status.activeEvent?.mode == .known(.real))
    #expect(status.latestDemoEarthquake?.originTime == ISO8601DateFormatter().date(from: "2027-03-02T03:04:00Z"))

    let json = try changedFixture("notification-page") { fields in
        var items = fields["items"] as? [[String: Any]] ?? []
        items[1]["summary"] = ["title": "【展示】氣象署地震報告", "magnitude": 5.1, "taipei_intensity": "2"]
        fields["items"] = items
    }
    let inbox = try ANXINGJSON.decoder().decode(NotificationPage.self, from: json)
    #expect(inbox.items[1].summary?.title == "【展示】氣象署地震報告")
}

@Test func demoRealEventBlockerUsesPrerequisitePriority() throws {
    let activeRealEvent = try model(DemoStatus.self, "demo-status")
    #expect(activeRealEvent.realEventBlocker == .activeEvent)

    let activeDrill = try changedFixture("demo-status") { fields in
        fields["active_event"] = [
            "event_id": "0b7f3c2e-3f4a-4d55-9b0e-6f1d2c3b4a59",
            "mode": "drill",
        ]
        fields["cwa_first_sync_complete"] = false
        fields["latest_demo_earthquake"] = NSNull()
    }
    let decoder = ANXINGJSON.decoder()
    let drillStatus = try decoder.decode(DemoStatus.self, from: activeDrill)
    #expect(drillStatus.activeEvent?.mode == .known(.drill))
    #expect(drillStatus.realEventBlocker == .activeEvent)

    let syncPending = try changedFixture("demo-status") { fields in
        fields["active_event"] = NSNull()
        fields["cwa_first_sync_complete"] = false
        fields["latest_demo_earthquake"] = NSNull()
    }
    let pendingStatus = try decoder.decode(DemoStatus.self, from: syncPending)
    #expect(pendingStatus.realEventBlocker == .cwaFirstSyncPending)

    let noEarthquake = try changedFixture("demo-status") { fields in
        fields["active_event"] = NSNull()
        fields["latest_demo_earthquake"] = NSNull()
    }
    let missingEarthquakeStatus = try decoder.decode(DemoStatus.self, from: noEarthquake)
    #expect(missingEarthquakeStatus.realEventBlocker == .noDemoEarthquake)

    let ready = try changedFixture("demo-status") { fields in
        fields["active_event"] = NSNull()
    }
    let readyStatus = try decoder.decode(DemoStatus.self, from: ready)
    #expect(readyStatus.realEventBlocker == nil)
}

@Test func demoEndpointsUseAuthorizedPathsAndSendIdempotencyKeys() async throws {
    let script = ReplySequence([
        StubReply(200, try fixture("demo-status")),
        StubReply(201, try fixture("demo-earthquake-result")),
        StubReply(201, try fixture("started-event")),
        StubReply(200, try fixture("shelter-occupancy")),
        StubReply(200, try fixture("demo-closure-result")),
        StubReply(200, try fixture("demo-clear-closures-result")),
        StubReply(200, try fixture("demo-reset-actors-result")),
    ])
    let session = try model(Session.self, "session")
    let stub = try StubClient(store: InMemoryTokenStore(session)) { await script.respond(to: $0) }
    defer { stub.close() }
    let key = UUID()
    let status = try await stub.client.demoStatus()
    let quake = try await stub.client.injectDemoEarthquake(idempotencyKey: key)
    let event = try await stub.client.startDemoRealEvent(idempotencyKey: key)
    _ = try await stub.client.submitDemoCrowd(.init(shelterID: "SA104-0026", level: 5, count: 2), idempotencyKey: key)
    let closure = try await stub.client.closeDemoRoads(.init(point: .init(lat: 25.04615, lon: 121.53067)), idempotencyKey: key)
    let cleared = try await stub.client.clearDemoRoadClosures(idempotencyKey: key)
    let reset = try await stub.client.resetDemoActors(idempotencyKey: key)
    #expect(status.latestDemoEarthquake?.earthquakeID == quake.earthquakeID)
    #expect(status.activeEvent?.eventID == event.eventID)
    #expect(closure.edges.map(\.edgeID) == cleared.edgeIDs)
    #expect(closure.count == 1 && cleared.count == 1 && reset.count == 1)
    #expect(reset.actors.allSatisfy { $0.checkedInShelterID == nil })

    let requests = await script.requests
    #expect(requests.map(\.path) == ["status", "earthquake", "real-event", "crowd", "road-closure", "road-closure/clear", "reset-actors"].map { "/api/v1/demo/" + $0 })
    #expect(requests.map(\.method) == ["GET", "POST", "POST", "POST", "POST", "POST", "POST"])
    #expect(requests.allSatisfy { $0.authorization == "Bearer \(session.accessToken)" })
    #expect(requests[0].idempotencyKey == nil)
    #expect(requests.dropFirst().allSatisfy { $0.idempotencyKey == key.uuidString.lowercased() })
    for index in [1, 2, 5, 6] {
        let data = try #require(requests[index].body)
        #expect(try JSONSerialization.jsonObject(with: data) as? [String: String] == [:])
    }
    let crowdBody = try #require(requests[3].body)
    let crowd = try #require(JSONSerialization.jsonObject(with: crowdBody) as? [String: Any])
    #expect(crowd["shelter_id"] as? String == "SA104-0026")
    #expect(crowd["count"] as? Int == 2 && crowd["level"] as? Int == 5)
    let radiusBody = try #require(requests[4].body)
    let radius = try #require(JSONSerialization.jsonObject(with: radiusBody) as? [String: Double])
    #expect(radius == ["lat": 25.04615, "lon": 121.53067, "radius_m": 35])
}

@Test func missingDemoStatusReturnsNotFound() async throws {
    let script = ReplySequence([StubReply(404, try fixture("not-found"))])
    let session = try model(Session.self, "session")
    let stub = try StubClient(store: InMemoryTokenStore(session)) { await script.respond(to: $0) }
    defer { stub.close() }
    do {
        _ = try await stub.client.demoStatus()
        Issue.record("預期展示控制回傳 404")
    } catch let error as APIError {
        #expect(error.statusCode == 404)
    }
}
