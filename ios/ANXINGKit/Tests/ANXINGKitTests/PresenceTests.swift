import ANXINGKit
import Foundation
import Testing

@Test func decodesPresenceContractFixtures() throws {
    let input = try model(CheckInInput.self, "check-in-input")
    let checkIn = try model(CheckIn.self, "check-in")
    let existing = try model(CheckIn.self, "existing-check-in")
    let presence = try model(CurrentPresence.self, "current-presence")
    let departureInput = try model(DepartureInput.self, "departure-input")
    let departed = try model(CheckIn.self, "departed-check-in")
    let rating = try model(RatingInput.self, "rating-input")
    let rated = try model(CheckIn.self, "rated-check-in")
    let occupancy = try model(ShelterOccupancy.self, "shelter-occupancy")
    let overrideInput = try model(CrowdOverrideInput.self, "crowd-override-input")
    let override = try model(CrowdOverride.self, "crowd-override")

    #expect(checkIn.routeID == input.routeID)
    #expect(input.method == .manual)
    #expect(input.fixes == nil)
    #expect(checkIn.id == existing.id)
    #expect(presence.checkIn?.id == checkIn.id)
    #expect(checkIn.status == .known(.present))
    #expect(checkIn.departedAt == nil)
    #expect(checkIn.ratingDeadline > checkIn.checkedInAt)
    #expect(departed.status == .known(.departed))
    #expect(departed.departureMethod?.rawValue == departureInput.method.rawValue)
    #expect(departed.departedAt != nil)
    #expect(rated.ratingLevel == rating.level)
    #expect(occupancy.shelterID == checkIn.shelterID)
    #expect(occupancy.activeAppUsers == 4)
    #expect(occupancy.ratingCounts.level5 == 3)
    #expect(occupancy.crowdStatus == .known(.paused))
    #expect(override.shelter.shelterID == occupancy.shelterID)
    #expect(override.action == .known(overrideInput.action))
    #expect(override.expiresAt == overrideInput.expiresAt)
}

@Test func requestsPresenceAndReusesCheckInOperationOnRefresh() async throws {
    let expired = try changedFixture("unauthorized") { $0["code"] = "SESSION_EXPIRED" }
    let script = ReplySequence([
        StubReply(401, expired),
        StubReply(200, try fixture("refreshed-session")),
        StubReply(201, try fixture("check-in")),
        StubReply(200, try fixture("check-in")),
        StubReply(200, try fixture("current-presence")),
        StubReply(200, try fixture("existing-check-in")),
        StubReply(200, try fixture("departed-check-in")),
        StubReply(200, try fixture("rated-check-in")),
        StubReply(200, try fixture("shelter-occupancy")),
        StubReply(200, try fixture("crowd-override")),
    ])
    let session = try model(Session.self, "session")
    let stub = try StubClient(store: InMemoryTokenStore(session)) { await script.respond(to: $0) }
    defer { stub.close() }

    let input = try model(CheckInInput.self, "check-in-input")
    let operation = try CheckInOperation(input)
    let client = stub.client
    let checkIn = try await client.createCheckIn(operation)
    let replay = try await client.createCheckIn(operation)
    #expect(replay.id == checkIn.id)
    _ = try await client.currentPresence(eventID: checkIn.eventID)
    _ = try await client.checkIn(checkIn.id)
    _ = try await client.depart(checkIn.id, DepartureInput(method: .manual))
    _ = try await client.rateCrowd(checkIn.id, RatingInput(level: 5))
    _ = try await client.shelterOccupancy(shelterID: checkIn.shelterID, eventID: checkIn.eventID)
    _ = try await client.overrideShelterCrowd(
        shelterID: checkIn.shelterID,
        CrowdOverrideInput(eventID: checkIn.eventID, action: .auto, expiresAt: nil, reason: "恢復自動")
    )

    let base = "/api/v1"
    let checkInPath = "\(base)/check-ins"
    let resource = "\(checkInPath)/\(checkIn.id.uuidString.lowercased())"
    let requests = await script.requests.filter { $0.path != "\(base)/auth/refresh" }
    #expect(requests.map(\.path) == [
        checkInPath, checkInPath, checkInPath, "\(base)/me/presence", resource,
        "\(resource)/departure", "\(resource)/crowd-rating",
        "\(base)/shelters/\(checkIn.shelterID)/occupancy",
        "\(base)/admin/shelters/\(checkIn.shelterID)/crowd-override",
    ])
    #expect(requests.map(\.method) == ["POST", "POST", "POST", "GET", "GET", "PUT", "PUT", "GET", "PATCH"])
    let first = try #require(requests.first)
    #expect(first.authorization == "Bearer \(session.accessToken)")
    #expect(requests.dropFirst().allSatisfy { $0.authorization != nil })
    #expect(requests.prefix(3).allSatisfy {
        $0.body == first.body && $0.idempotencyKey == operation.idempotencyKey.uuidString.lowercased()
    })
    let firstBody = try #require(first.body)
    let sent = try #require(JSONSerialization.jsonObject(with: firstBody) as? [String: Any])
    #expect(Set(sent.keys) == ["route_id", "method"])
    let event = URLQueryItem(name: "event_id", value: checkIn.eventID.uuidString.lowercased())
    #expect(requests[3].query == [event])
    #expect(requests[7].query == [event])
    let patchBody = try #require(requests.last?.body)
    let patch = try #require(JSONSerialization.jsonObject(with: patchBody) as? [String: Any])
    #expect(patch["action"] as? String == "auto")
    #expect(patch["expires_at"] is NSNull)
}

