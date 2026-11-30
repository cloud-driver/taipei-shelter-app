import Foundation
import Testing
import ANXINGKit

func fixture(_ name: String) throws -> Data {
    let url = try #require(Bundle.module.url(
        forResource: name, withExtension: "json", subdirectory: "Fixtures"
    ))
    return try Data(contentsOf: url)
}

func model<T: Decodable>(_ type: T.Type, _ name: String) throws -> T {
    try ANXINGJSON.decoder().decode(type, from: fixture(name))
}

func changedFixture(_ name: String, _ change: (inout [String: Any]) -> Void) throws -> Data {
    var object = try #require(JSONSerialization.jsonObject(with: fixture(name)) as? [String: Any])
    change(&object)
    return try JSONSerialization.data(withJSONObject: object)
}

@Test func decodesAuthenticationAndHealthFixtures() throws {
    let health = try model(Health.self, "health")
    #expect(health.status == .known(.ready))
    #expect(health.apiVersion == "0.3.0")

    let first = try model(Session.self, "session")
    let refreshed = try model(Session.self, "refreshed-session")
    let user = try model(User.self, "user")
    let login = try model(GoogleLogin.self, "google-login")
    let refresh = try model(RefreshRequest.self, "refresh-request")
    #expect(first.user == user)
    #expect(first.tokenType == .known(.bearer))
    #expect(user.role == .known(.member))
    #expect(first.accessToken != refreshed.accessToken)
    #expect(first.refreshExpiresAt == refreshed.refreshExpiresAt)
    #expect(first.accessExpiresAt < refreshed.accessExpiresAt)
    #expect(first.refreshToken == refresh.refreshToken)
    let encoded = try ANXINGJSON.encoder().encode(login)
    let json = try #require(JSONSerialization.jsonObject(with: encoded) as? [String: String])
    #expect(json["device_id"] == login.deviceID.uuidString.lowercased())
}

@Test func decodesEventShelterAndOpeningFixtures() throws {
    let event = try model(Event.self, "event")
    #expect(event.mode == .known(.drill))
    #expect(event.earthquakeID == nil)
    let end = try #require(event.endsAt)
    #expect(end > event.startsAt)
    #expect(event.policy.routeLifetimeSeconds == 3600)
    let shelters = try model(ShelterPage.self, "shelter-page")
    #expect(shelters.nextCursor == nil)
    let shelter = try #require(shelters.items.first)
    #expect(shelter.kind == .known(.shelter))
    #expect(shelter.district == .known(.daan))
    #expect(shelter.navigationEnabled)
    #expect(shelter.navigationDisabledReason == nil)
    #expect(shelter.opening == nil)
    let entrance = try #require(shelter.entrance)
    #expect(entrance.verification == .known(.mapReference))
    #expect(entrance.stairs == .known(.unknown))
    #expect(entrance.verifiedAt == nil)
    let opening = try model(ShelterOpening.self, "shelter-opening")
    #expect(opening.status == .known(.open))
    #expect(opening.basisURL == nil)
    #expect(opening.setAt > opening.basisPublishedAt)
}

@Test func decodesRouteFixturesAndEncodesOmittedRequestFields() throws {
    let created = try model(Route.self, "created-route")
    let current = try model(Route.self, "route")
    #expect(created.status == .known(.active))
    #expect(current.status == .known(.rerouteRequired))
    #expect(current.rerouteReason == .known(.roadClosed))
    #expect(current.checkInID == nil)
    let step = try #require(current.steps.first)
    #expect(step.maneuver == .known(.depart))
    #expect(step.edgeIDs.count == 1)
    let point = try #require(current.geometry.coordinates.first)
    #expect(point == [step.start.lon, step.start.lat])
    let input = try model(RouteInput.self, "route-input")
    let json = try #require(JSONSerialization.jsonObject(
        with: ANXINGJSON.encoder().encode(input)
    ) as? [String: Any])
    #expect(Set(json.keys) == ["event_id", "origin"])
    #expect(json["event_id"] as? String == input.eventID.uuidString.lowercased())
}

@Test func decodesErrorFixtureWithOptionalDetails() throws {
    let unauthorized = try model(ErrorResponse.self, "unauthorized")
    let missing = try model(ErrorResponse.self, "not-found")
    #expect(unauthorized.code == "AUTH_REQUIRED")
    #expect(missing.code == "NOT_FOUND")
    #expect(unauthorized.details == nil)
}

@Test func preservesUnknownEnumAndRequiresExplicitNullableFields() throws {
    let unknown = try changedFixture("route") { $0["status"] = "future_status" }
    let route = try ANXINGJSON.decoder().decode(Route.self, from: unknown)
    #expect(route.status == .unknown("future_status"))
    #expect(route.steps.first?.maneuver == .known(.depart))
    let encoded = try #require(JSONSerialization.jsonObject(
        with: ANXINGJSON.encoder().encode(route)
    ) as? [String: Any])
    #expect(encoded["status"] as? String == "future_status")
    #expect(encoded["check_in_id"] is NSNull)
    let missing = try changedFixture("route") { $0.removeValue(forKey: "check_in_id") }
    #expect(throws: DecodingError.self) { try ANXINGJSON.decoder().decode(Route.self, from: missing) }
    let null = try changedFixture("route-input") { $0["previous_route_id"] = NSNull() }
    #expect(throws: DecodingError.self) { try ANXINGJSON.decoder().decode(RouteInput.self, from: null) }
}

@Test func decodesFractionalUTCAndRejectsAnOffsetTimestamp() throws {
    let fractional = try changedFixture("event") { $0["starts_at"] = "2027-01-11T01:30:00.125Z" }
    let event = try ANXINGJSON.decoder().decode(Event.self, from: fractional)
    let original = try model(Event.self, "event")
    #expect(event.startsAt.timeIntervalSince(original.startsAt) == 0.125)
    let offset = try changedFixture("event") { $0["starts_at"] = "2027-01-11T01:30:00+00:00" }
    #expect(throws: DecodingError.self) { try ANXINGJSON.decoder().decode(Event.self, from: offset) }
}

private final class MemoryDeviceIDStore: DeviceIDStore, @unchecked Sendable {
    private let lock = NSLock()
    private var stored: String?

    func loadOrCreate(_ create: () -> String) -> String {
        lock.withLock {
            if let stored { return stored }
            let created = create()
            stored = created
            return created
        }
    }
}

@Test func deviceIDIsLowercaseAndReusedAcrossProviders() throws {
    let store = MemoryDeviceIDStore()
    let first: UUID = DeviceIDProvider(store: store).deviceID()
    let stored = store.loadOrCreate { UUID().uuidString.lowercased() }
    #expect(stored == first.uuidString.lowercased())
    #expect(DeviceIDProvider(store: store).deviceID() == first)
}

@Test func deviceIDStoreReplacesInvalidPersistedValue() {
    let key = "anxing.deviceID.test.\(UUID().uuidString)"
    let defaults = UserDefaults.standard
    defaults.set("invalid-uuid", forKey: key)
    defer { defaults.removeObject(forKey: key) }

    let store = UserDefaultsDeviceIDStore(key: key)
    let created: UUID = DeviceIDProvider(store: store).deviceID()
    #expect(defaults.string(forKey: key) == created.uuidString.lowercased())
    #expect(DeviceIDProvider(store: store).deviceID() == created)
}