@Test func collectsTwoFreshAccurateFixesWithThePolicyGap() throws {
    let event = try model(Event.self, "event")
    let now = event.startsAt
    let center = Coordinates(lat: 25.0426, lon: 121.5348)
    let outside = Coordinates(lat: 25.0446, lon: 121.5348)
    func fix(_ seconds: Double, accuracy: Double = 10, point: Coordinates? = nil) -> GPSFix {
        GPSFix(location: point ?? center, accuracyM: accuracy, observedAt: now.addingTimeInterval(seconds))
    }

    var arrival = PresenceGPSCollector(policy: event.policy, center: center, direction: .arrival)
    #expect(arrival.record(fix(-61), now: now) == nil)
    #expect(arrival.record(fix(-11, accuracy: 31), now: now) == nil)
    #expect(arrival.record(fix(-10), now: now) == nil)
    #expect(arrival.record(fix(-8), now: now) == nil)
    #expect(arrival.record(fix(-9), now: now) == nil)
    let recordedPair = arrival.record(fix(-5), now: now)
    let pair = try #require(recordedPair)
    #expect(pair.map(\.observedAt) == [fix(-10).observedAt, fix(-5).observedAt])
    #expect(arrival.record(fix(0), now: now) == nil)

    var departure = PresenceGPSCollector(policy: event.policy, center: center, direction: .departure)
    #expect(departure.record(fix(-15, point: outside), now: now) == nil)
    #expect(departure.record(fix(-10), now: now) == nil)
    #expect(departure.record(fix(-5, point: outside), now: now) == nil)
    #expect(departure.record(fix(0, point: outside), now: now)?.count == 2)
}

@Test func manualArrivalRequiresAnInRangeFixBeforeGPSDeparture() throws {
    let event = try model(Event.self, "event")
    let checkedInAt = event.startsAt
    let now = checkedInAt.addingTimeInterval(120)
    let center = Coordinates(lat: 25.0426, lon: 121.5348)
    let outside = Coordinates(lat: 25.0446, lon: 121.5348)
    var gate = PresenceDepartureGate(checkedInAt: checkedInAt, arrivalMethod: .known(.manual))
    var collector = PresenceGPSCollector(policy: event.policy, center: center, direction: .departure)

    func samples(at offset: TimeInterval, point: Coordinates, accuracy: Double = 10) -> [GPSFix]? {
        let fix = GPSFix(location: point, accuracyM: accuracy, observedAt: now.addingTimeInterval(offset))
        guard gate.allows(fix, center: center, policy: event.policy, now: now) else { return nil }
        return collector.record(fix, now: now)
    }

    #expect(samples(at: -30, point: outside) == nil)
    #expect(samples(at: -25, point: outside) == nil)
    #expect(samples(at: -121, point: center) == nil)
    #expect(samples(at: -61, point: center) == nil)
    #expect(samples(at: -24, point: center, accuracy: 31) == nil)
    #expect(samples(at: -22, point: outside) == nil)
    #expect(samples(at: -16, point: outside) == nil)
    #expect(samples(at: -15, point: center) == nil)
    #expect(samples(at: -16, point: outside) == nil)
    #expect(samples(at: -6, point: outside) == nil)
    let recordedPair = samples(at: 0, point: outside)
    let pair = try #require(recordedPair)
    #expect(pair.map(\.observedAt) == [now.addingTimeInterval(-6), now])
}

@Test func gpsArrivalAllowsDepartureWithoutANewInRangeFix() throws {
    let event = try model(Event.self, "event")
    let center = Coordinates(lat: 25.0426, lon: 121.5348)
    let outside = Coordinates(lat: 25.0446, lon: 121.5348)
    let now = event.startsAt.addingTimeInterval(10)
    let fix = GPSFix(location: outside, accuracyM: 10, observedAt: now)
    var gate = PresenceDepartureGate(checkedInAt: event.startsAt, arrivalMethod: .known(.gps))
    let allowed = gate.allows(fix, center: center, policy: event.policy, now: now)
    #expect(allowed)
}

@Test func encodesGPSDepartureSamples() throws {
    let checkIn = try model(CheckIn.self, "check-in")
    let center = Coordinates(lat: 25.0426, lon: 121.5348)
    let fixes = [-10.0, -5.0].map {
        GPSFix(location: center, accuracyM: 12, observedAt: checkIn.checkedInAt.addingTimeInterval($0))
    }
    let data = try ANXINGJSON.encoder().encode(DepartureInput(method: .gps, fixes: fixes))
    let decoded = try ANXINGJSON.decoder().decode(DepartureInput.self, from: data)
    #expect(decoded.method == .gps)
    #expect(decoded.fixes?.map(\.observedAt) == fixes.map(\.observedAt))
}
